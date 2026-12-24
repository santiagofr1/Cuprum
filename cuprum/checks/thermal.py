"""Thermal checks: coupled heat map, junction temperature, thermal vias."""
import re

import numpy as np
from shapely.geometry import Point

from ..config import is_heatsinked
from ..model.settings import source_of
from . import Check, Finding, Result, filters, fmt, register, worst_status
from .context import MISSING_TEXT
from .maps import overlay
from .. import calibrate
from .thermal_data import Outcome, n_vias_needed, outcome, pad_center, part_rows, sink_rows

HEAT_STOPS = [(0.0, "#1b2a6b"), (0.5, "#d7263d"), (1.0, "#ffe14d")]
COPPER_WARN_EXTRA_C = 5.0
JUNCTION_WARN_C = 10.0
VIA_MIN_W = 0.5
VIA_W_PER_VIA = 0.25
PAD_AREA_MM2 = 4.0
EXPOSED_PKG = re.compile(r"QFN|DFN|SOIC.*EP|TO-?252|TO-?263|SOT-?223|DPAK|D2PAK|HSOP|PowerPAK", re.I)
MAX_MISSING = 40


def _tag(ctx, name):
    return f"[{name}] " if len(ctx.scenarios()) > 1 else ""


def _prov(ctx, row):
    return [ctx.prov(f"power of {row['ref']}", row["power"].source), ctx.prov(f"Tmax of {row['ref']}", row["t_max_source"]),
            ctx.env_prov("ambient_c", "ambient")]


def _where(ctx, ref):
    c = pad_center(ctx, ref)
    return {"x": c[0], "y": c[1], "layer": c[2], "refs": [ref]} if c else {"refs": [ref]}


def _missing_findings(ctx, o):
    out = [Finding("info", f"{ref}: power unknown; enter it under Parts or add a Cuprum_P field", _where(ctx, ref),
                   [ctx.prov(f"power of {ref}", "missing")])
           for ref in o.missing if not _is_heatsink(ctx, ref)]
    if len(out) > MAX_MISSING:
        rest = len(out) - MAX_MISSING
        out = out[:MAX_MISSING] + [Finding("info", f"... and {rest} more heat candidates without power")]
    return out


def _is_heatsink(ctx, ref):
    return is_heatsinked(ctx.declared, ref, ctx.inferred.parts[ref])


def _count(n):
    return f"{n} heatsinked part{'' if n == 1 else 's'}"


def _off_map(ctx):
    """(summary note, warning findings) about the heatsinked parts, which the board map leaves out; no note without any."""
    rows = [s for name in ctx.scenarios() for s in sink_rows(ctx, name)]
    if not rows:
        return "", []
    note = f"{_count(len({s['ref'] for s in rows}))} not in the board map (see Junction)"
    bad = list(dict.fromkeys(s["ref"] for s in rows if s["missing"]))
    if not bad:
        return note, []
    return note + f", not computed: {', '.join(bad)}", [Finding(
        "warning", f"Heatsinked parts without a junction temperature: {', '.join(bad)} (Junction says what is missing)", {"refs": bad})]


def _overlays(res):
    tmax = max(res.hottest()[0], res.ambient + 1.0)
    out = []
    for name in res.layers:
        t = res.T[name]
        out.append(overlay(f"temperature:{res.scenario}:{name}", f"Temperature · {res.scenario} · {name}", name, res.scenario,
                           t, np.isfinite(t), res.bbox(), res.ambient, tmax, "°C",
                           "temperature (ambient to hottest point)", HEAT_STOPS))
    if any(np.nanmax(a) > 0 for a in res.self_heat.values()):
        smax = max(float(np.nanmax(a)) for a in res.self_heat.values())
        for name in res.layers:
            a = res.self_heat[name]
            out.append(overlay(f"selfheat:{res.scenario}:{name}", f"Copper self-heating · {res.scenario} · {name}", name, res.scenario,
                               a, np.isfinite(a), res.bbox(), 0.0, max(smax, 0.1), "K",
                               "rise caused by the copper I²R alone", HEAT_STOPS))
    return out


_RADIATES = "it radiates to surroundings at the ambient"
ASSUMPTION = {
    "natural": "Assumption: each cell of an outer face loses heat by the laminar correlation of a horizontal plate at its own "
               f"temperature rise, and {_RADIATES}; air already warmed by its neighbours, enclosures and nearby parts are not "
               "modelled. Textbook coefficients, not measured on this board: expect several degrees of error.",
    "forced": "Assumption: the same forced convection coefficient over the whole of both faces (flow along x), and each cell "
              f"{_RADIATES.replace('it radiates', 'radiates')} at its own temperature; the air heating up along the board and "
              "parts in the flow are not modelled. Textbook coefficients, not measured on this board.",
    "fixed": "Assumption: a fixed convection coefficient on both faces.",
}
BALANCE_WARN = 0.01            # energy balance error above this is a warning
NOT_INCLUDED_WARN = 0.05       # heat that is not in the board, as a share of what goes in


def _balance_findings(findings, tag, b, status):
    """The energy balance finding of a scenario (info, warning above 1 % error) and, when the heat left out of the board is more than
    5 % of what goes in, a warning that names the largest. Returns the new status."""
    out = b["out"]
    top, bottom = out["top_convection"] + out["top_radiation"], out["bottom_convection"] + out["bottom_radiation"]
    sev = "warning" if b["error"] > BALANCE_WARN else "info"
    cases = f", part cases {fmt(out['part_cases'])}" if out.get("part_cases") else ""
    barrels = f", via barrels {fmt(b['in']['via_barrels'])}" if b["in"].get("via_barrels") else ""
    findings.append(Finding(sev, f"{tag}Energy balance: {fmt(b['in_total'])} W in (parts {fmt(b['in']['parts'])}, copper "
                            f"{fmt(b['in']['copper'])}{barrels}), {fmt(b['out_total'])} W out (top {fmt(top)}, bottom {fmt(bottom)}{cases}), "
                            f"error {fmt(b['error'] * 100, 2)} %", {}, [], {"balance": b}))
    skipped = b["not_included"]
    parts = sum(skipped["parts_not_applied"].values())
    pieces = {"copper loss outside the outline": skipped["outside_outline"],
              "parts without a pad inside the outline": parts}
    total = sum(pieces.values())
    if total > NOT_INCLUDED_WARN * b["in_total"] and total > 0:
        name, watts = max(pieces.items(), key=lambda kv: kv[1])
        share = f"{fmt(total / b['in_total'] * 100, 3)} % of what goes in" if b["in_total"] > 0 else "nothing else goes in"
        findings.append(Finding("warning", f"{tag}{fmt(total)} W of heat is not in the board map ({share}); "
                                f"the largest is {name}, {fmt(watts)} W"))
    flagged = sev == "warning" or (total > NOT_INCLUDED_WARN * b["in_total"] and total > 0)
    return "warn" if flagged and status == "pass" else status


def _measured(ctx, scenario, tag, res):
    """(row, finding) of every measurement of a scenario: measured against calculated. row None: it could not be compared."""
    for name, point in ctx.declared.measurements.items():
        if (point.scenario or "main") != scenario:
            continue
        try:
            computed, where = calibrate.predict(res, ctx.board, point)
        except ValueError as e:
            yield None, Finding("warning", f"{tag}Measurement {name}: {e}", {}, [], {"measured": name})
            continue
        ambient = point.ambient_c if point.ambient_c is not None else res.ambient
        computed += ambient - res.ambient               # compared as rises over the air of each
        difference = computed - point.temp_c
        text = (f"{tag}Measurement {name}: measured {fmt(point.temp_c, 4)} °C, computed {fmt(computed, 4)} °C "
                f"({difference:+.1f} K) at {fmt(ambient, 3)} °C ambient")
        row = {"name": name, "measured_c": point.temp_c, "computed_c": computed, "difference_k": difference, "ambient_c": ambient}
        prov = [ctx.prov(f"measurement {name}" + (f" ({point.source})" if point.source else ""),
                         source_of(point, "temp_c")), ctx.env_prov("convection_factor", "convection factor"),
                ctx.env_prov("emissivity", "emissivity")]
        yield row, Finding("info", text, where, prov, {"measured": name, **row})


def _map(ctx):
    findings, overlays, data, status = [], [], {}, "pass"
    rise_c = ctx.env("copper_rise_c")
    worst, n_parts, watts = None, 0, 0.0
    compared, known = [], ctx.scenarios()
    for name, point in ctx.declared.measurements.items():
        if (point.scenario or "main") not in known:
            findings.append(Finding("warning", f"Measurement {name}: there is no scenario '{point.scenario or 'main'}'",
                                    {}, [], {"measured": name}))
            status = "warn"
    for name in ctx.scenarios():
        o = outcome(ctx, name)
        tag = _tag(ctx, name)
        if o.result is None:
            findings.append(Finding("error", f"{tag}Thermal solve failed: {o.error}"))
            status = "fail"
            continue
        res = o.result
        data[name] = {**res.summary(), "parts": {r: {k: v for k, v in p.items()} for r, p in res.parts.items()},
                      "excluded": o.excluded, "missing": o.missing}
        for row in o.rows:
            p = res.parts.get(row["ref"])
            if p and p["t_board"] > row["t_max"]:
                findings.append(Finding("error", f"{tag}{row['ref']} ({row['value']}): {fmt(p['t_board'], 4)} °C on the board under "
                                        f"the part, above its limit of {fmt(row['t_max'])} °C", _where(ctx, row["ref"]) | {"x": p["x"], "y": p["y"], "layer": p["layer"]},
                                        _prov(ctx, row)))
                status = "fail"
        hot = res.hottest()
        cu = res.hottest(res.carry, res.self_heat) if any(m.any() for m in res.carry.values()) else None
        n_parts += len(res.parts)
        watts += res.sol.q_in
        findings.append(Finding("info", f"{tag}Hottest point {fmt(hot[0], 4)} °C ({fmt(hot[0] - res.ambient, 3)} K over ambient) on {hot[1]}",
                                {"x": round(hot[2], 3), "y": round(hot[3], 3), "layer": hot[1]}, [ctx.env_prov("ambient_c", "ambient")]))
        if cu:
            rise = cu[0]
            sev = "error" if rise > 2 * rise_c else "warning" if rise > rise_c + COPPER_WARN_EXTRA_C else "info"
            findings.append(Finding(sev, f"{tag}Copper self-heating (its own I²R, on cells carrying current): +{fmt(rise, 3)} K on {cu[1]} "
                                    f"(allowed rise {fmt(rise_c)} K)", {"x": round(cu[2], 3), "y": round(cu[3], 3), "layer": cu[1]},
                                    [ctx.env_prov("copper_rise_c", "copper rise"), ctx.env_prov("ambient_c", "ambient")], {"rise": rise}))
            status = "fail" if sev == "error" else "warn" if sev == "warning" and status == "pass" else status
            if worst is None or rise > worst:
                worst = rise
        if o.excluded:
            findings.append(Finding("info", f"{tag}Parts with a heatsink, left out of the board heat: {', '.join(o.excluded)}", {"refs": o.excluded}))
        if res.loss1_w:
            findings.append(Finding("info", f"{tag}Copper loss {fmt(res.loss1_w, 3)} W at 20 °C, {fmt(res.loss2_w, 3)} W after the second pass "
                                    f"at the solved temperature ({fmt((res.loss2_w / res.loss1_w - 1) * 100, 3)} %)"))
        h = res.sol.h
        findings.append(Finding("info", f"{tag}{h['model'].capitalize()} convection: top {fmt(h['top'], 3)} W/m²K, bottom "
                                f"{fmt(h['bottom'], 3)} W/m²K on average, {fmt(min(h['top_min'], h['bottom_min']), 3)} to "
                                f"{fmt(max(h['top_max'], h['bottom_max']), 3)} across the cells (radiation included)"))
        findings.append(Finding("info", f"{tag}{ASSUMPTION[h['model']]}"))
        status = _balance_findings(findings, tag, res.balance(), status)
        for w in res.warnings:
            findings.append(Finding("warning", f"{tag}{w}"))
            status = "warn" if status == "pass" else status
        for row, finding in _measured(ctx, name, tag, res):
            findings.append(finding)
            if row:
                compared.append(row)
                data[name].setdefault("measurements", []).append(row)
            elif status == "pass":
                status = "warn"
        findings += _missing_findings(ctx, o)
        overlays += _overlays(res)
    note, warnings = _off_map(ctx)
    findings += warnings
    status = "warn" if warnings and status == "pass" else status
    best = max((d["parts"][r]["t_board"] for d in data.values() for r in d["parts"]), default=None)
    summary = ((f"copper self-heating +{fmt(worst, 3)} K (limit {fmt(rise_c)} K); " if worst is not None else "")
               + (f"hottest part {fmt(best, 4)} °C" if best else "no part heat") + f"; {fmt(watts, 3)} W into the board"
               + (f"; {note}" if note else ""))
    if compared:
        far = max(compared, key=lambda r: abs(r["difference_k"]))
        summary += (f"; {len(compared)} measured point{'' if len(compared) == 1 else 's'}, largest difference "
                    f"{far['difference_k']:+.1f} K ({far['name']})")
    return Result(status, summary, findings, overlays, {"scenarios": data})


def _map_without(ctx):
    findings = []
    for name in ctx.scenarios():
        rows, missing = part_rows(ctx, name)
        findings += _missing_findings(ctx, Outcome(name, rows, [], missing))
    note, warnings = _off_map(ctx)
    return Result("warn" if warnings else "info", "no heat sources" + (f"; {note}" if note else ""), findings + warnings)


def _severity(t, t_max):
    return "error" if t > t_max else "warning" if t > t_max - JUNCTION_WARN_C else "info"


def _board_junction(ctx, tag, row, p):
    """(finding, data row) of a part that heats the board: board temperature under it + P × θjb."""
    tb, pw, th = p["t_board"], row["power"].value, row["theta_jb"]
    two = "t_junction" in p
    tj = p["t_junction"] if two else tb + pw * th
    if two:
        msg = (f"{tag}{row['ref']} ({row['value']}): junction {fmt(tj, 4)} °C, case {fmt(p['t_case'], 4)} °C (two-resistor model: of "
               f"{fmt(pw, 3)} W, {fmt(p['to_board_w'], 3)} W into the board through θjb {fmt(th)} °C/W and {fmt(p['to_air_w'], 3)} W "
               f"to the air through θjc {fmt(row['theta_jc'])} °C/W; limit {fmt(row['t_max'])} °C)")
    elif th > 0:
        msg = (f"{tag}{row['ref']} ({row['value']}): junction {fmt(tj, 4)} °C = board {fmt(tb, 4)} °C + {fmt(pw, 3)} W × "
               f"{fmt(th)} °C/W (limit {fmt(row['t_max'])} °C)")
    else:
        msg = (f"{tag}{row['ref']} ({row['value']}): board temperature only (no θjb), {fmt(tb, 4)} °C "
               f"at {fmt(pw, 3)} W (limit {fmt(row['t_max'])} °C)")
    finding = Finding(_severity(tj, row["t_max"]), msg, _where(ctx, row["ref"]) | {"x": p["x"], "y": p["y"], "layer": p["layer"]},
                      _prov(ctx, row) + [ctx.prov(f"θjb of {row['ref']}", row["theta_source"])]
                      + ([ctx.prov(f"θjc of {row['ref']}", row["theta_jc_source"])] if two else []),
                      {"t_junction": tj, "t_board": tb, "theta_jb": th})
    extra = {k: p[k] for k in ("t_case", "to_board_w", "to_air_w")} | {"theta_jc": row["theta_jc"]} if two else {}
    return finding, {"kind": "board", "ref": row["ref"], "t_board": tb, "t_junction": tj, "theta_jb": th, "t_max": row["t_max"], **extra}


def _sink_junction(ctx, tag, s):
    """(finding, data row) of a heatsinked part; a warning naming what is missing when its junction cannot be computed."""
    ref, sink = s["ref"], s["sink"]
    given = lambda key: s[f"{key}_source"] if s[key] is not None else "missing"
    prov = [ctx.prov(f"power of {r}", p.source) for r, p in s["mates"].items()] + \
        [ctx.prov(f"θjc of {ref}", given("theta_jc")), ctx.prov(f"θcs of {ref}", given("theta_cs")),
         ctx.prov(f"θsa of heatsink '{sink}'", given("theta_sa")), ctx.prov(f"{ref} on a heatsink", s["heatsink_source"]),
         ctx.prov(f"heatsink '{sink}' of {ref}", s["sink_source"]), ctx.prov(f"Tmax of {ref}", s["t_max_source"]),
         ctx.env_prov("ambient_c", "ambient")]
    head = f"{tag}{ref} ({s['value']}): "
    if s["missing"]:
        known = [f"{name} {fmt(t, 4)} °C" for name, t in ((f"heatsink '{sink}'", s["t_sink"]), ("case", s["t_case"])) if t is not None]
        sev = "warning"
        msg = (f"{head}junction temperature on heatsink '{sink}' not computed, missing {'; '.join(s['missing'])}"
               + (f" ({', '.join(known)}; limit {fmt(s['t_max'])} °C)" if known else f" (limit {fmt(s['t_max'])} °C)"))
    else:
        sev = _severity(s["t_junction"], s["t_max"])
        msg = (f"{head}junction {fmt(s['t_junction'], 4)} °C, case {fmt(s['t_case'], 4)} °C, heatsink '{sink}' {fmt(s['t_sink'], 4)} °C "
               f"at {fmt(s['power'].value, 3)} W (θjc {fmt(s['theta_jc'])}, θcs {fmt(s['theta_cs'])}, θsa {fmt(s['theta_sa'])} K/W, "
               f"{fmt(s['total_w'], 3)} W on the heatsink, ambient {fmt(ctx.env('ambient_c'))} °C; limit {fmt(s['t_max'])} °C)")
    row = {k: s[k] for k in ("ref", "sink", "t_sink", "t_case", "t_junction", "t_max", "theta_jc", "theta_cs", "theta_sa", "missing")}
    row = {"kind": "sink", **row, "power_w": s["power"].value}
    return Finding(sev, msg, _where(ctx, ref), prov, row), row


def _junction(ctx, board=True):
    findings, rows = [], []
    for name in ctx.scenarios():
        tag = _tag(ctx, name)
        o = outcome(ctx, name) if board else None
        made = []
        if o and o.result:
            made += [_board_junction(ctx, tag, row, o.result.parts[row["ref"]]) for row in o.rows
                     if row["ref"] in o.result.parts and ctx.judges_part(row["ref"])]
        made += [_sink_junction(ctx, tag, s) for s in sink_rows(ctx, name) if ctx.judges_part(s["ref"])]
        for finding, row in made:
            findings.append(finding)
            rows.append({"scenario": name, **row})
    if not rows:
        return Result("info", "no part dissipates power into the board")
    parts = len({r["ref"] for r in rows})
    text = [f"{parts} part{'' if parts == 1 else 's'}"]
    done = [r for r in rows if r["t_junction"] is not None]
    if done:
        worst = max(done, key=lambda r: r["t_junction"] - r["t_max"])
        text.append(f"worst margin {fmt(worst['t_max'] - worst['t_junction'], 3)} K ({worst['ref']})")
    plain = len({r["ref"] for r in rows if r["kind"] == "board" and not r["theta_jb"]})
    if plain:
        text.append(f"{plain} board temperature only (no θjb)")
    bad = list(dict.fromkeys(r["ref"] for r in rows if r.get("missing")))
    if bad:
        text.append(f"{_count(len(bad))} not computed: {', '.join(bad)}")
    return Result(worst_status(findings), "; ".join(text), findings, [], {"rows": rows})


def _junction_without(ctx):
    """Without heat into the board or in the copper there are still the heatsinked parts to answer for."""
    res = _junction(ctx, board=False)
    return res if res.findings else Result("skipped", MISSING_TEXT["heat"][0])


SINK_COVER = 0.5       # share of a thermal pad that copper on another layer must lie under to take its heat


def exposed_pad(fp):
    """The thermal/exposed pad of a footprint or None: SMD footprints with 3+ pads."""
    smd = [p for p in fp.pads if p.kind == "smd"]
    if len(fp.pads) < 3 or not smd:
        return None
    named = [p for p in smd if p.number.upper() in ("EP", "0", "PAD")]
    if named:
        return named[0]
    area = lambda p: p.size[0] * p.size[1]
    big = max(smd, key=area)
    return big if area(big) >= PAD_AREA_MM2 or EXPOSED_PKG.search(fp.fpid) else None


def _vias_in(ctx, pad):
    geom = pad.shapes[pad.layers[0]].buffer(0.05)
    return sum(geom.contains(Point(v.x, v.y)) for v in ctx.board.vias)


def _heat_exit(ctx, pad):
    """Does copper of the pad's net on another layer cover enough of the pad to take its heat (vias aside)? A track that
    only passes under it does not."""
    if not pad.net:
        return False
    under = pad.shapes[pad.layers[0]]
    return any(ctx.board.copper(pad.net, layer, vias=False).intersection(under).area >= SINK_COVER * under.area
               for layer in ctx.board.layer_names if layer != pad.layers[0])


def _vias(ctx):
    power = {}
    for name in ctx.scenarios():
        for row in outcome(ctx, name).rows:
            if not row["heatsink"] and row["power"].value >= VIA_MIN_W and ctx.judges_part(row["ref"]):
                prev = power.get(row["ref"])
                if prev is None or row["power"].value > prev["power"].value:
                    power[row["ref"]] = row
    findings, rows, status = [], [], "pass"
    for ref, row in sorted(power.items()):
        fp = ctx.board.footprint(ref)
        pad = exposed_pad(fp) if fp else None
        if pad is None:
            continue
        need, have = n_vias_needed(row["power"].value), _vias_in(ctx, pad)
        rows.append({"ref": ref, "power_w": row["power"].value, "needed": need, "vias": have})
        sink = have >= need or _heat_exit(ctx, pad)
        ok = have >= need or not sink
        status = "warn" if not ok else status
        text = (f"{ref} ({row['value']}): {have} vias under its thermal pad for {fmt(row['power'].value, 3)} W "
                f"(at least {need}, one per {VIA_W_PER_VIA} W)" if sink else
                f"{ref} ({row['value']}): no copper of {pad.net or 'its pad'} on another layer to take its "
                f"{fmt(row['power'].value, 3)} W through vias; give the pad more copper area on "
                f"{pad.layers[0]}, or add copper on another layer and stitch it")
        findings.append(Finding("info" if ok else "warning", text,
                                {"x": round(pad.x, 3), "y": round(pad.y, 3),
                                 "layer": ctx.stack.names[0], "refs": [ref]}, _prov(ctx, row)[:1], {"vias": have, "needed": need}))
    if not rows:
        return Result("info", f"no part above {VIA_MIN_W} W with an exposed pad")
    return Result(status, f"{len(rows)} parts with an exposed pad above {VIA_MIN_W} W", findings, [], {"rows": rows})


def _junction_parts(ctx):
    out = []
    for name in ctx.scenarios():
        out += [row["ref"] for row in part_rows(ctx, name)[0]] + [s["ref"] for s in sink_rows(ctx, name)]
    return out


def _via_parts(ctx):
    """The parts thermal.vias looks at: enough power into the board, and an exposed pad."""
    out = []
    for name in ctx.scenarios():
        for row in part_rows(ctx, name)[0]:
            fp = ctx.board.footprint(row["ref"])
            if not row["heatsink"] and row["power"].value >= VIA_MIN_W and fp and exposed_pad(fp) is not None:
                out.append(row["ref"])
    return out


SOLVED = ("board", "inferred", "settings.parts", "settings.environment", "settings.currents", "settings.stackup", "thermal")
register(
    Check("thermal.map", "Thermal", "Coupled heat map", ["heat"], _map, _map_without, SOLVED + ("settings.measurements",),
          "slow", corners=True),
    Check("thermal.junction", "Thermal", "Junction", ["heat"], _junction, _junction_without, SOLVED, corners=True,
          scope=filters.parts(_junction_parts)),
    Check("thermal.vias", "Thermal", "Thermal vias", ["heat"], _vias, inputs=SOLVED, corners=True, scope=filters.parts(_via_parts)),
)
