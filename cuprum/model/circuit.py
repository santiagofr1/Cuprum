"""The power tree: sources, regulators, loads and series links, and the currents solved from the loads up to the source.

Pure functions, no I/O. An element touches nets through Terminals (the pads of one net). Currents are injections: positive
enters the net, negative leaves it, so every net of a solved case adds up to 0.

- Linear regulator: Iin = Iout + Iq.
- Switching and isolated: Iin = Vout Iout / (efficiency Vin); 0 without output current.
- Ground of a regulator: Iin - Iout; an isolated one has two grounds, +Iin on the input side and -Iout on the output side.
- Dissipation of a regulator: Vin Iin - Vout Iout.
- Links (shunts, fuses, ferrites, switches) join nets into a group, which has one supply. The current of each link comes from
  nodal analysis of the links alone (the resistance of the copper is neglected, and so is the voltage across a link):
  a link on no loop carries what its far side takes, whatever its resistance; parallel paths share by resistance, and 0 ohm
  ones in parallel equally. Dissipation of a link: I^2 R.

What cannot be worked out is left out and named in `problems`; nothing is assumed in its place. `errors` are mistakes in the
tree itself (a loop, two supplies on one net)."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Union

import numpy as np

from ..values import fmt

MAIN = "main"
TOLERANCE_A = 1e-9


@dataclass(frozen=True)
class Terminal:
    net: str
    pads: Tuple[str, ...]


@dataclass
class Source:
    name: str
    supply: Terminal
    ground: Terminal
    volts: float
    proposed: bool = False


@dataclass
class Load:
    name: str
    supply: Terminal
    ground: Terminal
    amps: Union[float, Dict[str, float]]
    proposed: bool = False

    def current(self, scenario) -> float:
        return float(self.amps.get(scenario, 0.0) if isinstance(self.amps, dict) else self.amps)


@dataclass
class Regulator:
    """A None terminal or value is unknown."""
    ref: str
    type: Optional[str]                  # linear | switching | isolated
    input: Optional[Terminal] = None
    output: Optional[Terminal] = None
    ground: Optional[Terminal] = None
    output_ground: Optional[Terminal] = None     # isolated: the ground of the output side
    volts: Optional[float] = None        # of the output
    efficiency: Optional[float] = None
    quiescent_a: float = 0.0
    switch: Optional[Tuple[Terminal, Terminal]] = None      # (SW pins, inductor pads) of the switch node
    notes: Dict[str, str] = field(default_factory=dict)     # where a value comes from, for the explanations
    proposed: bool = False


@dataclass
class Link:
    """A part that passes current from the net of `a` to the net of `b`; `ohms` None is unknown."""
    ref: str
    a: Terminal
    b: Terminal
    ohms: Optional[float] = None
    proposed: bool = False
    note: str = ""                       # where the resistance comes from
    declared: bool = False


@dataclass
class NetCase:
    """The DC currents of one net in one scenario."""
    net: str
    scenario: str
    pads: Dict[str, float]               # pad -> A
    why: str
    proposed: bool = False


@dataclass
class Flow:
    """What goes through one element in one scenario; None is unknown."""
    amps_in: Optional[float] = None
    amps_out: Optional[float] = None
    watts: Optional[float] = None        # source: given; load: taken; regulator: dissipated
    why: str = ""                        # how amps_in (or watts) was worked out
    proposed: bool = False


@dataclass
class Solution:
    scenarios: List[str] = field(default_factory=list)
    cases: List[NetCase] = field(default_factory=list)
    flows: Dict[Tuple[str, str, str], Flow] = field(default_factory=dict)      # (scenario, kind, name) -> Flow
    problems: List[str] = field(default_factory=list)       # what was not computed and why
    errors: List[str] = field(default_factory=list)
    link_amps: Dict[Tuple[str, str], float] = field(default_factory=dict)      # (scenario, ref) -> A from its `a` to its `b`
    known: Dict[str, set] = field(default_factory=dict)     # scenario -> the nets whose currents are all known


def scenarios_of(loads) -> List[str]:
    """The scenarios the loads name, in order; one 'main' when none does."""
    return list(dict.fromkeys(s for l in loads if isinstance(l.amps, dict) for s in l.amps)) or [MAIN]


def _unique(items):
    return list(dict.fromkeys(items))


def _components(nodes, edges):
    """{node: the tuple of the nodes joined with it by the edges [(a, b)]}, sorted."""
    near = {n: [] for n in nodes}
    for a, b in edges:
        near.setdefault(a, []).append(b)
        near.setdefault(b, []).append(a)
    out = {}
    for start in near:
        if start in out:
            continue
        found, todo = {start}, [start]
        while todo:
            for n in near[todo.pop()]:
                if n not in found:
                    found.add(n)
                    todo.append(n)
        group = tuple(sorted(found))
        out.update({n: group for n in group})
    return out


def _potentials(nodes, edges, inject):
    """Potential of each node of a resistor network: edges [(a, b, conductance)], {node: A fed in}; each part adds up to 0."""
    at = {n: i for i, n in enumerate(nodes)}
    g = np.zeros((len(nodes), len(nodes)))
    for a, b, c in edges:
        i, j = at[a], at[b]
        g[i, i] += c
        g[j, j] += c
        g[i, j] -= c
        g[j, i] -= c
    v = np.linalg.lstsq(g, np.array([inject.get(n, 0.0) for n in nodes]), rcond=None)[0]
    return {n: float(v[i]) for n, i in at.items()}


def split(links, leaving):
    """(currents from a to b of each link, the links whose resistance is missing). `leaving` is {net: A that goes out of the
    net through its links}; it adds up to 0 over the group. Currents are None when a resistance is missing."""
    nets = _unique([n for l in links for n in (l.a.net, l.b.net)])
    missing = []
    for i, l in enumerate(links):
        if l.ohms is None:
            others = _components(nets, [(x.a.net, x.b.net) for j, x in enumerate(links) if j != i])
            if others[l.a.net] == others[l.b.net]:      # on a loop: how the current splits depends on it
                missing.append(l)
    if missing:
        return None, missing
    ohms = [1.0 if l.ohms is None else l.ohms for l in links]      # a link on no loop carries the same whatever it is
    joined = _components(nets, [(l.a.net, l.b.net) for l, r in zip(links, ohms) if not r])      # 0 ohm: one node
    nodes = _unique([joined[n] for n in nets])
    at_node = {}
    for n in nets:
        at_node[joined[n]] = at_node.get(joined[n], 0.0) + leaving.get(n, 0.0)
    resistive = [(joined[l.a.net], joined[l.b.net], 1.0 / r) for l, r in zip(links, ohms) if r and joined[l.a.net] != joined[l.b.net]]
    v = _potentials(nodes, resistive, at_node)
    amps = [(v[joined[l.a.net]] - v[joined[l.b.net]]) / r if r else None for l, r in zip(links, ohms)]
    rest = {n: leaving.get(n, 0.0) for n in nets}                  # what the 0 ohm links have to carry
    for l, i in zip(links, amps):
        if i is not None:
            rest[l.a.net] -= i
            rest[l.b.net] += i
    v = _potentials(nets, [(l.a.net, l.b.net, 1.0) for l, r in zip(links, ohms) if not r], rest)
    return [v[l.a.net] - v[l.b.net] if i is None else i for l, i in zip(links, amps)], []


def _named(group, kind="Net"):
    return f"{kind} {group[0]}" if len(group) == 1 else f"{kind}s {', '.join(group)}"


class _Scenario:
    def __init__(self, name, sources, regulators, loads, links, ground_names, out: Solution):
        self.name, self.sources, self.regulators, self.loads, self.out = name, sources, regulators, loads, out
        self.links = links
        self.groups = _components([], [(l.a.net, l.b.net) for l in links])       # net -> the nets its links join
        self.grounded = {t.net for t in [*(s.ground for s in sources), *(l.ground for l in loads),
                                         *(t for r in regulators for t in (r.ground, r.output_ground) if t)]}
        self.ground_names = set(ground_names)
        self.feeders = {}                # group of supply nets -> [Source | Regulator]
        for s in sources:
            self.feeders.setdefault(self.group(s.supply.net), []).append(s)
        for r in regulators:
            if r.output:
                self.feeders.setdefault(self.group(r.output.net), []).append(r)
        self._demand, self._iin, self._stack = {}, {}, []
        self.computed = set()            # supply nets whose current is known
        self.amps = {}                   # link ref -> |A|

    def group(self, net):
        return self.groups.get(net, (net,))

    def links_of(self, group):
        return [l for l in self.links if l.a.net in group]

    # ---- what a group of nets takes ----
    def volts(self, net):
        found = self.feeders.get(self.group(net), [])
        return found[0].volts if len(found) == 1 else None

    def demand(self, net):
        """(A drawn from the group of a net, or None when unknown; does a proposed value take part)."""
        group = self.group(net)
        if group in self._demand:
            return self._demand[group]
        if group in self._stack:
            path = ["+".join(g) for g in self._stack[self._stack.index(group):]]
            path.append(path[0])
            start = min(range(len(path) - 1), key=lambda i: path[i])      # the same text wherever the walk began
            ring = path[start:-1] + path[:start]
            self.out.errors.append("Loop in the power tree: " + " -> ".join(ring + ring[:1]))
            return None, False
        self._stack.append(group)
        total, proposed, known = 0.0, any(l.proposed for l in self.links_of(group)), True
        for l in self.loads:
            if l.supply.net in group:
                total += l.current(self.name)
                proposed |= l.proposed
        for r in self.regulators:
            if r.input and r.input.net in group:
                flow = self.flow(r)
                proposed |= flow.proposed
                if flow.amps_in is None:
                    known = False
                else:
                    total += flow.amps_in
        self._stack.pop()
        self._demand[group] = (total if known else None, proposed)
        return self._demand[group]

    def flow(self, r: Regulator) -> Flow:
        if r.ref in self._iin:
            return self._iin[r.ref]
        flow = Flow(proposed=r.proposed)
        if r.output is None:
            flow.why = "its output is unknown"
        else:
            flow.amps_out, proposed = self.demand(r.output.net)
            flow.proposed |= proposed
            vin = self.volts(r.input.net) if r.input else None
            self._input_current(r, flow, vin)
            if flow.amps_in is not None and flow.amps_out is not None and vin is not None and r.volts is not None:
                if r.type == "linear" and vin < r.volts:
                    self.out.problems.append(f"{r.ref}: its input ({fmt(vin, 4)} V) is below its output ({fmt(r.volts, 4)} V): "
                                             "dissipation not computed")
                else:
                    flow.watts = max(vin * flow.amps_in - r.volts * flow.amps_out, 0.0)
        if r.ref in self._iin:                  # a loop came back here meanwhile
            return self._iin[r.ref]
        self._iin[r.ref] = flow
        return flow

    def _input_current(self, r, flow, vin):
        iout = flow.amps_out
        if r.type not in ("linear", "switching", "isolated"):
            flow.why = "its type is unknown"
        elif iout is None:
            flow.why = "what its output draws is unknown"
        elif r.type == "linear":
            flow.amps_in = iout + r.quiescent_a
            flow.why = (f"{r.ref} input = {fmt(iout, 4)} A output + {fmt(r.quiescent_a, 4)} A quiescent"
                        f"{_note(r, 'quiescent_a')}")
        elif iout == 0:
            flow.amps_in, flow.why = 0.0, f"{r.ref} has no output current"
        else:
            missing = [what for what, v in (("the input voltage", vin), ("the output voltage", r.volts),
                                            ("the efficiency", r.efficiency)) if v is None or v <= 0]
            if missing:
                flow.why = "missing " + " and ".join(missing)
            else:
                flow.amps_in = r.volts * iout / (r.efficiency * vin)
                flow.why = (f"{r.ref} input = {fmt(r.volts, 4)} V{_note(r, 'volts')} x {fmt(iout, 4)} A / "
                            f"({fmt(r.efficiency, 4)}{_note(r, 'efficiency')} x {fmt(vin, 4)} V)")

    # ---- supply nets ----
    def supplies(self):
        nets = _unique([s.supply.net for s in self.sources] + [l.supply.net for l in self.loads]
                       + [t.net for r in self.regulators for t in (r.input, r.output) if t])
        for group in _unique([self.group(n) for n in nets]):
            total, proposed = self.demand(group[0])
            feeders = self.feeders.get(group, [])
            ground = [n for n in group if n in self.grounded or len(group) > 1 and n in self.ground_names]
            if ground and len(group) == 1:
                self.out.errors.append(f"Net {group[0]} is both a supply and a ground of the power tree")
            elif ground:
                who = ", ".join(l.ref for l in self.links_of(group))
                supply = ", ".join(n for n in group if n in nets and n not in ground)
                self.out.errors.append(f"Links ({who}) join a supply net ({supply or 'none'}) with a ground net "
                                       f"({', '.join(ground)}): remove the wrong one with enabled = false in [links]")
            elif len(feeders) > 1:
                who = ", ".join(f.ref if isinstance(f, Regulator) else f.name for f in feeders)
                self.out.errors.append(f"Two supplies on {_named(group, "net")} ({who}): how they share is not known")
            elif not feeders:
                if total is None or total > 0:
                    drawn = "current is" if total is None else f"{fmt(total, 4)} A are"
                    self.out.problems.append(f"{_named(group)} not computed: {drawn} drawn and nothing feeds it "
                                             "(a shunt, fuse, ferrite or switch in between is declared in [links])")
            elif total is None:
                unknown = [f"{r.ref} ({self.flow(r).why})" for r in self.regulators
                           if r.input and r.input.net in group and self.flow(r).amps_in is None]
                self.out.problems.append(f"{_named(group)} not computed: the current into {', '.join(unknown)} is unknown")
            else:
                self.computed.update(group)
                self._supply_group(group, feeders[0], total, proposed)

    def _supply_group(self, group, feeder, total, proposed):
        pads, why = {n: {} for n in group}, {n: [] for n in group}

        def put(terminal, amps, text):
            _spread(pads[terminal.net], terminal, amps)
            why[terminal.net].append(text)

        if total > 0:
            if isinstance(feeder, Source):
                out, name = feeder.supply, f"source {feeder.name}"
            else:
                out, name = feeder.output, f"{feeder.ref} output"
            put(out, total, f"{name} gives {fmt(total, 4)} A")
            for l in self.loads:
                if l.supply.net in group and l.current(self.name):
                    put(l.supply, -l.current(self.name), f"load {l.name} draws {fmt(l.current(self.name), 4)} A")
            for r in self.regulators:
                if r.input and r.input.net in group and self.flow(r).amps_in:
                    put(r.input, -self.flow(r).amps_in, self.flow(r).why)
        self._through(group, pads, why, proposed or feeder.proposed)

    def _through(self, group, pads, why, proposed, kind="Net"):
        """The currents of the links of a group, and the case of each of its nets."""
        links = self.links_of(group)
        if links:
            leaving = {n: sum(pads[n].values()) for n in group}
            if all(abs(a) <= TOLERANCE_A for a in leaving.values()):
                amps = [0.0] * len(links)
            else:
                amps, missing = split(links, leaving)
                if missing:
                    who = ", ".join(l.ref for l in missing)
                    self.out.problems.append(f"{_named(group, kind)} not computed: the current splits between parallel links and "
                                             f"the resistance of {who} is unknown (give `ohms` in [links] or a Cuprum_R field)")
                    return
            for link, i in zip(links, amps):
                _spread(pads[link.a.net], link.a, -i)
                _spread(pads[link.b.net], link.b, i)
                self.amps[link.ref] = 0.0 if abs(i) <= TOLERANCE_A else abs(i)
                self.out.link_amps[self.name, link.ref] = 0.0 if abs(i) <= TOLERANCE_A else float(i)
                if abs(i) > TOLERANCE_A:
                    start, end = (link.a, link.b) if i > 0 else (link.b, link.a)
                    text = f"link {link.ref} carries {fmt(abs(i), 4)} A from {start.net} to {end.net}"
                    why[start.net].append(text)
                    why[end.net].append(text)
        for net in group:
            self._case(net, pads[net], why[net], proposed)
        self.out.known.setdefault(self.name, set()).update(group)

    def switch_nodes(self):
        for r in self.regulators:
            if not r.switch:
                continue
            iout = self.flow(r).amps_out
            if iout:
                pads = {}
                _spread(pads, r.switch[0], iout)
                _spread(pads, r.switch[1], -iout)
                self._case(r.switch[0].net, pads, [f"{r.ref} switch node carries its output current, {fmt(iout, 4)} A (DC average)"],
                           self.flow(r).proposed)

    # ---- ground nets ----
    def grounds(self):
        inject, why, proposed, open_ = {}, {}, {}, {}
        everywhere = []                  # reasons that leave every ground unknown

        def add(terminal, amps, text, is_proposed):
            _spread(inject.setdefault(terminal.net, {}), terminal, amps)
            if amps:
                why.setdefault(terminal.net, []).append(text)
                proposed[terminal.net] = proposed.get(terminal.net, False) or is_proposed

        def leave_open(terminal, reason):
            if terminal is None:
                everywhere.append(reason)
            else:
                inject.setdefault(terminal.net, {})
                open_.setdefault(terminal.net, []).append(reason)

        for s in self.sources:
            total, prop = self.demand(s.supply.net)
            if s.supply.net not in self.computed or total is None:
                leave_open(s.ground, f"the current of source {s.name} is unknown")
            else:
                add(s.ground, -total, f"{fmt(total, 4)} A back to source {s.name}", prop or s.proposed)
        for l in self.loads:
            amps = l.current(self.name)
            if not amps:
                continue
            if l.supply.net not in self.computed:
                leave_open(l.ground, f"the supply of load {l.name} is not computed")
            else:
                add(l.ground, amps, f"{fmt(amps, 4)} A from load {l.name}", l.proposed)
        for r in self.regulators:
            self._regulator_ground(r, add, leave_open)
        for group in _unique([self.group(n) for n in inject]):
            pads = {n: inject.get(n, {}) for n in group}
            if any(self.feeders.get(group, ())):
                continue                 # joined with a supply: already an error
            reasons = _unique([x for n in group for x in open_.get(n, [])] + everywhere)
            total = sum(sum(p.values()) for p in pads.values())
            if reasons:
                if any(abs(a) > TOLERANCE_A for p in pads.values() for a in p.values()) or any(n in open_ for n in group):
                    self.out.problems.append(f"{_named(group, 'Ground net')} not computed: {'; '.join(reasons)}")
            elif abs(total) > TOLERANCE_A:
                self.out.problems.append(f"{_named(group, 'Ground net')} not computed: the currents add up to {fmt(total, 4)} A, "
                                         "not 0 (a part that joins it to another ground is declared in [links])")
            else:
                self._through(group, pads, {n: why.get(n, []) for n in group},
                              any(proposed.get(n, False) for n in group) or any(l.proposed for l in self.links_of(group)), "Ground net")

    def _regulator_ground(self, r, add, leave_open):
        flow = self.flow(r)
        iin, iout = flow.amps_in, flow.amps_out
        fed = lambda amps, terminal: amps is not None and (not amps or terminal is not None and terminal.net in self.computed)
        in_ok, out_ok = fed(iin, r.input), fed(iout, r.output)
        if r.type == "isolated":
            if not in_ok:
                leave_open(r.ground, f"the input current of {r.ref} is not computed")
            elif iin:
                if r.ground is None:
                    leave_open(None, f"the input ground of {r.ref} is unknown")
                else:
                    add(r.ground, iin, f"{fmt(iin, 4)} A from the input of {r.ref}", flow.proposed)
            if not out_ok:
                leave_open(r.output_ground, f"the output current of {r.ref} is not computed")
            elif iout:
                if r.output_ground is None:
                    leave_open(None, f"the output ground of {r.ref} is unknown")
                else:
                    add(r.output_ground, -iout, f"{fmt(iout, 4)} A back to the output of {r.ref}", flow.proposed)
        elif not (in_ok and out_ok):
            leave_open(r.ground, f"the current of {r.ref} is not computed")
        elif abs(iin - iout) > TOLERANCE_A:
            if r.ground is None:
                leave_open(None, f"the ground of {r.ref} is unknown")
            else:
                add(r.ground, iin - iout, f"{fmt(iin - iout, 4)} A of {r.ref} (input - output)", flow.proposed)

    def _case(self, net, pads, why, proposed):
        pads = {p: a for p, a in pads.items() if abs(a) > TOLERANCE_A}
        if len(pads) > 1:
            self.out.cases.append(NetCase(net, self.name, pads, "; ".join(why), proposed))

    # ---- what each element carries ----
    def flows(self):
        for s in self.sources:
            total, prop = self.demand(s.supply.net)
            if s.supply.net not in self.computed:
                total = None
            self.out.flows[self.name, "source", s.name] = Flow(
                None, total, None if total is None else s.volts * total, "", prop or s.proposed)
        for l in self.loads:
            amps = l.current(self.name)
            volts = self.volts(l.supply.net)
            self.out.flows[self.name, "load", l.name] = Flow(amps, None, None if volts is None else volts * amps, "", l.proposed)
        for r in self.regulators:
            self.out.flows[self.name, "regulator", r.ref] = self.flow(r)
        for l in self.links:
            amps = self.amps.get(l.ref)
            flow = Flow(amps, amps, proposed=l.proposed)
            if l.ohms is None:
                flow.why = f"{l.ref}: its resistance is unknown, so its loss is too"
            else:
                flow.why = f"{l.ref}: {fmt(l.ohms, 4)} ohm{f' ({l.note})' if l.note else ''}"
                flow.watts = None if amps is None else amps ** 2 * l.ohms
            self.out.flows[self.name, "link", l.ref] = flow


def _note(r, key):
    return f" ({r.notes[key]})" if r.notes.get(key) else ""


def _spread(pads, terminal, amps):
    """Add `amps` to the pads of a terminal, in equal parts."""
    for p in terminal.pads:
        pads[p] = pads.get(p, 0.0) + amps / len(terminal.pads)


def solve(sources, regulators, loads, links=(), ground_names=()) -> Solution:
    """`ground_names`: nets known to be grounds though nothing of the tree returns through them."""
    out = Solution(scenarios_of(loads))
    for name in out.scenarios:
        one = _Scenario(name, sources, regulators, loads, list(links), ground_names, out)
        one.supplies()
        one.switch_nodes()
        one.grounds()
        one.flows()
        for l in loads:
            if isinstance(l.amps, dict) and name not in l.amps:
                out.problems.append(f"Load {l.name} gives no current for scenario '{name}': 0 A there")
        for s in sources:
            if s.supply.net in one.computed and one.demand(s.supply.net)[0] == 0:
                out.problems.append(f"Source {s.name}: nothing declared draws from net {s.supply.net}"
                                    + (f" in scenario '{name}'" if len(out.scenarios) > 1 else ""))
    out.errors, out.problems = _unique(out.errors), _unique(out.problems)
    return out
