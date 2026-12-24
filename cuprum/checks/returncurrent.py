"""Return current of the power under the sensing area (#84).

Every DC current known on a ground net (the cases of the power tree and those written by hand) is superposed per scenario.
Two things are measured on it, whatever pads the hand written cases picked:

- the voltage it puts between the ground pads of the sensing parts, against a limit;
- how much of it, and of which load's, passes through the sensing area: the copper of the analog nets and the pads of their
  parts, with `sense_area_mm` around, seen from above.

The current that passes through the area is the largest net current that crosses, inside the area, one equipotential of the
solution. Every path from where current enters to where it leaves crosses each equipotential between them once, so it never
exceeds the current there is, nothing is counted twice, and an area that spans all the copper gets all of it.

The voltages are those of the DC solutions of the checks, superposed; the current through the area is measured on a solution
on the grid ([run] mesh or not), because only there the current from cell to cell adds up exactly. That grid is UNDER_STEP,
coarser than that of the maps: the share of the current in an area changes less between 0.2 and 0.4 mm than it does between any
two steps (some 10 %), and it is solved four times faster.

What each load puts between the two pads needs one solution for all of them, not one each (reciprocity): with 1 A fed from one
pad to the other, the potential at a pad is the voltage that 1 A entering there puts between the two.

DC only: above some kHz the return current follows its own trace, and this says nothing about it."""
import copy
from dataclasses import replace

import numpy as np
from shapely.ops import unary_union

from .. import power_tree
from ..engine import keys
from ..engine.store import MISS
from ..solvers import dc
from . import Check, Finding, Result, filters, fmt, register
from .maps import arrows, overlay

MIN_AMPS = 0.1          # a load that returns less is not told apart: it is part of "the rest"
UNDER_STEP = 0.4        # mm, of the grid the current under the area is measured on
SHUNT_MAX_OHM = 0.1
NOT_SENSING = {"connector", "transistor", "inductor"}      # parts that carry or pass on the signal, not read it
DENSITY_STOPS = [(0.0, "#2b3a8f"), (0.5, "#1f9ab0"), (1.0, "#f4e04d")]
DC_ONLY = "DC only: at high frequency the return current follows its trace"


def sensing(ctx):
    """({analog net: why it is one}, sorted refs of the parts that read them)."""
    nets = {}
    for n in ctx.merged["nets"]:
        if n["kind"]["value"] == "analog":
            nets[n["name"]] = n["kind"]["why"] or n["kind"]["source"]
    refs = set()
    for p in ctx.facts["pads"]:
        part = ctx.inferred.parts.get(p["ref"])
        if p["net"] not in nets or part is None or part.role in NOT_SENSING:
            continue
        if part.role == "resistor" and part.num is not None and part.num <= SHUNT_MAX_OHM:
            continue        # a shunt: its ground pad carries the current it measures
        refs.add(p["ref"])
    return nets, sorted(refs)


def area(ctx, nets, refs, margin):
    """The sensing area, mm: the copper of the analog nets and the pads of their parts, `margin` around."""
    shapes = [ctx.board.copper(n, layer) for n in sorted(nets) for layer in ctx.stack.names]
    refs = set(refs)
    shapes += [s for p in ctx.board.pads() if p.id.rsplit(".", 1)[0] in refs for s in p.shapes.values()]
    shapes = [s for s in shapes if not s.is_empty]
    return unary_union(shapes).buffer(margin) if shapes else None


def _zero(x):
    """Rounding noise of the solver, not a number to print."""
    return 0.0 if x is not None and abs(x) < 1e-6 else x


def current_through(res, inside):
    """A that pass through the cells of `inside` in a DC solution on the grid, whose network conserves the current exactly."""
    levels, deltas, kinds = [], [], []
    for name in res.stack.names:
        V, edges = res.V[name], res.edges(name)
        here = res.live[name] & inside
        for axis in (0, 1):             # 0: towards +x, 1: towards +y
            a, b = (slice(None), slice(None, -1)), (slice(None), slice(1, None))
            if axis:
                a, b = (slice(None, -1), slice(None)), (slice(1, None), slice(None))
            ok = here[a] & here[b]
            va, vb = V[a][ok], V[b][ok]
            down = np.abs(edges[axis][ok])              # from the higher potential to the lower one
            levels += [np.minimum(va, vb), np.maximum(va, vb)]
            deltas += [down, -down]
            kinds += [np.ones(len(down)), np.zeros(len(down))]     # at one level, edges end before others start
    levels, deltas, kinds = map(np.concatenate, (levels, deltas, kinds))
    if not len(levels):
        return 0.0
    return _zero(float(max(np.cumsum(deltas[np.lexsort((kinds, levels))]).max(), 0.0)))


def _entering(injections):
    """A that enter the net: what enters and leaves at one pad cancels first."""
    at = {}
    for i in injections:
        at[i.label] = at.get(i.label, 0.0) + i.amps
    return sum(a for a in at.values() if a > 0)


class _Loads:
    """What each load of the power tree returns on each ground net: the tree solved with that load alone."""

    def __init__(self, ctx):
        self.ctx, self.scenarios = ctx, ctx.merged["tree"]["scenarios"]
        declared = ctx.raw.declared
        self.tables = declared.loads if ctx.merged["tree"]["cases"] else {}
        self._base = None

    def _solve(self, loads):
        d = copy.copy(self.ctx.raw.declared)
        d.loads = loads
        return power_tree.build(d, self.ctx.facts, self.ctx.netlist, self.ctx.inferred)

    @staticmethod
    def _pads(tree, net, scenario):
        for c in tree["cases"]:
            if c["net"] == net and c["scenario"] == scenario:
                return {i["pad"]: i["amps"] for i in c["injections"]}
        return {}

    def of(self, name, net, scenario):
        """{pad: A} that load `name` adds to the net: what the tree with it alone has over the tree without loads."""
        table = self.tables[name]
        amps = table.amps if isinstance(table.amps, dict) else {s: table.amps for s in self.scenarios}
        alone = self._solve({name: replace(table, amps={s: amps.get(s, 0.0) for s in self.scenarios})})
        if self._base is None:
            self._base = self._solve({})
        with_it, without = self._pads(alone, net, scenario), self._pads(self._base, net, scenario)
        pads = {p: with_it.get(p, 0.0) - without.get(p, 0.0) for p in {*with_it, *without}}
        return {p: a for p, a in sorted(pads.items()) if abs(a) > 1e-9}


def _solve(ctx, net, injections, triangles=False, step=UNDER_STEP, reference=None):
    """DC solution of the injections together; the one the most current leaves through is the reference."""
    at = {}
    for i in injections:
        at[i.label] = replace(i, amps=at[i.label].amps + i.amps) if i.label in at else i
    order = list(at.values())
    if reference:
        order.sort(key=lambda i: i.label != reference)
    else:
        order.sort(key=lambda i: (i.amps, i.label))
    # kept like the solutions of the cases: it is worked out again only when the copper or the currents change
    key = keys.fingerprint("return", keys.code_version(), ctx.raw.board.net_hash(net), net, ctx.stack, triangles, step,
                           [[i.label, i.amps, i.point, [p.shapes for p in i.pads]] for i in order])
    res = ctx.store.get(key)
    if res is MISS:
        res = dc.solve(ctx.board, net, order, ctx.stack, step=step, progress=ctx.progress, stop=ctx.stop, triangles=triangles)
        ctx.store.put(key, res)
    return res


def _contributors(ctx, loads, scenario, net, cases):
    """[(what, A, [injections])] of who puts current on the net; loads below MIN_AMPS are left to the rest."""
    hand = [c for c in cases if not c.why]           # only the power tree says why
    out = [(f"case '{c.name}'", _entering(c.injections), c.injections) for c in hand]
    if len(hand) < len(cases) and loads.tables:
        for name in loads.tables:
            pads = loads.of(name, net, scenario)
            amps = sum(a for a in pads.values() if a > 0)
            if amps >= MIN_AMPS:
                out.append((f"load {name}", amps, [dc.Injection(p, a, ctx.pads(p)) for p, a in pads.items()]))
    return out


def _per_amp(ctx, net, hi, lo, parts):
    """{injection label: mV that 1 A entering there puts from pad `hi` to pad `lo`}, solved once (reciprocity). The reference
    is a pad where the return leaves, not one of the two: the solver holds it at one voltage all over, which a pad in the
    middle of the flow would short."""
    ends = [i for _what, _amps, injections in parts for i in sorted(injections, key=lambda i: i.amps)]
    reference = next((i.label for i in ends if i.amps < 0 and i.label not in (hi, lo)), None)
    probe = [dc.Injection(hi, 1.0, ctx.pads(hi)), dc.Injection(lo, -1.0, ctx.pads(lo))]
    probe += [replace(i, amps=0.0) for i in ends if i.label not in (hi, lo)]
    try:
        solved = _solve(ctx, net, probe, ctx.triangles, step=0.2, reference=reference)
        return {d["label"]: d["mv"] for d in solved.drops}
    except ValueError:
        return {}


def _potential(results, pads):
    """(V of the pads with every solution together, which solutions reach them); (None, ()) when none does."""
    found = [(k, v) for k, v in ((k, r.pad_potential(pads)) for k, r in enumerate(results)) if v is not None]
    return (sum(v for _k, v in found), tuple(k for k, _v in found)) if found else (None, ())


def _spread(ctx, results, net, refs):
    """(mV, pad id high, pad id low) of the two ground pads of sensing parts farthest apart in voltage; None without two."""
    groups = {}
    refs = set(refs)
    for p in ctx.facts["pads"]:
        if p["ref"] not in refs or p["net"] != net:
            continue
        v, reach = _potential(results, ctx.pads(p["id"]))
        if v is not None:
            groups.setdefault(reach, {})[p["id"]] = v       # only pads the same solutions reach compare
    best = None
    for found in groups.values():
        if len(found) < 2:
            continue
        hi, lo = max(sorted(found), key=found.get), min(sorted(found), key=found.get)
        mv = _zero((found[hi] - found[lo]) * 1000)
        if best is None or mv > best[0]:
            best = (mv, hi, lo)
    return best


def _shunt_signal(ctx, scenario):
    """(mV, ref, A) of the smallest signal on a shunt whose current is known in the scenario, else None."""
    found = []
    cases = [c for c in ctx.scenarios().get(scenario, []) if ctx.kind(c.net) != "ground"]
    for ref, part in sorted(ctx.inferred.parts.items()):
        if part.role != "resistor" or part.num is None or not 0 < part.num <= SHUNT_MAX_OHM:
            continue
        ids = {p["id"] for p in ctx.facts["pads"] if p["ref"] == ref}
        by_net = {}
        for c in cases:
            for i in c.injections:
                if i.label in ids:
                    by_net[c.net] = by_net.get(c.net, 0.0) + i.amps
        amps = max((abs(a) for a in by_net.values()), default=0.0)
        if amps >= MIN_AMPS:
            found.append((amps * part.num * 1000, ref, amps))
    return min(found, default=None)


def _limit(ctx, scenario):
    """(limit in mV, what it is, its provenance): the stricter of the two settings."""
    mv, pct = ctx.env("return_offset_mv"), ctx.env("return_offset_pct")
    prov = [ctx.env_prov("return_offset_mv", "return offset limit, mV:")]
    signal = _shunt_signal(ctx, scenario)
    if signal and signal[0] * pct / 100 < mv:
        limit = signal[0] * pct / 100
        return limit, f"{fmt(pct)} % of the {fmt(signal[0], 3)} mV on shunt {signal[1]} at {fmt(signal[2], 3)} A", \
            [ctx.env_prov("return_offset_pct", "return offset limit, % of the shunt signal:")]
    return mv, "return_offset_mv", prov


def _map(ctx, results, inside, net, scenario, label):
    out = []
    res = results[0]
    for name in res.stack.names:
        live = np.logical_or.reduce([r.live[name] for r in results])
        if not live.any():
            continue
        jx, jy = sum(r.Jx[name] for r in results), sum(r.Jy[name] for r in results)
        js = np.hypot(jx, jy)
        top = float(np.percentile(js[live], 99)) or 1.0
        shown = overlay(f"return:{net}:{scenario}:{name}", f"Return current · {label} · {name} (bright: sensing area)", name, label,
                        js, live, res.image_bbox(), 0, top, "A/mm", "return current density", DENSITY_STOPS,
                        alpha=np.where(inside, 235, 80))
        flow = arrows(jx, jy, live, *res.cell_xy(0, 0), res.step)
        if flow:
            shown["arrows"] = flow
        out.append(shown)
    return out


def _return(ctx):
    on_ground = [c for c in ctx.judged_cases() if ctx.kind(c.net) == "ground"]
    tree = ctx.merged["tree"]
    missing = [p for p in tree["problems"] if p.startswith("Ground net")]
    if not on_ground:
        why = "; ".join(missing) or "declare [sources] and [loads], or a current case on the ground net"
        return Result("info", f"no current returns on a ground net: {why}")
    nets, refs = sensing(ctx)
    if not refs:
        return Result("info", "no sensing area: no analog net has a part (set the kind of a net to analog in [nets])")
    margin = ctx.env("sense_area_mm")
    shape = area(ctx, nets, refs, margin)
    analog = "; ".join(f"{n}: {why}" for n, why in sorted(nets.items()))
    findings = [Finding("info", f"sensing area: {fmt(margin)} mm around the analog nets ({analog}) and the pads of "
                                f"{', '.join(refs)}. {DC_ONLY}", {"refs": refs}, [ctx.env_prov("sense_area_mm", "sensing area margin, mm:")])]
    loads = _Loads(ctx)
    overlays, rows, shares = [], [], []
    keys = list(dict.fromkeys((c.net, c.scenario) for c in on_ground))
    scenarios = {s for _n, s in keys}
    for net, scenario in keys:
        cases = [c for c in on_ground if (c.net, c.scenario) == (net, scenario)]
        label = f"{net} return" + (f" ({scenario})" if len(scenarios) > 1 else "")
        results, used = [], []
        for c in cases:
            try:
                res = ctx.dc(c)
            except ValueError as e:
                findings.append(Finding("error", f"Case '{c.name}': {e}", {"net": net}, ctx.case_prov(c)))
                continue
            findings += [Finding("error", f"Case '{c.name}': {e}", {"net": net}, ctx.case_prov(c)) for e in res.errors]
            results.append(res)
            used.append(c)
        if not results:
            continue
        ctx.progress(f"Return current of {net}")
        together = [i for c in used for i in c.injections]
        total = _entering(together)
        coarse = _solve(ctx, net, together)
        coarse_inside = coarse.grid.raster(shape)
        under = current_through(coarse, coarse_inside)
        parts = _contributors(ctx, loads, scenario, net, used)
        spread = _spread(ctx, results, net, refs)
        limit, of_what, limit_prov = _limit(ctx, scenario)
        overlays += _map(ctx, results, results[0].grid.raster(shape), net, scenario, label)
        prov = [p for c in used for p in ctx.case_prov(c)[:1]] + [ctx.copper_prov(n) for n in ctx.stack.names] \
            + [ctx.prov(f"analog nets {', '.join(sorted(nets))}", "inferred")]

        by = []
        alone = len(parts) == 1 and abs(parts[0][1] - total) < 1e-9          # the only one: what there is, is its own
        per_amp = _per_amp(ctx, net, *spread[1:], parts) if spread and parts and not alone else {}
        for what, amps, injections in parts:
            through = under if alone else current_through(_solve(ctx, net, injections), coarse_inside)
            mv = None
            if alone and spread:
                mv = spread[0]
            elif per_amp:                       # an injection the probe did not reach is on other copper: nothing
                mv = _zero(sum(i.amps * per_amp.get(i.label, 0.0) for i in injections))
            by.append({"what": what, "amps": amps, "under_amps": through, "mv": mv})
        by.sort(key=lambda r: (-r["under_amps"], -r["amps"], r["what"]))
        row = {"net": net, "scenario": scenario, "amps": total, "under_amps": under, "limit_mv": limit,
               "offset_mv": spread[0] if spread else None, "pads": list(spread[1:]) if spread else [], "by": by}
        rows.append(row)
        passes = f"{fmt(under, 3)} A of the {fmt(total, 3)} A returning on {net} pass under the sensing area"
        if not spread:
            findings.append(Finding("info", f"{label}: {passes}; no two grounds of sensing parts to compare", {"net": net},
                                    prov, row))
            continue
        mv, hi, lo = spread
        over = mv > limit
        causes = ", ".join(f"{r['what']} {fmt(r['mv'], 3)} mV" for r in sorted(by, key=lambda r: -abs(r["mv"] or 0))[:5]
                           if r["mv"] is not None)
        rest = mv - sum(r["mv"] or 0 for r in by)
        if causes and abs(rest) > max(0.005 * mv, 0.001):
            causes += f", the rest {fmt(rest, 3)} mV"
        msg = (f"{label}: {fmt(mv, 3)} mV between the grounds of the sensing parts {hi} and {lo}, "
               f"{'over' if over else 'within'} the {fmt(limit, 3)} mV limit ({of_what}); {passes}"
               + (f". Of the {fmt(mv, 3)} mV: {causes}" if causes else ""))
        pad = next(p for p in ctx.facts["pads"] if p["id"] == hi)
        where = {"x": round(pad["x"], 3), "y": round(pad["y"], 3), "layer": pad["layers"][0], "net": net,
                 "refs": [hi.rsplit(".", 1)[0], lo.rsplit(".", 1)[0]]}
        findings.append(Finding("warning" if over else "info", msg, where, prov + limit_prov, row))
        for r in by:
            if r["under_amps"] >= 0.01 * r["amps"] and r["under_amps"] >= 0.01:
                part = fmt(100 * r["under_amps"] / r["amps"], 3)
                shares.append(Finding("info", f"{label}: {fmt(r['under_amps'], 3)} A of the {fmt(r['amps'], 3)} A of {r['what']} "
                                              f"({part} %) return under the sensing area", {"net": net}, prov, r))
    findings += shares
    measured = [r for r in rows if r["offset_mv"] is not None]
    over = [r for r in measured if r["offset_mv"] > r["limit_mv"]]
    status = "warn" if over else "pass" if measured else "info"
    if any(f.severity == "error" for f in findings):
        status = "fail"
    if measured:
        worst = max(measured, key=lambda r: r["offset_mv"] / max(r["limit_mv"], 1e-12))
        summary = (f"{fmt(worst['offset_mv'], 3)} mV between sensing grounds ({' and '.join(worst['pads'])}), limit "
                   f"{fmt(worst['limit_mv'], 3)} mV; {fmt(worst['under_amps'], 3)} of {fmt(worst['amps'], 3)} A pass under the sensing area")
    else:
        summary = "no two grounds of sensing parts on a ground net with current"
    if missing:
        summary += f"; {len(missing)} ground nets not computed by the power tree"
    return Result(status, f"{summary}. DC only", findings, overlays, {"rows": rows, "nets": nets, "parts": refs})


def _ground_nets(ctx):
    return [c.net for c in ctx.cases() if ctx.kind(c.net) == "ground"]


register(
    Check("current.return", "Current", "Return under sensing", ["currents"], _return,
          inputs=("board", "netlist", "inferred", "settings.stackup", "settings.environment", "settings.currents", "settings.nets", "dc"),
          cost="slow", corners=True, scope=filters.nets(_ground_nets)),
)
