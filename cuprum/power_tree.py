"""The power tree of a project: the declared tables completed with what the schematic says, solved (model/circuit.py).

`build` returns plain values (it goes into the merged configuration, the web and the report):
  cases    DC current cases for the solvers, one per net and scenario
  power    {scenario: {ref: {value, source, why}}} dissipation of the regulators
  nodes    the blocks of the tree: source -> regulators -> loads
  problems, errors, scenarios
"""
from .infer import is_ground_name, name_voltage
from .model import circuit
from .model.settings import TREE_TABLES, names, problem
from .values import Value, fmt

DEFAULT_EFFICIENCY = 0.85
IN_PINS, OUT_PINS, SW_PINS = {"VIN", "IN", "VI"}, {"VO", "VOUT", "OUT"}, {"SW", "LX", "PH"}
GROUND_PINS = {"GND", "PGND", "AGND", "EP", "PAD"}
REQUIRED = {"sources": ("supply", "ground", "volts"), "loads": ("supply", "ground", "amps"), "regulators": ()}


def empty():
    return {"cases": [], "power": {}, "nodes": [], "problems": [], "errors": [], "scenarios": []}


def declared_tree(declared) -> bool:
    return bool(declared.sources or declared.loads or declared.regulators)


class _Board:
    def __init__(self, facts, netlist, inf):
        self.pad_net = {p["id"]: p["net"] for p in facts["pads"]}
        self.netlist, self.inf = netlist, inf
        self.pins = {}                      # ref -> [(pad id, net, pin function)]
        for net, nodes in netlist.nets.items():
            for n in nodes:
                pad = f"{n.ref}.{n.pin}"
                if pad in self.pad_net:
                    fn = "".join(c for c in (n.pinfunction or "").upper() if c.isalnum())
                    self.pins.setdefault(n.ref, []).append((pad, self.pad_net[pad], fn))

    def terminal(self, pads):
        """Terminal of a list of pads; a str says what is wrong with it."""
        pads = list(dict.fromkeys(pads))
        missing = [p for p in pads if p not in self.pad_net]
        if missing:
            return f"pad {', '.join(missing)} does not exist on the board"
        nets = sorted({self.pad_net[p] for p in pads})
        if len(nets) != 1 or not nets[0]:
            return f"pads {', '.join(pads)} are not on one net" + (f" (they are on {', '.join(nets)})" if len(nets) > 1 else "")
        return circuit.Terminal(nets[0], tuple(pads))

    def on(self, ref, pins, net=None):
        """Terminal of the pins of `ref` with one of these functions, on `net` or else on the net of the first; None without any."""
        found = [(pad, n) for pad, n, fn in self.pins.get(ref, []) if fn in pins and (net is None or n == net)]
        if not found:
            return None
        return circuit.Terminal(found[0][1], tuple(dict.fromkeys(p for p, n in found if n == found[0][1])))

    def ground(self, ref):
        """(Terminal or None, the other ground nets of the part)."""
        pins = self.pins.get(ref, [])
        found = [(pad, n) for pad, n, fn in pins if fn in GROUND_PINS]
        if not found:                       # no pin says ground: the ones on a ground net (a pin tied there carries no current)
            found = [(pad, n) for pad, n, _fn in pins if is_ground_name(n)]
        nets = list(dict.fromkeys(n for _p, n in found))
        if not nets:
            return None, []
        return circuit.Terminal(nets[0], tuple(dict.fromkeys(p for p, n in found if n == nets[0]))), nets[1:]

    def inductors(self, a, b):
        """[(pad on a, pad on b)] of the inductors between two nets."""
        out = []
        for ref, pins in self.pins.items():
            if ref.startswith("L") and not ref.startswith("LED"):
                on_a = [p for p, n, _f in pins if n == a]
                on_b = [p for p, n, _f in pins if n == b]
                if on_a and on_b and a != b:
                    out.append((on_a[0], on_b[0]))
        return out


def _check(group, name, table, errors):
    """Is a hand written table usable? What is not is added to `errors`."""
    cls, ok = TREE_TABLES[group], True
    for k in names(cls):
        v = getattr(table, k)
        if v is None:
            if k in REQUIRED[group]:
                errors.append(f"[{group}.{name}] needs {k}")
                ok = False
        elif msg := problem(cls, k, v):
            errors.append(f"[{group}.{name}] {k}: {msg}")
            ok = False
    return ok


def _regulator(board, ref, table, found, problems, errors):
    """circuit.Regulator from its table (may be None) and what was inferred (may be None)."""
    reg = circuit.Regulator(ref, (table and table.type) or (found and found.type), proposed=bool(table and table.proposed))
    declared = {}
    for key in ("input", "output", "ground", "output_ground"):
        pads = table and getattr(table, key)
        if pads:
            t = board.terminal(pads)
            if isinstance(t, str):
                errors.append(f"[regulators.{ref}] {key}: {t}")
            else:
                declared[key] = t
    vin = declared["input"].net if "input" in declared else (found.vin_net if found else "")
    vout = declared["output"].net if "output" in declared else (found.vout_net if found else "")
    sw = found.sw_net if found else ""
    reg.input = declared.get("input") or (board.on(ref, IN_PINS, vin) if vin else None)
    reg.output = declared.get("output")
    if reg.output is None and vout:
        coils = board.inductors(sw, vout) if sw and reg.type == "switching" else []
        if coils and vout == vin:
            problems.append(f"{ref}: its inductor goes from the input to the switch node (a boost?): declare its output pads")
        elif coils:
            reg.output = circuit.Terminal(vout, tuple(b for _a, b in coils))
        else:
            reg.output = board.on(ref, OUT_PINS, vout)
    if sw and reg.type == "switching" and reg.output and reg.input and reg.output.net != reg.input.net:
        coils = board.inductors(sw, reg.output.net)
        pins = board.on(ref, SW_PINS, sw)
        if coils and pins:
            reg.switch = (pins, circuit.Terminal(sw, tuple(a for a, _b in coils)))
    if "ground" in declared:
        reg.ground = declared["ground"]
    else:
        reg.ground, others = board.ground(ref)
        if others and reg.type != "isolated":
            problems.append(f"{ref}: its ground pins are on more than one net; {reg.ground.net} is taken (declare `ground`)")
        if reg.type == "isolated":
            reg.ground = None
    reg.output_ground = declared.get("output_ground")

    if table and table.volts is not None:
        reg.volts = table.volts
    elif found and found.vout.known and reg.type != "isolated":
        reg.volts, reg.notes["volts"] = found.vout.value, f"inferred: {found.vout.why}"
    elif reg.output and reg.type != "isolated" and name_voltage(reg.output.net) is not None:
        reg.volts = name_voltage(reg.output.net)
        reg.notes["volts"] = f"inferred: net name {reg.output.net}"
    if reg.type != "linear":
        if table and table.efficiency is not None:
            reg.efficiency = table.efficiency
        else:
            reg.efficiency, reg.notes["efficiency"] = DEFAULT_EFFICIENCY, "default"
    if reg.type == "linear":
        if table and table.quiescent_a is not None:
            reg.quiescent_a = table.quiescent_a
        else:
            reg.notes["quiescent_a"] = "default"
    for key, label, terminal in (("input", "input pads", reg.input), ("output", "output pads", reg.output)):
        if terminal is None:
            problems.append(f"{ref}: its {label} are unknown: declare `{key}` in [regulators.{ref}]")
    return reg


def _connected(regulators, sources, loads, declared_refs):
    """The declared regulators, and the inferred ones that share a supply net with the tree."""
    nets = {t.net for x in (*sources, *loads) for t in [x.supply]}
    chosen = {r.ref: r for r in regulators if r.ref in declared_refs}
    while True:
        nets |= {t.net for r in chosen.values() for t in (r.input, r.output) if t}
        more = {r.ref: r for r in regulators if r.ref not in chosen and any(t and t.net in nets for t in (r.input, r.output))}
        if not more:
            return [r for r in regulators if r.ref in chosen]
        chosen |= more


def build(declared, facts, netlist, inf) -> dict:
    if not declared_tree(declared):
        return empty()
    board = _Board(facts, netlist, inf)
    out = empty()
    errors, problems = out["errors"], out["problems"]
    sources, loads, regulators = [], [], []
    for group, store, cls in (("sources", sources, circuit.Source), ("loads", loads, circuit.Load)):
        for name, table in getattr(declared, group).items():
            if not _check(group, name, table, errors):
                continue
            supply, ground = board.terminal(table.supply), board.terminal(table.ground)
            bad = [f"[{group}.{name}] {k}: {t}" for k, t in (("supply", supply), ("ground", ground)) if isinstance(t, str)]
            errors.extend(bad)
            if not bad:
                value = table.volts if group == "sources" else table.amps
                store.append(cls(name, supply, ground, value, bool(table.proposed)))
    usable = {ref: t for ref, t in declared.regulators.items() if _check("regulators", ref, t, errors)}
    for ref in dict.fromkeys([*usable, *inf.regulators]):
        notes = []
        reg = _regulator(board, ref, usable.get(ref), inf.regulators.get(ref), notes, errors)
        regulators.append((reg, notes))
    kept = _connected([r for r, _n in regulators], sources, loads, set(usable))
    for reg, notes in regulators:
        if reg in kept:
            problems.extend(notes)
    if errors:                  # a wrong table would leave currents out without saying so
        errors.append("Nothing of the power tree is computed until these are fixed")
        return out
    solution = circuit.solve(sources, kept, loads)
    errors.extend(solution.errors)
    problems.extend(solution.problems)
    out["scenarios"] = solution.scenarios
    out["cases"] = _cases(solution, {c.name for c in declared.currents})
    out["power"] = _power(solution, kept)
    out["nodes"] = _nodes(solution, sources, kept, loads)
    return out


def _cases(solution, taken):
    out = []
    for c in solution.cases:
        base = f"tree {c.net}" + ("" if c.scenario == circuit.MAIN else f" ({c.scenario})")
        name, n = base, 1
        while name in taken:
            n += 1
            name = f"{base} #{n}"
        taken.add(name)
        out.append({"name": name, "net": c.net, "scenario": c.scenario, "injections": [{"pad": p, "amps": a} for p, a in c.pads.items()],
                    "source": "proposed" if c.proposed else "inferred", "why": c.why})
    return out


def _power(solution, regulators):
    out = {}
    for s in solution.scenarios:
        for r in regulators:
            flow = solution.flows[s, "regulator", r.ref]
            if flow.watts is None:
                continue
            why = f"power tree: input {fmt(flow.amps_in, 4)} A, output {fmt(flow.amps_out, 4)} A at {fmt(r.volts, 4)} V; {flow.why}"
            out.setdefault(s, {})[r.ref] = Value(flow.watts, "proposed" if flow.proposed else "inferred", why).to_dict()
    return out


def _nodes(solution, sources, regulators, loads):
    feeder = {}
    for s in sources:
        feeder.setdefault(s.supply.net, f"source:{s.name}")
    for r in regulators:
        if r.output:
            feeder.setdefault(r.output.net, f"regulator:{r.ref}")

    def node(kind, name, label, net, volts, terminal_net, proposed):
        flows = {s: solution.flows[s, kind, name] for s in solution.scenarios}
        return {"id": f"{kind}:{name}", "kind": kind, "name": name, "label": label, "net": net, "volts": volts,
                "parent": feeder.get(terminal_net) if kind != "source" else None,
                "amps": {s: f.amps_out if kind == "source" else f.amps_in for s, f in flows.items()},
                "amps_out": {s: f.amps_out for s, f in flows.items()},
                "watts": {s: f.watts for s, f in flows.items()},
                "source": "proposed" if proposed or any(f.proposed for f in flows.values()) else "declared" if kind != "regulator" else "inferred",
                "why": "; ".join(dict.fromkeys(f.why for f in flows.values() if f.why))}
    out = [node("source", s.name, s.name, s.supply.net, s.volts, None, s.proposed) for s in sources]
    out += [node("regulator", r.ref, f"{r.ref} ({r.type or 'unknown type'})", r.output.net if r.output else "", r.volts,
                 r.input.net if r.input else None, r.proposed) for r in regulators]
    volts = {r.output.net: r.volts for r in regulators if r.output} | {s.supply.net: s.volts for s in sources}
    out += [node("load", l.name, l.name, l.supply.net, volts.get(l.supply.net), l.supply.net, l.proposed) for l in loads]
    return out
