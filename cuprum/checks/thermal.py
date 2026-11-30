"""Thermal checks: coupled heat map, junction temperature, thermal vias."""
import re

import numpy as np
from shapely.geometry import Point

from ..geometry import MM, pad_geom
from . import Check, Finding, Result, fmt, register
from .maps import colorize, overlay
from .thermal_data import Outcome, n_vias_needed, outcome, pad_center, part_rows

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
    d = ctx.declared.parts.get(ref)
    if d is not None and d.heatsink is not None:
        return d.heatsink
    return bool(ctx.inferred.parts[ref].heatsink.value)


def _overlays(res):
    tmax = max(res.hottest()[0], res.ambient + 1.0)
    out = []
    for name in res.layers:
        t = res.T[name]
        out.append(overlay(f"temperature:{res.scenario}:{name}", f"Temperature · {res.scenario} · {name}", name, res.scenario,
                           colorize(t, np.isfinite(t), res.ambient, tmax, HEAT_STOPS), res.bbox(), res.ambient, tmax, "°C",
                           "temperature (ambient to hottest point)", HEAT_STOPS))
    if any(np.nanmax(a) > 0 for a in res.self_heat.values()):
        smax = max(float(np.nanmax(a)) for a in res.self_heat.values())
        for name in res.layers:
            a = res.self_heat[name]
            out.append(overlay(f"selfheat:{res.scenario}:{name}", f"Copper self-heating · {res.scenario} · {name}", name, res.scenario,
                               colorize(a, np.isfinite(a), 0.0, max(smax, 0.1), HEAT_STOPS), res.bbox(), 0.0, max(smax, 0.1), "K",
                               "rise caused by the copper I²R alone", HEAT_STOPS))
    return out


def _map(ctx):
    findings, overlays, data, status = [], [], {}, "pass"
    rise_c = ctx.env("copper_rise_c")
    worst, n_parts, watts = None, 0, 0.0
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
        findings.append(Finding("info", f"{tag}{h['model'].capitalize()} convection: top {fmt(h['top'], 3)} W/m²K, bottom {fmt(h['bottom'], 3)} W/m²K "
                                f"(radiation included); {fmt(res.sol.q_in, 3)} W into the board, balance error {fmt(res.sol.balance_err * 100, 2)} %"))
        for w in res.warnings:
            findings.append(Finding("warning", f"{tag}{w}"))
            status = "warn" if status == "pass" else status
        findings += _missing_findings(ctx, o)
        overlays += _overlays(res)
    best = max((d["parts"][r]["t_board"] for d in data.values() for r in d["parts"]), default=None)
    summary = ((f"copper self-heating +{fmt(worst, 3)} K (limit {fmt(rise_c)} K); " if worst is not None else "")
               + (f"hottest part {fmt(best, 4)} °C" if best else "no part heat") + f"; {fmt(watts, 3)} W into the board")
    return Result(status, summary, findings, overlays, {"scenarios": data})


def _map_without(ctx):
    findings = []
    for name in ctx.scenarios():
        rows, missing = part_rows(ctx, name)
        findings += _missing_findings(ctx, Outcome(name, rows, [], missing))
    return Result("info", "no heat sources", findings)


def _junction(ctx):
    findings, rows, status = [], [], "pass"
    for name in ctx.scenarios():
        o = outcome(ctx, name)
        if o.result is None:
            continue
        tag = _tag(ctx, name)
        for row in o.rows:
            p = o.result.parts.get(row["ref"])
            if not p:
                continue
            tb, pw, th = p["t_board"], row["power"].value, row["theta_jb"]
            tj = tb + pw * th
            sev = "error" if tj > row["t_max"] else "warning" if tj > row["t_max"] - JUNCTION_WARN_C else "info"
            if th > 0:
                msg = (f"{tag}{row['ref']} ({row['value']}): junction {fmt(tj, 4)} °C = board {fmt(tb, 4)} °C + {fmt(pw, 3)} W × "
                       f"{fmt(th)} °C/W (limit {fmt(row['t_max'])} °C)")
            else:
                msg = (f"{tag}{row['ref']} ({row['value']}): board temperature only (no θjb), {fmt(tb, 4)} °C "
                       f"at {fmt(pw, 3)} W (limit {fmt(row['t_max'])} °C)")
            findings.append(Finding(sev, msg, _where(ctx, row["ref"]) | {"x": p["x"], "y": p["y"], "layer": p["layer"]},
                                    _prov(ctx, row) + [ctx.prov(f"θjb of {row['ref']}", row["theta_source"])],
                                    {"t_junction": tj, "t_board": tb, "theta_jb": th}))
            rows.append({"scenario": name, "ref": row["ref"], "t_board": tb, "t_junction": tj, "theta_jb": th, "t_max": row["t_max"]})
            status = "fail" if sev == "error" else "warn" if sev == "warning" and status == "pass" else status
    if not rows:
        return Result("info", "no part dissipates power into the board")
    worst = max(rows, key=lambda r: r["t_junction"] - r["t_max"])
    return Result(status, f"{len(rows)} parts; worst margin {fmt(worst['t_max'] - worst['t_junction'], 3)} K ({worst['ref']})",
                  findings, [], {"rows": rows})


def exposed_pad(fp):
    """The thermal/exposed pad of a footprint (pcbnew pad) or None: SMD footprints with 3+ pads."""
    import pcbnew
    pads = list(fp.Pads())
    smd = [p for p in pads if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD]
    if len(pads) < 3 or not smd:
        return None
    named = [p for p in smd if str(p.GetNumber()).upper() in ("EP", "0", "PAD")]
    if named:
        return named[0]
    area = lambda p: MM(p.GetSize().x) * MM(p.GetSize().y)
    big = max(smd, key=area)
    return big if area(big) >= PAD_AREA_MM2 or EXPOSED_PKG.search(fp.GetFPIDAsString()) else None


def _vias_in(ctx, pad):
    geom = pad_geom(pad, pad.GetLayer()).buffer(0.05)
    n = 0
    for t in ctx.board.GetTracks():
        if t.GetClass() == "PCB_VIA" and geom.contains(Point(MM(t.GetPosition().x), MM(t.GetPosition().y))):
            n += 1
    return n


def _vias(ctx):
    power = {}
    for name in ctx.scenarios():
        for row in outcome(ctx, name).rows:
            if not row["heatsink"] and row["power"].value >= VIA_MIN_W:
                prev = power.get(row["ref"])
                if prev is None or row["power"].value > prev["power"].value:
                    power[row["ref"]] = row
    findings, rows, status = [], [], "pass"
    for ref, row in sorted(power.items()):
        fp = ctx.board.FindFootprintByReference(ref)
        pad = exposed_pad(fp) if fp else None
        if pad is None:
            continue
        need, have = n_vias_needed(row["power"].value), _vias_in(ctx, pad)
        rows.append({"ref": ref, "power_w": row["power"].value, "needed": need, "vias": have})
        ok = have >= need
        status = "warn" if not ok else status
        findings.append(Finding("info" if ok else "warning",
                                f"{ref} ({row['value']}): {have} vias under its thermal pad for {fmt(row['power'].value, 3)} W "
                                f"(at least {need}, one per {VIA_W_PER_VIA} W)",
                                {"x": round(MM(pad.GetPosition().x), 3), "y": round(MM(pad.GetPosition().y), 3),
                                 "layer": ctx.stack.names[0], "refs": [ref]}, _prov(ctx, row)[:1], {"vias": have, "needed": need}))
    if not rows:
        return Result("info", f"no part above {VIA_MIN_W} W with an exposed pad")
    return Result(status, f"{len(rows)} parts with an exposed pad above {VIA_MIN_W} W", findings, [], {"rows": rows})


register(
    Check("thermal.map", "Thermal", "Coupled heat map", ["heat"], _map, _map_without),
    Check("thermal.junction", "Thermal", "Junction", ["heat"], _junction),
    Check("thermal.vias", "Thermal", "Thermal vias", ["heat"], _vias),
)
