"""The power tree of a project: the declared tables completed with what the schematic says, solved (model/circuit.py).

`build` returns plain values (it goes into the merged configuration, the web and the report):
  cases    DC current cases for the solvers, one per net and scenario
  power    {scenario: {ref: {value, source, why}}} dissipation of the regulators
  nodes    the blocks of the tree: source -> regulators -> loads, with the series links in between
  budget   what the voltage budget of the loads needs (checks/budget.py): feeders, loads, links and what was solved
  problems, errors, scenarios
"""
import re

from .infer import is_ground_name, name_voltage
from .model import circuit
from .model.settings import TREE_TABLES, names, problem, source_of
from .schematic import parse_rating, parse_value
from .values import Value, fmt

DEFAULT_EFFICIENCY = 0.85
IN_PINS, OUT_PINS, SW_PINS = {"VIN", "IN", "VI"}, {"VO", "VOUT", "OUT"}, {"SW", "LX", "PH"}
GROUND_PINS = {"GND", "PGND", "AGND", "EP", "PAD"}
REQUIRED = {"sources": ("supply", "ground", "volts"), "loads": ("supply", "ground", "amps"), "regulators": (), "links": ()}
LINK_PARTS = re.compile(r"^(R|FB|F)\d")     # resistors, ferrites and fuses: links without a table
SHUNT_OHMS = 0.1                            # a resistor up to this is a link


def empty():
    return {"cases": [], "power": {}, "nodes": [], "problems": [], "errors": [], "scenarios": [], "budget": {}}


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
    for key in ("input", "output", "ground", "output_ground", "sense", "sense_ground"):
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


def _ohms(board, ref):
    """(ohms or None, where from) as the schematic says it: the Cuprum_R field, else the value of a resistor."""
    comp = board.netlist.components.get(ref)
    if comp is None:
        return None, ""
    given = parse_value(comp.fields.get("Cuprum_R"))
    if given is not None:
        return given, "field Cuprum_R"
    if re.match(r"^R\d", ref):
        value = parse_value(comp.value)
        if value is None:
            value = parse_rating(comp.value)["value"]
        if value is not None:
            return value, f"value {comp.value}"
    return None, ""


def _sides(board, ref):
    """[Terminal] of the nets a part is connected to, one per net."""
    pads = {}
    for pad, net, _fn in board.pins.get(ref, []):
        if net and not net.startswith("unconnected-"):
            pads.setdefault(net, []).append(pad)
    return [circuit.Terminal(net, tuple(dict.fromkeys(p))) for net, p in sorted(pads.items())]


def _inferred_link(board, ref):
    """(Link or None, the sides) of a part that is a link without a table saying so."""
    comp = board.netlist.components.get(ref)
    if comp is None or comp.dnp or not LINK_PARTS.match(ref):
        return None, []
    ohms, note = _ohms(board, ref)
    if re.match(r"^R\d", ref) and (ohms is None or ohms > SHUNT_OHMS):
        return None, []
    sides = _sides(board, ref)
    if len(sides) < 2:
        return None, []
    return circuit.Link(ref, sides[0], sides[1], ohms, note=note), sides


def _declared_link(board, ref, table, errors, problems):
    if table.a is None and table.b is None:
        sides = _sides(board, ref)
        if len(sides) != 2:
            errors.append(f"[links.{ref}]: " + (f"{ref} is on {len(sides)} nets: declare `a` and `b`" if ref in board.pins
                                                else f"part {ref} is not on the board: declare `a` and `b`"))
            return None
    elif table.a is None or table.b is None:
        errors.append(f"[links.{ref}] needs both `a` and `b`, or neither")
        return None
    else:
        sides = [board.terminal(table.a), board.terminal(table.b)]
        bad = [f"[links.{ref}] {k}: {t}" for k, t in zip("ab", sides) if isinstance(t, str)]
        errors.extend(bad)
        if bad:
            return None
        if sides[0].net == sides[1].net:
            errors.append(f"[links.{ref}]: both sides are on net {sides[0].net}")
            return None
    comp = board.netlist.components.get(ref)
    if comp and comp.dnp:
        problems.append(f"{ref} is marked not fitted in the schematic and is taken as a link because [links] declares it")
    ohms, note = (table.ohms, "declared") if table.ohms is not None else _ohms(board, ref)
    return circuit.Link(ref, *sides, ohms, bool(table.proposed), note, True)


def _links(board, declared, nets):
    """(links found in the schematic that touch `nets` or one another, refs with more than two terminals that do).
    `nets` grows with the nets the links lead to."""
    off = set(declared)          # a table, whatever it says, replaces what would be inferred
    found, many = {}, []
    candidates = [(ref, *_inferred_link(board, ref)) for ref in sorted(board.pins) if ref not in off]
    while True:
        more = False
        for ref, link, sides in candidates:
            if link is None or ref in found or ref in many or not any(s.net in nets for s in sides):
                continue
            if len(sides) > 2:
                many.append(ref)
                continue
            found[ref] = link
            nets |= {s.net for s in sides}
            more = True
        if not more:
            return list(found.values()), many


def _connected(board, regulators, sources, loads, declared_refs, links, link_tables):
    """(the declared regulators and the inferred ones that share a supply net with the tree, directly or through links;
    the links found in the schematic; the refs of parts that need their sides declared)."""
    nets = {t.net for x in (*sources, *loads) for t in (x.supply, x.ground)}
    nets |= {t.net for l in links for t in (l.a, l.b)}
    chosen = {r.ref: r for r in regulators if r.ref in declared_refs}
    while True:
        nets |= {t.net for r in chosen.values() for t in (r.input, r.output, r.ground, r.output_ground) if t}
        found, many = _links(board, link_tables, nets)
        supplies = ({t.net for x in (*sources, *loads) for t in [x.supply]}
                    | {t.net for r in chosen.values() for t in (r.input, r.output) if t})
        joined = circuit._components(supplies, [(l.a.net, l.b.net) for l in (*links, *found)])
        supplies = {n for s in supplies for n in joined[s]}
        more = {r.ref: r for r in regulators if r.ref not in chosen and any(t and t.net in supplies for t in (r.input, r.output))}
        if not more:
            return [r for r in regulators if r.ref in chosen], found, many
        chosen |= more


def _without_coils(links, regulators, problems):
    """The links but those across the switching inductor of a regulator, which the regulator already carries."""
    coils = {frozenset((r.switch[0].net, r.output.net)): r.ref for r in regulators if r.switch and r.output}
    out = []
    for l in links:
        ref = coils.get(frozenset((l.a.net, l.b.net)))
        if ref is None:
            out.append(l)
        elif l.declared:
            problems.append(f"[links.{l.ref}] is left out: the inductor of {ref} is already part of the regulator")
    return out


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
    links = []
    for ref, table in declared.links.items():
        if _check("links", ref, table, errors) and table.enabled is not False:
            link = _declared_link(board, ref, table, errors, problems)
            if link:
                links.append(link)
    usable = {ref: t for ref, t in declared.regulators.items() if _check("regulators", ref, t, errors)}
    for ref in dict.fromkeys([*usable, *inf.regulators]):
        notes = []
        reg = _regulator(board, ref, usable.get(ref), inf.regulators.get(ref), notes, errors)
        regulators.append((reg, notes))
    kept, found, many = _connected(board, [r for r, _n in regulators], sources, loads, set(usable), links, declared.links)
    problems.extend(f"{ref} has more than two terminals: declare which pads are `a` and `b` in [links.{ref}]" for ref in many)
    links = _without_coils([*links, *found], kept, problems)
    for reg, notes in regulators:
        if reg in kept:
            problems.extend(notes)
    if errors:                  # a wrong table would leave currents out without saying so
        errors.append("Nothing of the power tree is computed until these are fixed")
        out["budget"] = {"loads": [{"name": name} for name in declared.loads]}
        return out
    grounds = {n for l in links for n in (l.a.net, l.b.net) if is_ground_name(n)}
    solution = circuit.solve(sources, kept, loads, links, grounds)
    errors.extend(solution.errors)
    problems.extend(solution.problems)
    out["scenarios"] = solution.scenarios
    out["cases"] = _cases(solution, {c.name for c in declared.currents})
    out["power"] = _power(solution, kept, links)
    out["nodes"] = _nodes(solution, sources, kept, loads, links)
    out["budget"] = _budget(board, declared, solution, sources, kept, loads, links) if loads else {}
    return out


def _budget(board, declared, solution, sources, regulators, loads, links):
    """Plain values of everything the voltage budget reads, each with where it comes from."""
    def terminal(t):
        return None if t is None else {"net": t.net, "pads": list(t.pads)}

    def stated(table, key, default=None):
        value = table and getattr(table, key)
        if value is None:
            return None if default is None else {"value": default, "source": "default"}
        return {"value": value, "source": source_of(table, key)}

    def sense(table, key):
        pads = table and getattr(table, key)
        t = board.terminal(pads) if pads else None
        return None if t is None else terminal(t) | {"source": source_of(table, key)}

    feeders = []
    for s in sources:
        table = declared.sources[s.name]
        feeders.append({"name": f"source {s.name}", "ref": "", "out": terminal(s.supply), "ground": terminal(s.ground),
                        "volts": stated(table, "volts"), "accuracy": stated(table, "accuracy_pct", 0),
                        "sense": None, "sense_ground": None})
    for r in regulators:
        if not r.output:
            continue
        table = declared.regulators.get(r.ref)
        volts = stated(table, "volts")
        if volts is None and r.volts is not None:
            volts = {"value": r.volts, "source": "inferred"}
        feeders.append({"name": r.ref, "ref": r.ref, "out": terminal(r.output),
                        "ground": terminal(r.output_ground if r.type == "isolated" else r.ground),
                        "volts": volts, "accuracy": stated(table, "accuracy_pct", 0),
                        "sense": sense(table, "sense"), "sense_ground": sense(table, "sense_ground")})
    return {
        "feeders": feeders,
        "loads": [{"name": l.name, "supply": terminal(l.supply), "ground": terminal(l.ground),
                   "amps": {s: l.current(s) for s in solution.scenarios},
                   "tolerance": stated(declared.loads[l.name], "tolerance_pct"), "v_min": stated(declared.loads[l.name], "v_min")}
                  for l in loads],
        "links": [{"ref": l.ref, "a": terminal(l.a), "b": terminal(l.b), "ohms": l.ohms,
                   "source": "proposed" if l.proposed else "declared" if l.note == "declared" else "inferred"} for l in links],
        "link_amps": {s: {l.ref: solution.link_amps.get((s, l.ref), 0.0) for l in links} for s in solution.scenarios},
        "known": {s: sorted(solution.known.get(s, ())) for s in solution.scenarios},
    }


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


def _power(solution, regulators, links):
    out = {}
    for s in solution.scenarios:
        for r in regulators:
            flow = solution.flows[s, "regulator", r.ref]
            if flow.watts is None:
                continue
            why = f"power tree: input {fmt(flow.amps_in, 4)} A, output {fmt(flow.amps_out, 4)} A at {fmt(r.volts, 4)} V; {flow.why}"
            out.setdefault(s, {})[r.ref] = Value(flow.watts, "proposed" if flow.proposed else "inferred", why).to_dict()
    carrying = [l for l in links if any(solution.flows[s, "link", l.ref].amps_in for s in solution.scenarios)]
    for s in solution.scenarios:
        for l in carrying:           # one that never carries anything says nothing of the part: hand cases may
            flow = solution.flows[s, "link", l.ref]
            if flow.watts is None:
                continue
            why = f"power tree: {fmt(flow.amps_in, 4)} A through {flow.why}"
            out.setdefault(s, {})[l.ref] = Value(flow.watts, "proposed" if flow.proposed else "inferred", why).to_dict()
    return out


def _places(sources, regulators, links):
    """({supply net: id of the node that feeds it}, {link ref: id of the node it hangs from}), walking from the feeders."""
    feeder, above = {}, {}
    for s in sources:
        feeder.setdefault(s.supply.net, f"source:{s.name}")
    for r in regulators:
        if r.output:
            feeder.setdefault(r.output.net, f"regulator:{r.ref}")
    todo = list(feeder)
    for net in todo:                     # grows while it is walked
        for l in links:
            if l.ref not in above and net in (l.a.net, l.b.net):
                above[l.ref] = feeder[net]
                other = l.b.net if net == l.a.net else l.a.net
                if other not in feeder:
                    feeder[other] = f"link:{l.ref}"
                    todo.append(other)
    return feeder, above


def _nodes(solution, sources, regulators, loads, links):
    feeder, above = _places(sources, regulators, links)
    grounds = {t.net for t in [*(s.ground for s in sources), *(l.ground for l in loads),
                               *(t for r in regulators for t in (r.ground, r.output_ground) if t)]}
    grounds |= {n for l in links for n in (l.a.net, l.b.net) if is_ground_name(n)}
    joined = circuit._components([], [(l.a.net, l.b.net) for l in links])
    volts = {}
    for net, value in [(r.output.net, r.volts) for r in regulators if r.output] + [(s.supply.net, s.volts) for s in sources]:
        volts.update({n: value for n in joined.get(net, (net,))})

    def node(kind, name, label, net, v, parent, proposed, given):
        flows = {s: solution.flows[s, kind, name] for s in solution.scenarios}
        return {"id": f"{kind}:{name}", "kind": kind, "name": name, "label": label, "net": net, "volts": v, "parent": parent,
                "amps": {s: f.amps_out if kind == "source" else f.amps_in for s, f in flows.items()},
                "amps_out": {s: f.amps_out for s, f in flows.items()},
                "watts": {s: f.watts for s, f in flows.items()},
                "source": "proposed" if proposed or any(f.proposed for f in flows.values()) else given,
                "why": "; ".join(dict.fromkeys(f.why for f in flows.values() if f.why))}
    out = [node("source", s.name, s.name, s.supply.net, s.volts, None, s.proposed, "declared") for s in sources]
    out += [node("regulator", r.ref, f"{r.ref} ({r.type or 'unknown type'})", r.output.net if r.output else "", r.volts,
                 feeder.get(r.input.net) if r.input else None, r.proposed, "inferred") for r in regulators]
    out += [node("load", l.name, l.name, l.supply.net, volts.get(l.supply.net), feeder.get(l.supply.net), l.proposed, "declared")
            for l in loads]
    for l in links:
        ground = l.a.net in grounds or l.b.net in grounds
        label = f"{l.ref} ({'resistance unknown' if l.ohms is None else f'{fmt(l.ohms, 4)} ohm'})"
        out.append(node("link", l.ref, label, f"{l.a.net} - {l.b.net}", volts.get(l.a.net), above.get(l.ref), l.proposed,
                        "declared" if l.declared else "inferred") | {"ground": ground})
    return out
