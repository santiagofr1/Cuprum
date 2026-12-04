"""Proposed injection points of a current case: which pads of a net are likely to take current in or out.

Candidates are connectors, regulator pins, fuses, ferrites, inductors, MOSFETs, diodes and shunts. Signal resistors,
capacitors, other ICs, gates, LEDs, zeners and diodes to ground (clamps: no DC through them) are left out.
"""
import re

from .infer import HEADER_FP, is_ground_name
from .schematic import parse_value

CONNECTOR = re.compile(r"^(J|P|X|CN)\d")
SHUNT_OHMS = 0.1
# where there is no connector or regulator output, the first of these on the net is taken as the entry
SOURCE_ORDER = ["fuse", "ferrite", "inductor", "MOSFET", "diode", "shunt", "connector", "regulator input"]


def _kind(ref, pad, board, netlist, pins, is_ground):
    """What pad of `ref` is as an end of a current path, or None."""
    comp = netlist.components.get(ref)
    text = " ".join((comp.value, comp.part, comp.footprint) if comp else
                    (board["footprints"].get(ref, {}).get("fpid", ""),))
    if CONNECTOR.match(ref):
        return "connector"
    if re.match(r"^FB\d", ref):
        return "ferrite"
    if re.match(r"^F\d", ref):
        return "fuse"
    if re.match(r"^L\d", ref):
        return "inductor"
    if re.match(r"^Q\d", ref):
        return None if pins.get(pad["num"], ("", "", ""))[1].upper() in ("G", "B") else "MOSFET"
    if re.match(r"^D\d", ref):
        clamp = any(is_ground(net) for net, _f, _t in pins.values())
        return None if clamp or re.search(r"LED|zener|TVS", text, re.I) else "diode"
    if re.match(r"^R\d", ref) and comp:
        ohms = parse_value(comp.value)
        return "shunt" if ohms is not None and 0 < ohms <= SHUNT_OHMS else None
    return None


def _power_sized(board, pad):
    fpid = board["footprints"].get(pad["ref"], {}).get("fpid", "")
    return not HEADER_FP.search(fpid) and (pad["drill"] > 1.0 or pad["size"] >= 2.0)


def _of_net(net, pads, board, netlist, inf, pins, ground):
    """[{pad, dir, why}] of one net; dir is +1 where current enters it, -1 where it leaves."""
    found, feeders = {}, set()
    for pad in pads:
        ref, pid = pad["ref"], pad["id"]
        reg = inf.regulators.get(ref)
        if reg:
            if net in (reg.vout_net, reg.sw_net) and pins[ref].get(pad["num"], ("", "", ""))[1].upper() != "FB":
                found[pid] = (ref, "regulator output", pad)
                feeders.add(ref)
            elif net == reg.vin_net:
                found[pid] = (ref, "regulator input", pad)
            continue
        kind = _kind(ref, pad, board, netlist, pins[ref], is_ground_name)
        if kind:
            found[pid] = (ref, kind, pad)
            if kind == "inductor" and any(net == r.vout_net and r.sw_net in {v[0] for v in pins[ref].values()}
                                          for r in inf.regulators.values() if r.sw_net):
                feeders.add(ref)
    # headers carry signals: they count only where the net has no connector made for current
    strong = {r for r, k, p in found.values() if k == "connector" and _power_sized(board, p)}
    if strong:
        found = {pid: v for pid, v in found.items() if v[1] != "connector" or v[0] in strong}
    if not found:
        return []
    connectors = {r for r, k, _p in found.values() if k == "connector"}
    refs = {r: k for r, k, _p in found.values()}
    first = min(refs, key=lambda r: (SOURCE_ORDER.index(refs[r]) if refs[r] in SOURCE_ORDER else 0, r))
    if ground:  # the return leaves through the connectors and comes in from everything else
        ends = connectors or {first}
        enters = set(refs) - ends
    elif feeders:
        enters = feeders
    elif connectors and connectors != set(refs):
        enters = connectors
    else:
        enters = {min(connectors)} if connectors else {first}
    return [{"pad": pid, "dir": 1 if ref in enters else -1, "why": f"{kind} {ref}: proposed from the schematic"}
            for pid, (ref, kind, _p) in sorted(found.items(), key=lambda x: (x[1][0] not in enters, x[0]))]


def propose_pads(board, netlist, inf, kinds):
    """{net: [{pad, dir, why}]} for every net with candidates. kinds: {net: kind} as shown in the Nets tab."""
    by_net, pins = {}, {}
    for pad in board["pads"]:
        nets = by_net.setdefault(pad["net"], {})
        old = nets.get(pad["id"])
        if not old or (pad["drill"], pad["size"]) > (old["drill"], old["size"]):  # pads sharing a number are one
            nets[pad["id"]] = pad
    for net, nodes in netlist.nets.items():
        for n in nodes:
            pins.setdefault(n.ref, {})[n.pin] = (net, n.pinfunction, n.pintype)
    for pad in board["pads"]:
        pins.setdefault(pad["ref"], {})
    out = {}
    for net, pads in by_net.items():
        if not net or net.startswith("unconnected-"):
            continue
        found = _of_net(net, list(pads.values()), board, netlist, inf, pins,
                        kinds.get(net) == "ground" or is_ground_name(net))
        if found:
            out[net] = found
    return out
