"""Voltage checks from the DC solution: drop, ground offset, Kelvin sense. Clearance by voltage lives in voltage_clear."""
import numpy as np


from . import Check, Finding, Result, fmt, register
from .maps import POTENTIAL_STOPS, colorize, overlay

DROP_WARN_FRACTION = 0.02
GROUND_WARN_MV = 10.0
KELVIN_FAIL, KELVIN_WARN = 0.01, 0.005
SHUNT_MAX_OHM = 0.1
SENSE_ROLES = {"resistor", "ic"}
ANALOG_PART_ROLES = {"ic", "transistor"}


def _solved(ctx, case, findings):
    try:
        res = ctx.dc(case)
    except ValueError as e:
        findings.append(Finding("error", f"Case '{case.name}': {e}", {"net": case.net}, ctx.case_prov(case)))
        return None
    for e in res.errors:
        findings.append(Finding("error", f"Case '{case.name}': {e}", {"net": case.net}, ctx.case_prov(case)))
    return res


def _drop(ctx):
    findings, overlays, rows = [], [], []
    status_warn, any_known = False, False
    for case in ctx.cases():
        res = _solved(ctx, case, findings)
        if res is None:
            continue
        vmax = ctx.v_max(case.net)
        known = bool(vmax)
        any_known |= known
        biggest = max((abs(d["mv"]) for d in res.drops if not d["ref"]), default=0.0)
        rows.append({"case": case.name, "net": case.net, "max_drop_mv": biggest, "loss_w": res.loss_w,
                     "drops": res.drops})
        prov = ctx.case_prov(case) + ([ctx.v_prov(case.net)] if known else [])
        for d in res.drops:
            if d["ref"]:
                continue
            over = known and abs(d["mv"]) > DROP_WARN_FRACTION * vmax * 1000
            msg = (f"'{case.name}': {d['label']} sits {fmt(d['mv'], 4)} mV from {res.drops[0]['label']} at {fmt(d['amps'])} A"
                   + (f" ({fmt(abs(d['mv']) / (vmax * 10), 3)} % of {fmt(vmax)} V)" if known else ""))
            findings.append(Finding("warning" if over else "info", msg, {"net": case.net}, prov, {"mv": d["mv"]}))
            status_warn |= over
        findings.append(Finding("info", f"'{case.name}': copper loss {fmt(res.loss_w, 3)} W "
                                f"(grid step {fmt(res.step)} mm)", {"net": case.net}, prov, {"loss_w": res.loss_w}))
        allv = np.concatenate([res.V[n][res.live[n]] for n in res.stack.names if res.live[n].any()]) * 1000
        lo, hi = float(allv.min()), float(allv.max())
        for name in res.stack.names:
            if res.live[name].any():
                overlays.append(overlay(f"potential:{case.index}:{name}", f"Potential · {case.name} · {name}", name, case.name,
                                        colorize(res.V[name] * 1000, res.live[name], lo, hi, POTENTIAL_STOPS),
                                        res.image_bbox(), lo, hi, "mV", "potential relative to " + res.drops[0]["label"],
                                        POTENTIAL_STOPS))
    if not rows:
        return Result("fail" if findings else "info", "no solvable cases", findings)
    worst = max(rows, key=lambda r: r["max_drop_mv"])
    status = "warn" if status_warn else "pass" if any_known else "info"
    return Result(status, f"largest drop {fmt(worst['max_drop_mv'], 3)} mV ('{worst['case']}'); total loss "
                          f"{fmt(sum(r['loss_w'] for r in rows), 3)} W", findings, overlays, {"rows": rows})


def _ground(ctx):
    findings, rows = [], []
    analog_refs = set()
    for p in ctx.facts["pads"]:
        part = ctx.inferred.parts.get(p["ref"])
        if part and part.role in ANALOG_PART_ROLES and ctx.kind(p["net"]) == "analog":
            analog_refs.add(p["ref"])
    n_cases = 0
    for case in ctx.cases():
        if ctx.kind(case.net) != "ground":
            continue
        n_cases += 1
        res = _solved(ctx, case, findings)
        if res is None:
            continue
        for ref in sorted(analog_refs):
            for pad in sorted((p for p in ctx.facts["pads"] if p["ref"] == ref and p["net"] == case.net), key=lambda p: p["id"]):
                v = res.pad_potential(ctx.pads(pad["id"]))
                if v is None:
                    continue
                mv = v * 1000
                rows.append({"case": case.name, "pad": pad["id"], "mv": mv})
                over = abs(mv) > GROUND_WARN_MV
                findings.append(Finding("warning" if over else "info",
                    f"{pad['id']} (ground of {ref}) is {fmt(mv, 4)} mV from {res.drops[0]['label']} in '{case.name}'",
                    {"x": round(pad["x"], 3), "y": round(pad["y"], 3), "layer": pad["layers"][0], "net": case.net, "refs": [ref]},
                    ctx.case_prov(case), {"mv": mv}))
    if not n_cases:
        return Result("info", "no current case is on a ground net")
    over = [r for r in rows if abs(r["mv"]) > GROUND_WARN_MV]
    note = ("; differential measurements cancel this offset, only single-ended ground references see it")
    return Result("warn" if over else "pass",
                  f"{len(rows)} ground pins of analog parts, maximum {fmt(max((abs(r['mv']) for r in rows), default=0), 3)} mV"
                  + note, findings, [], {"rows": rows})


def _kelvin(ctx):
    findings, rows = [], []
    shunts = {r: p for r, p in ctx.inferred.parts.items()
              if p.role == "resistor" and p.num is not None and 0 < p.num <= SHUNT_MAX_OHM}
    analog_pins = {}
    for p in ctx.facts["pads"]:
        if ctx.kind(p["net"]) == "analog":
            analog_pins.setdefault(p["ref"], set()).add(p["id"])
    n = 0
    for case in ctx.cases():
        res = None
        for ref, shunt in sorted(shunts.items()):
            spads = [p for p in ctx.facts["pads"] if p["ref"] == ref and p["net"] == case.net]
            if not spads:
                continue
            if res is None:
                res = _solved(ctx, case, findings)
                if res is None:
                    break
            for sp in spads:
                v_sh = res.pad_potential(ctx.pads(sp["id"]))
                if v_sh is None:
                    continue
                inj = next((i for i in case.injections if sp["id"] == i.label), None)
                amps = abs(inj.amps) if inj else case.amps
                drop_mv = amps * shunt.num * 1000
                if ctx.kind(case.net) == "ground":
                    continue  # on a ground net every analog pad would count: the Ground offset check covers it
                roles = SENSE_ROLES
                inj_ids = {i.label for i in case.injections}
                sense = [p for p in ctx.facts["pads"] if p["net"] == case.net and p["ref"] != ref and
                         p["id"] not in inj_ids and

                         ctx.inferred.parts.get(p["ref"]) and ctx.inferred.parts[p["ref"]].role in roles and
                         analog_pins.get(p["ref"])]
                for pad in sorted(sense, key=lambda p: p["id"]):
                    v = res.pad_potential(ctx.pads(pad["id"]))
                    if v is None or drop_mv <= 0:
                        continue
                    n += 1
                    err = (v - v_sh) * 1000
                    frac = abs(err) / drop_mv
                    sev = "error" if frac > KELVIN_FAIL else "warning" if frac > KELVIN_WARN else "info"
                    rows.append({"shunt": ref, "pad": pad["id"], "case": case.name, "error_mv": err, "drop_mv": drop_mv})
                    findings.append(Finding(sev,
                        f"Shunt {ref} ({shunt.value}): sense pin {pad['id']} sees {fmt(err, 3)} mV of error "
                        f"({fmt(frac * 100, 3)} % of the {fmt(drop_mv, 4)} mV drop at {fmt(amps)} A) in '{case.name}'",
                        {"x": round(pad["x"], 3), "y": round(pad["y"], 3), "layer": pad["layers"][0], "net": case.net,
                         "refs": [ref, pad["ref"]]},
                        ctx.case_prov(case) + [ctx.prov(f"value of {ref} {shunt.value}", "inferred")],
                        {"error_mv": err, "drop_mv": drop_mv, "fraction": frac}))
    if not shunts:
        return Result("info", "no shunts (resistors <= 0.1 ohm) in the schematic")
    if not n:
        return Result("info", "no shunt has sense pads on the case nets", findings, [], {"rows": rows})
    worst = max(abs(r["error_mv"]) / r["drop_mv"] for r in rows)
    status = "fail" if worst > KELVIN_FAIL else "warn" if worst > KELVIN_WARN else "pass"
    return Result(status, f"{n} sense points; worst error {fmt(worst * 100, 3)} % of the shunt drop", findings, [],
                  {"rows": rows})


register(
    Check("voltage.drop", "Voltage", "DC drop", ["currents"], _drop),
    Check("voltage.ground", "Voltage", "Ground offset", ["currents", "schematic"], _ground),
    Check("voltage.kelvin", "Voltage", "Kelvin sense", ["currents", "schematic"], _kelvin),
)

from . import voltage_clear  # noqa: E402,F401  (registers the clearance check after the others)
