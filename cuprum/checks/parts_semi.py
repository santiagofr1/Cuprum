"""Parts checks, semiconductor side: voltage across diodes, MOSFETs, BJTs, TVS and regulators, and the DC SOA."""
import math
import re

from ..config import rating
from ..model.settings import source_of
from ..infer_parts import through_current
from . import Check, Finding, Result, filters, fmt, register
from .parts import _net_source, _sev_status, cited, listed, part_where, volts_across
from .thermal_data import outcome, part_rows, sink_rows, temp_under

TVS = re.compile(r"TVS|SMAJ|SMBJ|SMCJ|SMDJ|SMF\d|P6KE|P4KE|1\.5KE|PESD|TPD\d|ESD", re.I)
FET = re.compile(r"FET|MOS", re.I)
WARN_FRACTION = 0.8
SOA_INFO_W = 1.0
SOA_REF_C = 25.0          # case temperature of the SOA figure of a datasheet


def semis(ctx):
    """Refs of diodes (not LEDs), transistors and regulators."""
    return [ref for ref, p in ctx.inferred.parts.items()
            if (p.role in ("diode", "transistor") or ref in ctx.inferred.regulators) and p.role != "led"]


def is_tvs(p):
    return p.role == "diode" and bool(TVS.search(f"{p.value} {p.lib} {p.fields.get('Description', '')}"))


def _voltage(ctx):
    findings, rows, unknown = [], [], []
    for ref in semis(ctx):
        if not ctx.judges_part(ref):
            continue
        p = ctx.inferred.parts[ref]
        across = volts_across(ctx, ref)
        value, cite = rating(ctx.declared, ref, p, "v_rated")
        rated = value.value if value.source != "inferred" else None       # never a voltage read from the value text
        if rated is None:
            unknown.append((ref, across[0] if across else None))
            continue
        if across is None:
            continue
        v, tvs = across[0], is_tvs(p)
        rows.append({"ref": ref, "v": v, "rated": rated, "tvs": tvs})
        prov = [ctx.prov(f"v_max of {across[1]}", _net_source(ctx, across[1])), ctx.prov(f"v_max of {across[2]}", _net_source(ctx, across[2])),
                ctx.prov(f"Vmax of {ref}" + cited(cite), value.source)]
        if tvs:
            if v > rated:
                findings.append(Finding("warning", f"{ref} ({p.value}, TVS): the protected net can reach {fmt(v, 4)} V, above its {fmt(rated)} V "
                                        f"stand-off: it will conduct in normal operation", part_where(ctx, ref), prov, {"v": v, "rated": rated}))
        elif v > rated or v > WARN_FRACTION * rated:
            findings.append(Finding("error" if v > rated else "warning",
                                    f"{ref} ({p.value}): {fmt(v, 4)} V across ({across[1]} to {across[2]}) against {fmt(rated)} V rated "
                                    f"({fmt(v / rated * 100, 3)} %)", part_where(ctx, ref), prov, {"v": v, "rated": rated}))
    if unknown:
        unknown.sort(key=lambda u: -(u[1] or 0))
        findings.append(Finding("info", f"{len(unknown)} diodes, transistors and regulators have no rated voltage; add a Cuprum_Vmax "
                                "field (or a Vmax/Voltage field): " + listed([f"{r} ({fmt(v, 3)} V)" if v is not None else r for r, v in unknown]),
                                {"refs": [r for r, _ in unknown]}, [ctx.prov("semiconductor ratings", "missing")]))
    if not rows and not unknown:
        return Result("info", "no diodes, transistors or regulators")
    return Result(_sev_status(findings) if rows else "info",
                  f"{len(rows)} parts checked, {len(unknown)} without a rated voltage", findings, [],
                  {"rows": rows, "unknown": [r for r, _ in unknown]})


def soa_current(points, v):
    """Allowed current at v volts on the DC SOA line given as [V, A] points (log-log interpolation).

    Below the first point the line is flat at its current; above the last point nothing is allowed."""
    pts = sorted((float(a), float(b)) for a, b in points if a > 0 and b > 0)
    if not pts:
        return None
    if v <= pts[0][0]:
        return pts[0][1]
    if v > pts[-1][0]:
        return 0.0
    for (v0, i0), (v1, i1) in zip(pts, pts[1:]):
        if v0 <= v <= v1:
            t = (math.log(v) - math.log(v0)) / (math.log(v1) - math.log(v0)) if v1 > v0 else 0.0
            return math.exp(math.log(i0) + t * (math.log(i1) - math.log(i0)))
    return pts[-1][1]


def soa_derating(t_case, t_max):
    """Share of the 25 °C SOA current that is left with the case at t_case, for a junction limit t_max (TI SLUAAO2 eq. 1)."""
    if t_max <= SOA_REF_C:
        return 0.0
    return min(1.0, max(0.0, (t_max - t_case) / (t_max - SOA_REF_C)))


def _case_temp(ctx, scenario, ref):
    """(°C, what it is, []) of the case of a part, or (None, "", what is missing to know it).

    On a heatsink it comes from the thermal resistances. On the board it is the board under the part, which the case is not
    colder than."""
    sink = next((s for s in sink_rows(ctx, scenario) if s["ref"] == ref), None)
    if sink:
        if sink["t_case"] is not None:
            return sink["t_case"], "case on its heatsink", []
        return None, "", [m for m in sink["missing"] if not m.startswith("θjc")]        # the case does not take θjc
    if not any(r["ref"] == ref for r in part_rows(ctx, scenario)[0]):
        return None, "", [f"power of {ref}"]
    t = temp_under(ctx, outcome(ctx, scenario).result, ref)
    return (None, "", ["a thermal solve of the board"]) if t is None else (t, "board under it", [])


def _t_max(ctx, ref):
    """(junction limit in °C, its source) of a part."""
    d, p = ctx.declared.parts.get(ref), ctx.inferred.parts[ref]
    if d is not None and d.t_max_c is not None:
        return d.t_max_c, source_of(d, "t_max_c")
    return p.t_max_c.value, p.t_max_c.source


def _currents_source(ctx, scenario):
    found = {c.source for c in ctx.scenarios().get(scenario, [])}
    return next((s for s in ("proposed", "inferred") if s in found), "declared")


def _hot_fets(ctx):
    """(ref, W) of the MOSFETs that dissipate enough to ask for their SOA, per scenario."""
    for name in ctx.scenarios():
        for row in part_rows(ctx, name)[0]:
            p = ctx.inferred.parts[row["ref"]]
            if p.role == "transistor" and FET.search(f"{p.lib} {p.value}") and row["power"].value > SOA_INFO_W:
                yield row["ref"], row["power"].value


def _soa_parts(ctx):
    return [r for r, d in ctx.declared.parts.items() if d.soa] + [ref for ref, _w in _hot_fets(ctx)]


def _soa(ctx):
    findings, rows = [], []
    declared = {r: d for r, d in ctx.declared.parts.items() if d.soa and ctx.judges_part(r)}
    for name in ctx.scenarios():
        tag = f"[{name}] " if len(ctx.scenarios()) > 1 else ""
        cfg = ctx.scenario_cfg(name)
        for ref, d in sorted(declared.items()):
            across = volts_across(ctx, ref)
            amps = through_current(ref, cfg)
            if across is None or not amps:
                findings.append(Finding("info", f"{tag}{ref}: SOA not checked, "
                                        + ("its voltage is unknown (fill in the nets it touches)" if across is None else "no current case goes through it"),
                                        part_where(ctx, ref)))
                continue
            v = across[0]
            line = soa_current(d.soa, v)
            t_max, t_max_source = _t_max(ctx, ref)
            t_case, basis, unknown = _case_temp(ctx, name, ref)
            # without a case temperature the air is all there is to derate with: the case can only be hotter
            factor = soa_derating(ctx.env("ambient_c") if t_case is None else t_case, t_max)
            allowed = None if line is None else line * factor
            rows.append({"scenario": name, "ref": ref, "v": v, "amps": amps, "allowed": allowed, "allowed_25c": line,
                         "t_case": t_case, "t_max": t_max, "derating": factor})
            out = allowed is None or amps > allowed
            limit = f"Tj max {fmt(t_max)} °C" + (" assumed" if t_max_source == "default" else "")
            if t_case is None:
                why = (f"{fmt(line, 3)} A at 25 °C, derated only for the {fmt(ctx.env('ambient_c'))} °C of the air, {limit}; its "
                       f"case temperature is unknown (missing {'; '.join(unknown)}) and a hotter case allows less")
                heat = [ctx.prov(f"case temperature of {ref}", "missing"), ctx.env_prov("ambient_c", "ambient")]
            else:
                why = f"{fmt(line, 3)} A at 25 °C, derated for the {basis} at {fmt(t_case, 4)} °C, {limit}"
                heat = [ctx.prov(f"case temperature of {ref} ({basis})", "inferred")]
            findings.append(Finding("error" if out else "warning" if t_case is None else "info",
                                    f"{tag}{ref}: {fmt(amps, 3)} A at {fmt(v, 4)} V is " +
                                    (f"outside the DC SOA line (allowed {fmt(allowed, 3)} A at that voltage: {why})" if out else
                                     f"inside the DC SOA line (allowed {fmt(allowed, 3)} A: {why}; margin "
                                     f"{fmt((1 - amps / allowed) * 100, 3)} %)"),
                                    part_where(ctx, ref),
                                    [ctx.prov(f"SOA of {ref}", source_of(d, "soa")),
                                     ctx.prov(f"currents of scenario '{name}'", _currents_source(ctx, name)),
                                     ctx.prov(f"v_max of {across[1]}", _net_source(ctx, across[1])),
                                     ctx.prov(f"Tmax of {ref}", t_max_source), *heat], {"amps": amps, "v": v}))
    missing = {}
    for ref, w in _hot_fets(ctx):
        if ref not in declared and ctx.judges_part(ref):
            missing[ref] = max(missing.get(ref, 0.0), w)
    for ref, w in sorted(missing.items()):
        findings.append(Finding("info", f"{ref}: dissipates {fmt(w, 3)} W; declare the DC SOA from the datasheet "
                                "(Parts tab, points of V and A)", part_where(ctx, ref), [ctx.prov(f"SOA of {ref}", "missing")]))
    if not declared and not missing:
        return Result("info", "no part has a declared SOA")
    return Result(_sev_status(findings) if rows else "info",
                  f"{len(rows)} operating points checked, {len(missing)} MOSFETs above {SOA_INFO_W} W without SOA data",
                  findings, [], {"rows": rows})


# ---- dissipation against the rated power ----
def _rated_parts(ctx):
    """Refs, but resistors (they have their own check), whose rated power cuprum.toml says."""
    return [r for r, d in sorted(ctx.declared.parts.items())
            if d.p_rated_w is not None and (p := ctx.inferred.parts.get(r)) is not None and p.role != "resistor"]


def _dissipation(ctx):
    refs = [r for r in _rated_parts(ctx) if ctx.judges_part(r)]
    if not refs:
        return Result("info", "no part but the resistors has a rated power ([parts.REF] p_rated_w)")
    findings, rows = [], []
    for name in ctx.scenarios():
        tag = f"[{name}] " if len(ctx.scenarios()) > 1 else ""
        for row in part_rows(ctx, name)[0]:
            if row["ref"] not in refs:
                continue
            ref, power = row["ref"], row["power"].value
            value, cite = rating(ctx.declared, ref, ctx.inferred.parts[ref], "p_rated_w")
            ratio = power / value.value
            rows.append({"scenario": name, "ref": ref, "power_w": power, "rated_w": value.value})
            findings.append(Finding("error" if ratio > 1 else "warning" if ratio > 0.5 else "info",
                f"{tag}{ref}: {fmt(power, 3)} W against {fmt(value.value)} W rated ({fmt(ratio * 100, 3)} %), not derated "
                "for the temperature", part_where(ctx, ref),
                [ctx.prov(f"power of {ref}", row["power"].source), ctx.prov(f"rated power of {ref}" + cited(cite), value.source)],
                {"ratio": ratio}))
    unknown = sorted(set(refs) - {r["ref"] for r in rows})
    if unknown:
        findings.append(Finding("warning", f"the dissipation of {listed(unknown)} is unknown: not checked against its rating",
                                {"refs": unknown}, [ctx.prov("part powers", "missing")]))
    return Result(_sev_status(findings), f"{len(rows)} operating points against a rated power, {len(unknown)} parts of unknown power",
                  findings, [], {"rows": rows, "unknown": unknown})


register(
    Check("parts.dissipation", "Parts", "Semiconductor power", [], _dissipation,
          inputs=("board", "inferred", "settings.nets", "settings.parts", "settings.currents"), corners=True,
          scope=filters.parts(_rated_parts)),
    Check("parts.semis", "Parts", "Semiconductor voltage", ["v_max"], _voltage, inputs=("board", "inferred", "settings.nets", "settings.parts"),
          scope=filters.parts(semis)),
    Check("parts.soa", "Parts", "SOA", [], _soa, inputs=("board", "inferred", "settings.nets", "settings.parts", "settings.currents",
                                                         "settings.environment", "settings.stackup", "thermal"), corners=True,
          scope=filters.parts(_soa_parts), uses_artifacts=lambda ctx: any(d.soa for d in ctx.declared.parts.values())),
)
