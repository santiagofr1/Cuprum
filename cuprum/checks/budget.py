"""Voltage budget of every load of the power tree: what is left between its supply and ground pads.

    effective = nominal x (1 - accuracy) - copper on the supply - copper on the return - drop on the series links

The nominal voltage is the one of the source or regulator that feeds the load, held between its output and ground pads, or
between its remote sense pads (`sense`, `sense_ground`), which compensates what drops up to them. Copper drops are potential
differences between pads of one net in the DC solutions of that net (the case of the power tree and any [[currents]] of the
same scenario add up), link drops are I x R with the currents of the tree. With several pads or several paths, the worst.
What is not known (a net that was not computed, a link without resistance, pads that copper does not join) leaves the load
not evaluated: nothing is assumed."""
import re

from ..model.circuit import _components
from . import Check, Finding, Result, filters, fmt, register
from .context import MISSING_TEXT

MAX_PATHS = 64
EPS_V = 1e-9
IDLE = "nothing draws current here in this scenario"


class _Unknown(Exception):
    pass


def _paths(links, start, end, seen=()):
    """[[(link, from terminal, to terminal)]] of every way through the links from net `start` to net `end`."""
    if start == end:
        return [[]]
    out = []
    for link in links:
        for here, there in (("a", "b"), ("b", "a")):
            if link[here]["net"] == start and link[there]["net"] not in (*seen, start):
                rest = _paths(links, link[there]["net"], end, (*seen, start))
                out += [[(link, link[here], link[there]), *tail] for tail in rest]
        if len(out) > MAX_PATHS:
            raise _Unknown(f"more than {MAX_PATHS} ways through the links")
    return out


class _Scenario:
    def __init__(self, ctx, budget, name):
        self.ctx, self.name = ctx, name
        self.links, self.amps = budget["links"], budget["link_amps"][name]
        self.known = set(budget["known"][name])
        self.used = {}          # net -> [Case] read, for the provenance

    def potentials(self, net, pads):
        """{pad: V} of these pads of a net, the cases of the scenario added up; None when nothing flows in the net."""
        if net not in self.known:
            raise _Unknown(f"the currents of net {net} are not computed (see Power tree)")
        cases = [c for c in self.ctx.cases() if c.net == net and c.scenario == self.name]
        if not cases:
            return None
        self.used[net] = cases
        total = dict.fromkeys(pads, 0.0)
        for case in cases:
            try:
                res = self.ctx.dc(case)
            except ValueError as e:
                raise _Unknown(f"case '{case.name}' cannot be solved: {e}")
            if res.errors:
                raise _Unknown(f"case '{case.name}': {res.errors[0]}")
            for pad in pads:
                v = res.pad_potential(self.ctx.pads(pad))
                if v is None:
                    raise _Unknown(f"pad {pad} is not connected by copper of {net} to the rest of the path")
                total[pad] += v
        return total

    def copper(self, net, start, end, sign, worst):
        """Drop (V) from the pads `start` to the pads `end` of a net: the largest (`worst`) or, of a sense point, the one
        that compensates the least. `sign` is -1 on the return, where the current flows towards `start`."""
        v = self.potentials(net, list(dict.fromkeys([*start, *end])))
        if v is None:
            if set(start) == set(end):
                return 0.0
            raise _Unknown(IDLE)
        ends = [sign * v[p] for p in end]
        return max(sign * v[p] for p in start) - (min(ends) if worst else max(ends))

    def link_drop(self, link, start, sign):
        ref = link["ref"]
        if re.match(r"D\d", ref):
            raise _Unknown(f"link {ref} is a diode, and its forward voltage is not modelled")
        amps = self.amps[ref] * (1 if link["a"] == start else -1)
        if not amps:
            return 0.0
        if link["ohms"] is None:
            raise _Unknown(f"the resistance of link {ref} is unknown (give `ohms` in [links] or a Cuprum_R field)")
        return sign * amps * link["ohms"]

    def walk(self, source, target, path, sign, worst):
        """(copper drop, link drop) from a terminal to another one through the links of `path`."""
        copper = linked = 0.0
        start = source["pads"]
        for link, here, there in path:
            copper += self.copper(here["net"], start, here["pads"], sign, worst)
            linked += self.link_drop(link, here, sign)
            start = there["pads"]
        copper += self.copper(target["net"], start, target["pads"], sign, worst)
        return copper, linked

    def side(self, source, load, sense, sign, what):
        """(copper drop, link drop, links used) of the supply or of the return, the path that loses most."""
        ways = _paths(self.links, source["net"], load["net"])
        if not ways:
            raise _Unknown(f"the {what} of the load (net {load['net']}) does not reach net {source['net']} of what feeds it")
        sensed = _paths(self.links, source["net"], sense["net"]) if sense else []
        if sense and not sensed:
            raise _Unknown(f"the {what} sense pads (net {sense['net']}) are not on the {what} of what feeds the load")
        found = []
        for way in ways:
            copper, linked = self.walk(source, load, way, sign, True)
            if sense:       # compensated along the way that shares the most with the one of the load
                def shared(other):
                    n = 0
                    while n < min(len(way), len(other)) and way[n][0] is other[n][0]:
                        n += 1
                    return n
                most = max(shared(o) for o in sensed)
                back = min((self.walk(source, sense, o, sign, False) for o in sensed if shared(o) == most), key=sum)
                copper, linked = copper - back[0], linked - back[1]
            found.append((copper, linked, [step[0] for step in way]))
        return max(found, key=lambda f: f[0] + f[1])


def _feeder(budget, net):
    """The one source or regulator that feeds `net`, directly or through links."""
    joined = _components([net], [(l["a"]["net"], l["b"]["net"]) for l in budget["links"]])
    found = [f for f in budget["feeders"] if f["out"]["net"] in joined[net]]
    if len(found) != 1:
        raise _Unknown(f"nothing in the power tree feeds net {net}" if not found else f"more than one supply feeds net {net}")
    return found[0]


def _limits(ctx, load):
    out = []
    if load["tolerance"]:
        out.append(ctx.prov(f"tolerance of load {load['name']} ±{fmt(load['tolerance']['value'], 4)} %", load["tolerance"]["source"]))
    if load["v_min"]:
        out.append(ctx.prov(f"v_min of load {load['name']} {fmt(load['v_min']['value'], 4)} V", load["v_min"]["source"]))
    return out


def _evaluate(ctx, budget, load, scenario):
    """(row, provenance) of one load in one scenario. Raises _Unknown."""
    feeder = _feeder(budget, load["supply"]["net"])
    name = feeder["name"]
    if feeder["volts"] is None:
        raise _Unknown(f"the output voltage of {name} is unknown")
    if feeder["ground"] is None:
        raise _Unknown(f"the ground pads of {name} are unknown")
    nominal, accuracy = feeder["volts"]["value"], feeder["accuracy"]["value"]
    at = _Scenario(ctx, budget, scenario)
    copper_up, links_up, used_up = at.side(feeder["out"], load["supply"], feeder["sense"], 1, "supply")
    copper_back, links_back, used_back = at.side(feeder["ground"], load["ground"], feeder["sense_ground"], -1, "return")
    lost = nominal * accuracy / 100
    linked = links_up + links_back
    effective = nominal - lost - copper_up - copper_back - linked

    tolerance, v_min = load["tolerance"], load["v_min"]
    lows = ([nominal * (1 - tolerance["value"] / 100)] if tolerance else []) + ([v_min["value"]] if v_min else [])
    limit = max(lows) if lows else None
    # the highest it can be: a sense point farther than the load raises its voltage
    high = nominal + lost - min(copper_up + copper_back + linked, 0.0)
    ceiling = nominal * (1 + tolerance["value"] / 100) if tolerance else None
    over = ceiling is not None and high > ceiling + EPS_V
    status = "info" if limit is None else "fail" if effective < limit - EPS_V or over else "pass"

    prov = [ctx.prov(f"voltage of {name} {fmt(nominal, 4)} V", feeder["volts"]["source"]),
            ctx.prov(f"accuracy of {name} ±{fmt(accuracy, 4)} %", feeder["accuracy"]["source"]), *_limits(ctx, load)]
    for key, label in (("sense", "remote sense of"), ("sense_ground", "remote sense ground of")):
        if feeder[key]:
            prov.append(ctx.prov(f"{label} {name} at {', '.join(feeder[key]['pads'])}", feeder[key]["source"]))
    prov += [ctx.prov(f"resistance of link {l['ref']} {fmt(l['ohms'], 4)} ohm", l["source"])
             for l in {l["ref"]: l for l in [*used_up, *used_back]}.values() if l["ohms"] is not None]
    for cases in at.used.values():
        prov += [ctx.prov(f"currents of case '{c.name}'", c.source) for c in cases]
    prov += [ctx.copper_prov(layer) for layer in ctx.stack.names]
    row = {"status": status, "feeder": name, "nominal_v": nominal, "effective_v": effective, "limit_v": limit,
           "margin_mv": None if limit is None else (effective - limit) * 1000, "high_v": high, "ceiling_v": ceiling,
           "too_high": over, "accuracy_mv": lost * 1000, "supply_mv": copper_up * 1000, "return_mv": copper_back * 1000,
           "links_mv": linked * 1000, "drop_mv": (nominal - effective) * 1000, "sensed": bool(feeder["sense"] or feeder["sense_ground"])}
    return row, prov


def _mv(v):
    return fmt(round(v, 3) + 0.0, 4)


def _message(load, row, scenario, several):
    text = (f"Load {load}{f' in {scenario!r}' if several else ''}: {fmt(row['effective_v'], 5)} V of {fmt(row['nominal_v'], 5)} V "
            f"from {row['feeder']}: drop {_mv(row['drop_mv'])} mV (supply copper {_mv(row['supply_mv'])}, return copper "
            f"{_mv(row['return_mv'])}, links {_mv(row['links_mv'])}, accuracy {_mv(row['accuracy_mv'])})")
    if row["sensed"]:
        text += ", after remote sense"
    if row["limit_v"] is not None:
        text += f"; margin {_mv(row['margin_mv'])} mV over the {fmt(row['limit_v'], 5)} V it needs"
    else:
        text += "; no tolerance_pct or v_min declared"
    if row["too_high"]:
        text += f"; it can reach {fmt(row['high_v'], 5)} V, above the {fmt(row['ceiling_v'], 5)} V of its tolerance"
    return text


def _where(ctx, load):
    pad = next((p for p in ctx.facts["pads"] if p["id"] == load["supply"]["pads"][0]), None)
    if pad is None:
        return {}
    return {"x": round(pad["x"], 3), "y": round(pad["y"], 3), "layer": pad["layers"][0], "net": pad["net"], "refs": [pad["ref"]]}


def _loads(ctx):
    return ctx.merged["tree"]["budget"].get("loads", [])


def _load_nets(ctx):
    return [load["supply"]["net"] for load in _loads(ctx) if "supply" in load]


def _budget(ctx):
    tree = ctx.merged["tree"]
    # a load that is not resolved has no net: no filter leaves it out
    loads = [load for load in _loads(ctx) if "supply" not in load or ctx.judges_net(load["supply"]["net"])]
    if not loads:
        return Result("info", "no loads: declare [sources] and [loads] in cuprum.toml")
    budget, rows, findings = tree["budget"], [], []
    scenarios = tree["scenarios"] or ["main"]
    for load in loads:
        mine, idle = [], []
        for scenario in scenarios:
            several = len(scenarios) > 1
            label = f"Load {load['name']}{f' in {scenario!r}' if several else ''}"
            try:
                if tree["errors"]:
                    raise _Unknown("the power tree has errors (see Power tree)")
                row, prov = _evaluate(ctx, budget, load, scenario)
            except _Unknown as e:
                row = {"load": load["name"], "scenario": scenario, "status": "none", "reason": str(e)}
                finding = Finding("warning", f"{label} not evaluated: {e}", _where(ctx, load) if not tree["errors"] else {},
                                  [] if tree["errors"] else _limits(ctx, load))
                # a load that draws nothing where nothing else does either is not checked there; the other scenarios say
                (idle if str(e) == IDLE and not load["amps"][scenario] else mine).append((row, finding))
                continue
            row = {"load": load["name"], "scenario": scenario} | row
            severity = "error" if row["status"] == "fail" else "info"
            finding = Finding(severity, _message(load["name"], row, scenario, several), _where(ctx, load), prov,
                              {"effective_v": row["effective_v"], "margin_mv": row["margin_mv"]})
            mine.append((row, finding))
        for row, finding in mine or idle:
            rows.append(row)
            findings.append(finding)

    names = lambda status: list(dict.fromkeys(r["load"] for r in rows if r["status"] == status))
    failed, unknown, free = names("fail"), names("none"), names("info")
    status = "fail" if failed else "warn" if unknown else "info" if free else "pass"
    parts = [f"{len(loads)} load{'' if len(loads) == 1 else 's'}"]
    if failed:
        parts.append(f"out of tolerance: {', '.join(failed)}")
    if unknown:
        parts.append(f"not evaluated: {', '.join(unknown)}")
    if free:
        parts.append(f"without a limit: {', '.join(free)}")
    margins = [r for r in rows if r.get("margin_mv") is not None]
    if margins:
        worst = min(margins, key=lambda r: r["margin_mv"])
        parts.append(f"smallest margin {_mv(worst['margin_mv'])} mV ({worst['load']})")
    return Result(status, "; ".join(parts), findings, [], {"rows": rows})


def _without_currents(ctx):
    """No net got a case: the loads are still listed, as not evaluated."""
    return _budget(ctx) if _loads(ctx) else Result("skipped", MISSING_TEXT["currents"][0])


register(Check("voltage.budget", "Voltage", "Voltage budget", ["currents"], _budget, _without_currents,
               inputs=("board", "settings.stackup", "settings.currents", "dc"), cost="slow", corners=True,
               scope=filters.nets(_load_nets)))
