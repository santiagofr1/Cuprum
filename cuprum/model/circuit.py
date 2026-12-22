"""The power tree: sources, regulators and loads, and the currents solved from the loads up to the source.

Pure functions, no I/O. An element touches nets through Terminals (the pads of one net). Currents are injections: positive
enters the net, negative leaves it, so every net of a solved case adds up to 0.

- Linear regulator: Iin = Iout + Iq.
- Switching and isolated: Iin = Vout Iout / (efficiency Vin); 0 without output current.
- Ground of a regulator: Iin - Iout; an isolated one has two grounds, +Iin on the input side and -Iout on the output side.
- Dissipation of a regulator: Vin Iin - Vout Iout.

What cannot be worked out is left out and named in `problems`; nothing is assumed in its place. `errors` are mistakes in the
tree itself (a loop, two supplies on one net)."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Union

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


def scenarios_of(loads) -> List[str]:
    """The scenarios the loads name, in order; one 'main' when none does."""
    return list(dict.fromkeys(s for l in loads if isinstance(l.amps, dict) for s in l.amps)) or [MAIN]


def _unique(items):
    return list(dict.fromkeys(items))


class _Scenario:
    def __init__(self, name, sources, regulators, loads, out: Solution):
        self.name, self.sources, self.regulators, self.loads, self.out = name, sources, regulators, loads, out
        self.feeders = {}                # supply net -> [Source | Regulator]
        for s in sources:
            self.feeders.setdefault(s.supply.net, []).append(s)
        for r in regulators:
            if r.output:
                self.feeders.setdefault(r.output.net, []).append(r)
        self._demand, self._iin, self._stack = {}, {}, []
        self.computed = set()            # supply nets with a case

    # ---- what a net takes ----
    def volts(self, net):
        found = self.feeders.get(net, [])
        return found[0].volts if len(found) == 1 else None

    def demand(self, net):
        """(A drawn from a net, or None when unknown; does a proposed value take part)."""
        if net in self._demand:
            return self._demand[net]
        if net in self._stack:
            path = self._stack[self._stack.index(net):] + [net]
            start = min(range(len(path) - 1), key=lambda i: path[i])      # the same text wherever the walk began
            ring = path[start:-1] + path[:start]
            self.out.errors.append("Loop in the power tree: " + " -> ".join(ring + ring[:1]))
            return None, False
        self._stack.append(net)
        total, proposed, known = 0.0, False, True
        for l in self.loads:
            if l.supply.net == net:
                total += l.current(self.name)
                proposed |= l.proposed
        for r in self.regulators:
            if r.input and r.input.net == net:
                flow = self.flow(r)
                proposed |= flow.proposed
                if flow.amps_in is None:
                    known = False
                else:
                    total += flow.amps_in
        self._stack.pop()
        self._demand[net] = (total if known else None, proposed)
        return self._demand[net]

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
        grounds = {t.net for t in [*(s.ground for s in self.sources), *(l.ground for l in self.loads),
                                   *(t for r in self.regulators for t in (r.ground, r.output_ground) if t)]}
        for net in nets:
            total, proposed = self.demand(net)
            feeders = self.feeders.get(net, [])
            if net in grounds:
                self.out.errors.append(f"Net {net} is both a supply and a ground of the power tree")
            elif len(feeders) > 1:
                who = ", ".join(f.ref if isinstance(f, Regulator) else f.name for f in feeders)
                self.out.errors.append(f"Two supplies on net {net} ({who}): how they share is not known")
            elif not feeders:
                if total is None or total > 0:
                    drawn = "current is" if total is None else f"{fmt(total, 4)} A are"
                    self.out.problems.append(f"Net {net} not computed: {drawn} drawn from it and nothing feeds it "
                                             "(a shunt, fuse, ferrite or switch in between is not followed yet)")
            elif total is None:
                unknown = [f"{r.ref} ({self.flow(r).why})" for r in self.regulators
                           if r.input and r.input.net == net and self.flow(r).amps_in is None]
                self.out.problems.append(f"Net {net} not computed: the current into {', '.join(unknown)} is unknown")
            else:
                self.computed.add(net)
                if total > 0:
                    self._supply_case(net, feeders[0], total, proposed)

    def _supply_case(self, net, feeder, total, proposed):
        pads, why = {}, []
        if isinstance(feeder, Source):
            out, name = feeder.supply, f"source {feeder.name}"
        else:
            out, name = feeder.output, f"{feeder.ref} output"
        _spread(pads, out, total)
        why.append(f"{name} gives {fmt(total, 4)} A")
        for l in self.loads:
            if l.supply.net == net and l.current(self.name):
                _spread(pads, l.supply, -l.current(self.name))
                why.append(f"load {l.name} draws {fmt(l.current(self.name), 4)} A")
        for r in self.regulators:
            if r.input and r.input.net == net and self.flow(r).amps_in:
                _spread(pads, r.input, -self.flow(r).amps_in)
                why.append(self.flow(r).why)
        self._case(net, pads, why, proposed or feeder.proposed)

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
        for net, pads in inject.items():
            reasons = _unique(open_.get(net, []) + everywhere)
            total = sum(pads.values())
            if reasons:
                if any(abs(a) > TOLERANCE_A for a in pads.values()) or net in open_:
                    self.out.problems.append(f"Ground net {net} not computed: {'; '.join(reasons)}")
            elif abs(total) > TOLERANCE_A:
                self.out.problems.append(f"Ground net {net} not computed: its currents add up to {fmt(total, 4)} A, not 0 "
                                         "(ground nets joined by a part are not followed yet)")
            else:
                self._case(net, pads, why.get(net, []), proposed.get(net, False))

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


def _note(r, key):
    return f" ({r.notes[key]})" if r.notes.get(key) else ""


def _spread(pads, terminal, amps):
    """Add `amps` to the pads of a terminal, in equal parts."""
    for p in terminal.pads:
        pads[p] = pads.get(p, 0.0) + amps / len(terminal.pads)


def solve(sources, regulators, loads) -> Solution:
    out = Solution(scenarios_of(loads))
    for name in out.scenarios:
        one = _Scenario(name, sources, regulators, loads, out)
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
