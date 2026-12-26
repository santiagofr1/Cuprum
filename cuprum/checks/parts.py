"""Parts checks, passive side: resistor power and tantalum capacitor voltage (both derated at the board temperature), and the
voltage of the other capacitors."""
import re

from ..config import rating
from . import Check, Finding, Result, filters, fmt, register
from .thermal_data import derate_factor, outcome, part_rows, temp_under

MAX_LISTED = 25
CERAMIC_FP = re.compile(r"(^|:)C_(0201|0402|0603|0805|1206|1210|1808|1812|2010|2220)")
ELECTROLYTIC = re.compile(r"CP_Elec|CP_Radial|CP_Axial|CP_Polarized|Elec|(^|[ :_])CP([ :_]|$)", re.I)
TANTALUM = re.compile(r"Tant", re.I)
POLYMER = re.compile(r"poly|KO-?CAP", re.I)      # looked for in tantalum parts only; the others are taken as MnO2
FILM_FP = re.compile(r"C_Rect|C_Axial|MKT|MKS|MKP|FKP|FKS", re.I)


def net_volts(ctx, net):
    """Worst-case volts of a net: 0 for ground nets, else its v_max (None when unknown)."""
    if not net:
        return None
    v = ctx.v_max(net)
    if v is None and ctx.kind(net) == "ground":
        return 0.0
    return v


def part_nets(ctx, ref):
    return sorted({p["net"] for p in ctx.facts["pads"] if p["ref"] == ref and p["net"]})


def swing(ctx, a, b):
    """(largest voltage from one net to the other, higher net, lower net): each can be anywhere between its v_min and
    v_max, unless they are declared to move together. None when a v_max is unknown."""
    va, vb = net_volts(ctx, a), net_volts(ctx, b)
    if va is None or vb is None:
        return None
    if ctx.moves_with(a, b):
        return (va - vb, a, b) if va >= vb else (vb - va, b, a)
    ab, ba = va - (ctx.v_min(b) or 0), vb - (ctx.v_min(a) or 0)
    return (ab, a, b) if ab >= ba else (ba, b, a)


def volts_across(ctx, ref):
    """(largest voltage between two nets of the part, net a, net b) or None when fewer than two are known."""
    nets = part_nets(ctx, ref)
    found = [s for i, a in enumerate(nets) for b in nets[i + 1:] if (s := swing(ctx, a, b))]
    return max(found, key=lambda s: s[0]) if found else None


def part_where(ctx, ref):
    pads = [p for p in ctx.facts["pads"] if p["ref"] == ref]
    if not pads:
        return {"refs": [ref]}
    return {"x": round(sum(p["x"] for p in pads) / len(pads), 3), "y": round(sum(p["y"] for p in pads) / len(pads), 3),
            "layer": pads[0]["layers"][0] if pads[0]["layers"] else None, "refs": [ref]}


def listed(items):
    return ", ".join(items[:MAX_LISTED]) + (f" and {len(items) - MAX_LISTED} more" if len(items) > MAX_LISTED else "")


def _sev_status(findings):
    sev = {f.severity for f in findings}
    return "fail" if "error" in sev else "warn" if "warning" in sev else "pass"


def cited(text):
    return f" ({text})" if text else ""


# ---- resistors ----
def _resistors(ctx):
    findings, rows, unknown = [], [], {}
    for name in ctx.scenarios():
        res = outcome(ctx, name).result
        tag = f"[{name}] " if len(ctx.scenarios()) > 1 else ""
        for row in part_rows(ctx, name)[0]:
            if row["role"] != "resistor" or not ctx.judges_part(row["ref"]):
                continue
            ref, P = row["ref"], row["power"].value
            part = ctx.inferred.parts[ref]
            t = temp_under(ctx, res, ref)
            rated_w, cite = rating(ctx.declared, ref, part, "p_rated_w")
            if not rated_w.known:
                unknown[ref] = max(P, unknown.get(ref, 0))
                continue
            t_used = t if t is not None else ctx.env("ambient_c")
            rated = rated_w.value
            allowed = rated * derate_factor(t_used)
            sev = "error" if P > allowed else "warning" if P > 0.5 * allowed else "info"
            why = (f"{tag}{ref} ({part.value}): {fmt(P, 3)} W against {fmt(rated)} W rating derated to {fmt(allowed, 3)} W "
                   f"at {fmt(t_used, 3)} °C" + ("" if t is not None else " (ambient: no thermal result)")
                   + f" ({fmt(P / allowed * 100, 3) if allowed > 0 else 'inf'} %)")
            rows.append({"scenario": name, "ref": ref, "power_w": P, "rated_w": rated, "allowed_w": allowed, "t_board": t})
            rail = [ctx.v_prov(row["rail"])] if row["rail"] else []
            findings.append(Finding(sev, why, part_where(ctx, ref),
                                    [ctx.prov(f"power of {ref}" + cited(row["power"].why if rail else ""), row["power"].source), *rail,
                                     ctx.prov(f"rating of {ref}" + cited(cite), rated_w.source),
                                     ctx.env_prov("ambient_c", "ambient")], {"ratio": P / allowed if allowed > 0 else None}))
    if unknown:
        refs = sorted(unknown, key=lambda r: -unknown[r])
        findings.append(Finding("info", "No power rating known for " + listed([f"{r} ({fmt(unknown[r], 3)} W)" for r in refs]) +
                                ": write it in the value (for example '0R02 3W') or add a 'Power' field",
                                part_where(ctx, refs[0]) | {"refs": refs}, [ctx.prov("resistor rating", "missing")]))
    if not rows and not unknown:
        return Result("info", "no resistor has a known power")
    over = [r for r in rows if r["power_w"] > r["allowed_w"]]
    return Result(_sev_status(findings) if rows else "info",
                  f"{len(rows)} resistors checked, {len(over)} over their derated rating"
                  + (f", {len(unknown)} without a rating" if unknown else "")
                  + "; derating: 100 % up to 70 °C, linear to 0 at 155 °C (thick film)", findings, [],
                  {"rows": rows, "unknown": sorted(unknown)})


# ---- capacitors ----
def cap_kind(p):
    fp = p.footprint
    if TANTALUM.search(f"{fp} {p.value}"):
        return "tantalum"
    if ELECTROLYTIC.search(f"{fp} {p.lib} {p.value}"):
        return "electrolytic"
    if CERAMIC_FP.search(fp) or (re.fullmatch(r"Device C", p.lib.strip()) and not FILM_FP.search(fp)):
        return "ceramic"
    return "other"


def category_share(t_c, polymer=False):
    """Category voltage of a solid tantalum capacitor over its rated voltage: 1 up to 85 C (polymer: 105 C), linear to 2/3 at
    125 C. Above 125 C, the limit of a standard part, the same line goes on."""
    knee = 105.0 if polymer else 85.0
    return max(0.0, 1.0 - max(0.0, t_c - knee) / (125.0 - knee) / 3.0)


def _hottest(ctx, ref):
    """(°C, what it is) of a part: the hottest board under it in any scenario, else the ambient."""
    found = [t for name in ctx.scenarios() if (t := temp_under(ctx, outcome(ctx, name).result, ref)) is not None]
    if found:
        return max(found), "board under it"
    assumed = ", assumed" if ctx.merged["environment"]["ambient_c"]["source"] == "default" else ""
    return ctx.env("ambient_c"), f"ambient{assumed}: no thermal result"


def _capacitors(ctx):
    findings, rows, unknown = [], [], []
    for ref, p in ctx.inferred.parts.items():
        if p.role != "capacitor" or not ctx.judges_part(ref):
            continue
        across = volts_across(ctx, ref)
        rated_v, cite = rating(ctx.declared, ref, p, "v_rated")
        if not rated_v.known:
            unknown.append((ref, across[0] if across else None))
            continue
        if across is None:
            continue
        v, kind, rated = across[0], cap_kind(p), rated_v.value
        limit, warn_at = {"ceramic": (1.0, 0.5), "electrolytic": (0.8, None), "tantalum": (0.5, None)}.get(kind, (1.0, None))
        allowed, row, heat = rated, {"ref": ref, "kind": kind, "v": v, "rated": rated}, []
        if kind == "tantalum":
            t, basis = _hottest(ctx, ref)
            polymer = bool(POLYMER.search(" ".join([p.value, p.lib, p.footprint, *p.fields.values()])))
            allowed = rated * category_share(t, polymer)
            row.update(t_c=t, category_v=allowed, polymer=polymer)
            heat = [ctx.prov(f"temperature of {ref} ({basis})", "inferred"), ctx.env_prov("ambient_c", "ambient")]
        sev = "error" if v > limit * allowed else "warning" if warn_at and v > warn_at * rated else None
        rows.append(row)
        if sev:
            extra = (" (a ceramic loses capacitance under DC bias: check the datasheet curve)" if sev == "warning" else
                     f" (derating limit for tantalum caps: {fmt(limit * 100)} % of the category voltage, which is {fmt(allowed, 3)} V "
                     f"for {'polymer' if polymer else 'MnO2'} at {fmt(t, 3)} °C, {basis})" if kind == "tantalum" else
                     f" (derating limit for {kind} caps: {fmt(limit * 100)} % of the rating)" if kind != "other" else "")
            findings.append(Finding(sev, f"{ref} ({p.value}, {kind}): {fmt(v, 4)} V across ({across[1]} to {across[2]}) against "
                                    f"{fmt(rated)} V rated{extra}", part_where(ctx, ref),
                                    [ctx.prov(f"v_max of {across[1]}", _net_source(ctx, across[1])),
                                     ctx.prov(f"v_max of {across[2]}", _net_source(ctx, across[2])),
                                     ctx.prov(f"rated voltage of {ref}" + cited(cite), rated_v.source), *heat], {"v": v, "rated": rated}))
    if unknown:
        unknown.sort(key=lambda u: -(u[1] or 0))
        findings.append(Finding("info", f"{len(unknown)} capacitors need a rated voltage (write it in the value, for example "
                                "'10uF/50V', or add a Cuprum_Vmax field): " +
                                listed([f"{r} ({fmt(v, 3)} V)" if v is not None else r for r, v in unknown]),
                                {"refs": [r for r, _ in unknown]}, [ctx.prov("capacitor ratings", "missing")]))
    if not rows and not unknown:
        return Result("info", "no capacitors")
    return Result(_sev_status(findings) if rows else "info",
                  f"{len(rows)} capacitors checked, {sum(1 for f in findings if f.severity == 'error')} over their limit, "
                  f"{len(unknown)} without a rated voltage", findings, [], {"rows": rows, "unknown": [r for r, _ in unknown]})


def _net_source(ctx, net):
    n = ctx.net(net)
    return n["v_max"]["source"] if n else "missing"


def _resistor_refs(ctx):
    return [row["ref"] for name in ctx.scenarios() for row in part_rows(ctx, name)[0] if row["role"] == "resistor"]


def _has_tantalum(ctx):
    """Only a tantalum capacitor is judged at a temperature: without one the thermal solve is not worked out."""
    return any(p.role == "capacitor" and cap_kind(p) == "tantalum" for p in ctx.inferred.parts.values())


def _capacitor_refs(ctx):
    return [ref for ref, p in ctx.inferred.parts.items() if p.role == "capacitor"]


register(
    Check("parts.resistors", "Parts", "Resistor power", ["heat"], _resistors,
          inputs=("board", "inferred", "settings.parts", "settings.nets", "settings.environment", "settings.currents", "thermal"),
          corners=True, scope=filters.parts(_resistor_refs)),
    Check("parts.capacitors", "Parts", "Capacitor voltage", ["v_max"], _capacitors,
          inputs=("board", "inferred", "settings.parts", "settings.nets", "settings.environment", "settings.currents", "thermal"),
          corners=True, scope=filters.parts(_capacitor_refs), uses_artifacts=_has_tantalum),
)
