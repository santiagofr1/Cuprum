"""Voltage checks from the DC solution: drop, ground offset, Kelvin sense. Clearance by voltage lives in voltage_clear."""
import numpy as np


from ..model.settings import source_of
from . import Check, Finding, Result, filters, fmt, register
from .maps import POTENTIAL_STOPS, overlay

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
    for case in ctx.judged_cases():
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
                                + ("(triangular mesh)" if res.flow else f"(grid step {fmt(res.step)} mm)"), {"net": case.net}, prov, {"loss_w": res.loss_w}))
        allv = np.concatenate([res.V[n][res.live[n]] for n in res.stack.names if res.live[n].any()]) * 1000
        lo, hi = float(allv.min()), float(allv.max())
        for name in res.stack.names:
            if res.live[name].any():
                overlays.append(overlay(f"potential:{case.index}:{name}", f"Potential · {case.name} · {name}", name, case.name,
                                        res.V[name] * 1000, res.live[name],
                                        res.image_bbox(), lo, hi, "mV", "potential relative to " + res.drops[0]["label"],
                                        POTENTIAL_STOPS))
    if not rows:
        return Result("fail" if findings else "info", "no solvable cases", findings)
    worst = max(rows, key=lambda r: r["max_drop_mv"])
    status = "warn" if status_warn else "pass" if any_known else "info"
    return Result(status, f"largest drop {fmt(worst['max_drop_mv'], 3)} mV ('{worst['case']}'); total loss "
                          f"{fmt(sum(r['loss_w'] for r in rows), 3)} W", findings, overlays, {"rows": rows})


def _analog_refs(ctx):
    found = set()
    for p in ctx.facts["pads"]:
        part = ctx.inferred.parts.get(p["ref"])
        if part and part.role in ANALOG_PART_ROLES and ctx.kind(p["net"]) == "analog":
            found.add(p["ref"])
    return found


def _ground(ctx):
    findings, rows = [], []
    analog_refs = _analog_refs(ctx)
    n_cases = 0
    for case in ctx.cases():
        if ctx.kind(case.net) != "ground":
            continue
        n_cases += 1
        judged = [ref for ref in sorted(analog_refs) if ctx.judges_pin(ref, case.net)]
        if ctx.selection and not judged:
            continue
        res = _solved(ctx, case, findings)
        if res is None:
            continue
        for ref in judged:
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


def _pads_of(ctx, ref):
    return [p for p in ctx.facts["pads"] if p["ref"] == ref]


def _opamp_other_input(ctx, net):
    """Nets on the other input of every op-amp that has an input on `net`: the two inputs of a unit are the "+" and "-"
    pins with neighbouring numbers."""
    nl, out = ctx.netlist, []
    for node in nl.nets.get(net, []):
        if node.pinfunction not in ("+", "-") or not node.pin.isdigit():
            continue
        for pin, (other, fn, _t) in nl.pins_of(node.ref).items():
            if fn in ("+", "-") and fn != node.pinfunction and pin.isdigit() and abs(int(pin) - int(node.pin)) == 1:
                out.append(other)
    return out


def _sense_ref(ctx, shunt, resistor, ground):
    """(ground pad id, how it was found) the low side of `shunt` is measured from, for the sense pin on `resistor`:
    declared on the shunt, else the grounded resistor on the other input of the op-amp that `resistor` feeds."""
    declared = ctx.declared.parts.get(shunt)
    if declared and declared.sense_ref:
        return declared.sense_ref, source_of(declared, "sense_ref")
    found = set()
    for pad in _pads_of(ctx, resistor):
        if pad["net"] == ground or ctx.kind(pad["net"]) == "ground":
            continue
        for other in _opamp_other_input(ctx, pad["net"]):
            for node in ctx.netlist.nets.get(other, []):
                if node.ref.startswith("R") and node.ref != resistor:
                    found.update(p["id"] for p in _pads_of(ctx, node.ref) if p["net"] == ground)
    return (found.pop(), "inferred") if len(found) == 1 else (None, None)


def _shunt_ground(ctx, shunt, high_net):
    """The ground net of a shunt that sits between `high_net` and ground, or None."""
    others = {p["net"] for p in _pads_of(ctx, shunt) if p["net"] != high_net}
    return next((n for n in sorted(others) if ctx.kind(n) == "ground"), None)


def _low_side(ctx, shunt, ground, scenario, ref, findings):
    """(signed error in volts of `ref` against the ground pad of the shunt, case name) from the ground case of the
    scenario that passes current through that pad, or None."""
    pads = [p for p in _pads_of(ctx, shunt) if p["net"] == ground]
    for case in ctx.cases():
        if case.net != ground or case.scenario != scenario:
            continue
        for pad in pads:
            if not any(i.label == pad["id"] for i in case.injections):
                continue
            res = _solved(ctx, case, findings)
            if res is None:
                return None
            a, b = res.pad_potential(ctx.pads(pad["id"])), res.pad_potential(ctx.pads(ref))
            if a is not None and b is not None:
                return b - a, case.name
    return None


def _shunts(ctx):
    return {r: p for r, p in ctx.inferred.parts.items()
            if p.role == "resistor" and p.num is not None and 0 < p.num <= SHUNT_MAX_OHM}


def _kelvin(ctx):
    findings, rows, unverified = [], [], set()
    shunts = _shunts(ctx)
    analog_pins = {}
    for p in ctx.facts["pads"]:
        if ctx.kind(p["net"]) == "analog":
            analog_pins.setdefault(p["ref"], set()).add(p["id"])
    for case in ctx.cases():
        if ctx.kind(case.net) == "ground":
            continue  # on a ground net every analog pad would count: it enters through the low side of each shunt
        res = None
        for ref, shunt in sorted(shunts.items()):
            spads = [p for p in _pads_of(ctx, ref) if p["net"] == case.net]
            if not spads or not ctx.judges_pin(ref, case.net):
                continue
            if res is None:
                res = _solved(ctx, case, findings)
                if res is None:
                    break
            ground = _shunt_ground(ctx, ref, case.net)
            for sp in spads:
                v_sh = res.pad_potential(ctx.pads(sp["id"]))
                if v_sh is None:
                    continue
                inj = next((i for i in case.injections if sp["id"] == i.label), None)
                amps = abs(inj.amps) if inj else case.amps
                drop_mv = amps * shunt.num * 1000
                inj_ids = {i.label for i in case.injections}
                sense = [p for p in ctx.facts["pads"] if p["net"] == case.net and p["ref"] != ref and
                         p["id"] not in inj_ids and
                         ctx.inferred.parts.get(p["ref"]) and ctx.inferred.parts[p["ref"]].role in SENSE_ROLES and
                         analog_pins.get(p["ref"])]
                for pad in sorted(sense, key=lambda p: p["id"]):
                    v = res.pad_potential(ctx.pads(pad["id"]))
                    if v is None or drop_mv <= 0:
                        continue
                    high = (v - v_sh) * 1000
                    low, note, prov = None, "", []
                    if ground:
                        low_pad, how = _sense_ref(ctx, ref, pad["ref"], ground)
                        found = _low_side(ctx, ref, ground, case.scenario, low_pad, findings) if low_pad else None
                        if found:
                            low = found[0] * 1000
                            note = f"; low side {low_pad} is {fmt(low, 3)} mV from the shunt ground ('{found[1]}')"
                            prov = [ctx.prov(f"low side of {ref} measured from {low_pad}", how)]
                        else:
                            why = (f"no ground case through {ref} in this scenario" if low_pad else
                                   f"its reference is not known: set sense_ref in [parts.{ref}]")
                            note = f"; low side not verified ({why})"
                            unverified.add(pad["id"])
                    err = high - (low or 0)
                    frac = abs(err) / drop_mv
                    sev = "error" if frac > KELVIN_FAIL else "warning" if frac > KELVIN_WARN else "info"
                    rows.append({"shunt": ref, "pad": pad["id"], "case": case.name, "error_mv": err, "high_mv": high,
                                 "low_mv": low, "drop_mv": drop_mv})
                    findings.append(Finding(sev,
                        f"Shunt {ref} ({shunt.value}): sense pin {pad['id']} sees {fmt(err, 3)} mV of error "
                        f"({fmt(frac * 100, 3)} % of the {fmt(drop_mv, 4)} mV drop at {fmt(amps)} A) in '{case.name}'{note}",
                        {"x": round(pad["x"], 3), "y": round(pad["y"], 3), "layer": pad["layers"][0], "net": case.net,
                         "refs": [ref, pad["ref"]]},
                        ctx.case_prov(case) + [ctx.prov(f"value of {ref} {shunt.value}", "inferred")] + prov,
                        {"error_mv": err, "drop_mv": drop_mv, "fraction": frac}))
    if not shunts:
        return Result("info", "no shunts (resistors <= 0.1 ohm) in the schematic")
    if not rows:
        return Result("info", "no shunt has sense pads on the case nets", findings, [], {"rows": rows})
    worst = max(rows, key=lambda r: abs(r["error_mv"]) / r["drop_mv"])
    frac = abs(worst["error_mv"]) / worst["drop_mv"]
    status = "fail" if frac > KELVIN_FAIL else "warn" if frac > KELVIN_WARN else "info" if unverified else "pass"
    summary = f"{len(rows)} sense points; worst error {fmt(frac * 100, 3)} % of the shunt drop ({worst['shunt']})"
    if unverified:
        summary += f"; low side not verified for sense pins {', '.join(sorted(unverified))}"
    return Result(status, summary, findings, [], {"rows": rows, "unverified": sorted(unverified)})


def _case_nets(ctx):
    return [c.net for c in ctx.cases()]


def _analog_ground_pins(ctx):
    grounds = {c.net for c in ctx.cases() if ctx.kind(c.net) == "ground"}
    refs = _analog_refs(ctx)
    return [(p["ref"], p["net"], p["num"]) for p in ctx.facts["pads"] if p["ref"] in refs and p["net"] in grounds]


def _shunt_pins(ctx):
    nets = {c.net for c in ctx.cases() if ctx.kind(c.net) != "ground"}
    shunts = _shunts(ctx)
    return list(dict.fromkeys((p["ref"], p["net"]) for p in ctx.facts["pads"] if p["ref"] in shunts and p["net"] in nets))


CASES = ("board", "settings.stackup", "settings.currents", "settings.nets", "dc")
register(
    Check("voltage.drop", "Voltage", "DC drop", ["currents"], _drop, inputs=CASES, cost="slow", corners=True, scope=filters.nets(_case_nets)),
    Check("voltage.ground", "Voltage", "Ground offset", ["currents", "schematic"], _ground, inputs=(*CASES, "inferred"), corners=True,
          scope=filters.pins(_analog_ground_pins)),
    Check("voltage.kelvin", "Voltage", "Kelvin sense", ["currents", "schematic"], _kelvin, inputs=(*CASES, "inferred", "netlist", "settings.parts"), corners=True,
          scope=filters.pins(_shunt_pins)),
)

from . import budget, voltage_clear  # noqa: E402,F401  (register their checks after the others)
