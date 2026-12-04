"""Maximum voltages that reach a net through the circuit: op-amp outputs up to their supply, and resistor networks
(series resistors and dividers) solved from the nets whose voltage is known.

Both are worst cases. A resistor network is left alone when something else may set one of its nets (a diode, an
inductor, a fuse, a transistor source, an output pin): there the resistors alone do not say.
"""
import re

import numpy as np

from .schematic import parse_value
from .values import fmt

NEAR = 0.95  # a divider that keeps this much of the highest source counts as the source (resistor tolerance, leaks)
SHUNT_REF = re.compile(r"^(TL|TLV|AZ)43[012]|^LM(385|4040|4041)", re.I)      # clamps its net like a zener
DRIVING = {"output", "bidirectional", "tri_state", "power_out", "open_emitter", "unspecified"}


def opamp_outputs(nl, names, known, is_analog_part):
    """{net: (volts, why)} of the outputs of analog parts: they can reach the part's supply."""
    out = {}
    for ref, comp in nl.components.items():
        if not (is_analog_part(comp.value) or is_analog_part(comp.part)):
            continue
        pins = nl.pins_of(ref)
        supplies = [(known[net], net) for net, _f, t in pins.values() if t == "power_in" and known.get(net, 0) > 0]
        if not supplies:
            continue
        v, rail = max(supplies)
        for net, _f, t in pins.values():
            if t == "output" and net in names and v > out.get(net, (0,))[0]:
                out[net] = (v, f"output of {ref} ({comp.value}): up to its supply {rail} ({fmt(v)} V)")
    return out


def _driven(nl, net):
    for n in nl.nets.get(net, []):
        comp = nl.components.get(n.ref)
        if re.match(r"^(D|L|F|FB|T)\d", n.ref) or n.pintype in DRIVING or comp and SHUNT_REF.match(comp.value):
            return True
        if re.match(r"^Q\d", n.ref) and (n.pinfunction or "").upper() not in ("G", "B", "D", "C"):
            return True
    return False


def _resistors(nl):
    for ref, comp in nl.components.items():
        if not re.match(r"^R\d", ref):
            continue
        nets = sorted({v[0] for v in nl.pins_of(ref).values()})
        ohms = parse_value(comp.value)
        if len(nets) == 2 and ohms is not None:
            yield ref, nets[0], nets[1], max(ohms, 1e-3)


def resistive(nl, names, known):
    """{net: (volts, why)} of the nets not in `known` ({net: volts}, ground as 0) that only resistors feed."""
    free = {n for n in names if n not in known and not n.startswith("unconnected-")}
    links = {}
    for ref, a, b, ohms in _resistors(nl):
        links.setdefault(a, []).append((b, ref, ohms))
        links.setdefault(b, []).append((a, ref, ohms))
    out, seen = {}, set()
    for start in sorted(free & links.keys()):
        if start in seen:
            continue
        group, todo = [], [start]
        seen.add(start)
        while todo:
            net = todo.pop()
            group.append(net)
            for other, _ref, _o in links[net]:
                if other in free and other not in seen:
                    seen.add(other)
                    todo.append(other)
        feeds = {(o, ref) for net in group for o, ref, _ohms in links[net] if o in known}
        if not any(known[o] > 0 for o, _ in feeds) or any(_driven(nl, n) for n in group):
            continue
        index = {n: i for i, n in enumerate(sorted(group))}
        a, rhs = np.zeros((len(group), len(group))), np.zeros(len(group))
        for net, i in index.items():
            for other, _ref, ohms in links[net]:
                if other in index:
                    a[i, i] += 1 / ohms
                    a[i, index[other]] -= 1 / ohms
                elif other in known:
                    a[i, i] += 1 / ohms
                    rhs[i] += known[other] / ohms
        top, source = max((known[o], o) for o, _ in feeds)
        refs = ", ".join(sorted({ref for _o, ref in feeds}))
        for net, v in zip(sorted(group), np.linalg.solve(a, rhs)):
            v = top if v >= NEAR * top else round(float(v), 2)
            out[net] = (v, f"through resistors ({refs}) from {source} ({fmt(top)} V)")
    return out
