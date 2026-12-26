"""Creepage and clearance across the isolation barriers of cuprum.toml ([insulation], [barriers.NAME]) by IEC 60664-1.

For every barrier the required distances come from the tables of iec60664.py and the board ones from surface_path.py:
clearance through the air and creepage along the surface of the outer layers, around the slots and over the edges. Solder
mask is not counted as insulation. Component bodies, what is mounted on the board and solid insulation (inner layers and
through the thickness of the board) are not checked; a barrier whose sides come that close cannot pass."""
from dataclasses import dataclass

from shapely.geometry import Point
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .. import iec60664 as T
from .. import surface_path as S
from ..model.settings import source_of
from . import Check, Finding, Result, fmt, register, worst_status

TOLERANCE_MM = 1e-3
LIMIT_FACTOR, LIMIT_EXTRA_MM = 2.0, 5.0        # distances are measured up to this much more than what is required
DISTANCES = ("clearance", "creepage")
NOT_62368 = "the tables of IEC 62368-1 are not implemented"


@dataclass
class _Volts:
    value: float = None
    source: str = "missing"
    why: str = ""


def _net_volts(ctx, a, b):
    """The largest difference the net voltages allow between the two sides, or None when one of a side has none."""
    ends = []
    for side in (a, b):
        values = [(ctx.v_max(n), ctx.v_min(n)) for n in side]
        if any(hi is None for hi, _lo in values):
            return None
        ends.append((max(hi for hi, _lo in values), min(lo for _hi, lo in values)))
    (a_hi, a_lo), (b_hi, b_lo) = ends
    return max(a_hi - b_lo, b_hi - a_lo)


def _working(ctx, barrier):
    """(r.m.s., peak) working voltages: declared, else from the net voltages; a value that cannot be known is None."""
    from_nets = _net_volts(ctx, barrier.a, barrier.b)
    declared = lambda key: _Volts(getattr(barrier, key), source_of(barrier, key), "cuprum.toml")
    rms = peak = _Volts()
    if barrier.working_v_peak is not None:
        peak = declared("working_v_peak")
    if barrier.working_v_rms is not None:
        rms = declared("working_v_rms")
    elif peak.value is not None:
        rms = _Volts(peak.value, peak.source, "the declared peak, taken as r.m.s.")
    elif from_nets is not None:
        rms = _Volts(from_nets, "inferred", "the difference of the net voltages, taken as DC")
    if peak.value is None and from_nets is not None and (rms.value is None or from_nets >= rms.value):
        peak = _Volts(from_nets, "inferred", "the difference of the net voltages, taken as DC")
    return rms, peak


class _Barrier:
    """One [barriers.NAME]: what it needs, what is missing, and the distances of the board."""

    def __init__(self, ctx, name, barrier):
        self.ctx, self.name, self.barrier = ctx, name, barrier
        self.insulation = ctx.declared.insulation
        self.missing, self.required, self.steps = {d: [] for d in DISTANCES}, {}, {}
        self.rms, self.peak = _working(ctx, barrier)
        self.impulse, self.impulse_how = None, ""
        self._requirements()

    @property
    def mains_v(self):
        """The mains whose temporary overvoltage the barrier sees, or None: no mains declared, or off_mains."""
        return None if self.barrier.off_mains else self.insulation.mains_v

    def _impulse(self):
        ins, barrier = self.insulation, self.barrier
        if barrier.transient_v is not None:
            self.impulse, self.impulse_how = barrier.transient_v, f"{fmt(barrier.transient_v)} V declared"
        elif ins.overvoltage_category is None or ins.mains_v is None:
            lacking = [k for k in ("overvoltage_category", "mains_v") if getattr(ins, k) is None]
            self.missing["clearance"].append(f"[insulation] {' and '.join(lacking)} (or transient_v of the barrier)")
        else:
            try:
                self.impulse, where = T.mains_impulse_v(ins.mains_v, ins.overvoltage_category)
                self.impulse_how = f"{self.impulse} V rated impulse of the equipment ({T.MAINS_TABLE}, {where})"
            except T.NotImplementedRange as e:
                self.missing["clearance"].append(f"not implemented: {e}")

    def _requirements(self):
        ins, barrier = self.insulation, self.barrier
        kind = barrier.insulation
        if kind is None or not barrier.a or not barrier.b:
            for d in DISTANCES:
                self.missing[d].append("insulation, a and b of the barrier")
            return
        absent = [n for n in (*barrier.a, *barrier.b) if self.ctx.net(n) is None]
        if absent:
            for d in DISTANCES:
                self.missing[d].append(f"nets that are not on the board ({', '.join(absent)})")
        self._impulse()
        for d, keys in (("clearance", ("pollution_degree", "altitude_m")), ("creepage", ("pollution_degree", "material_group"))):
            self.missing[d] += [f"[insulation] {k}" for k in keys if getattr(ins, k) is None]
        if self.peak.value is None:
            self.missing["clearance"].append("the peak working voltage (working_v_peak, or a voltage on every net)")
        if None not in (self.rms.value, self.peak.value) and self.peak.value < self.rms.value:
            self.missing["clearance"].append(f"a peak working voltage that is not below the r.m.s. one ({fmt(self.peak.value)} V "
                                             f"peak, {fmt(self.rms.value)} V r.m.s.)")
        if self.rms.value is None:
            self.missing["creepage"].append("the r.m.s. working voltage (working_v_rms, or a voltage on every net)")
        if not self.missing["clearance"]:
            try:
                self.required["clearance"], self.steps["clearance"] = T.clearance_mm(
                    kind, ins.pollution_degree, ins.altitude_m, self.impulse, self.peak.value, self.mains_v)
            except T.NotImplementedRange as e:
                self.missing["clearance"].append(f"not implemented: {e}")
        if not self.missing["creepage"]:
            try:
                self.required["creepage"], self.steps["creepage"] = T.required_creepage_mm(
                    kind, ins.pollution_degree, ins.material_group, self.rms.value, self.required.get("clearance"),
                    self.mains_v)
            except T.NotImplementedRange as e:
                self.missing["creepage"].append(f"not implemented: {e}")

    def provenance(self, distance):
        ctx, ins = self.ctx, self.insulation
        given = lambda k: ctx.prov(f"[insulation] {k} {getattr(ins, k)}", source_of(ins, k))
        out = [ctx.prov(step, "default") for step in self.steps.get(distance, ())]
        out.append(ctx.prov(f"{self.barrier.insulation} insulation of barrier {self.name}", source_of(self.barrier, "insulation")))
        out.append(given("pollution_degree"))
        if distance == "creepage":
            out += [given("material_group"), ctx.prov(f"working voltage {fmt(self.rms.value)} V r.m.s., {self.rms.why}", self.rms.source)]
            if self.mains_v is not None and self.barrier.insulation != "functional":
                out.append(given("mains_v"))
        else:
            out += [given("altitude_m"), ctx.prov(f"peak working voltage {fmt(self.peak.value)} V, {self.peak.why}", self.peak.source)]
            if self.barrier.transient_v is not None:
                out.append(ctx.prov(f"transient voltage {fmt(self.barrier.transient_v)} V", source_of(self.barrier, "transient_v")))
                if self.mains_v is not None:
                    out.append(given("mains_v"))
            else:
                out += [given("overvoltage_category"), given("mains_v")]
            if self.barrier.off_mains:
                out.append(ctx.prov("not connected to the mains: no temporary overvoltage", source_of(self.barrier, "off_mains")))
        return out


class _Faces:
    """The copper of the outer layers, the holes and the air of the board."""

    def __init__(self, ctx):
        board, names = ctx.board, ctx.stack.names
        self.ctx = ctx
        self.layers = [names[0], names[-1]] if len(names) > 1 else list(names)
        self.nets = {layer: board.copper_by_net(layer) for layer in self.layers}
        self.loose = {layer: board.copper("", layer) for layer in self.layers}
        holes = []
        for p in board.pads():
            if p.kind == "npth" and max(p.drill) > 0:
                # a round hole from its drill; an oval one from its mask opening, which carries its turn
                oval = abs(p.drill[0] - p.drill[1]) > 1e-6
                hole = unary_union(list(p.openings.values())) if oval and p.openings else Point(p.x, p.y).buffer(min(p.drill) / 2, 32)
                holes.append(hole)
        self.air = None if board.outline.is_empty else S.air_of(board.outline, holes)
        self.thickness = ctx.merged["board_stack"]["board_thickness_mm"]
        self.plated = [(v.x, v.y, v.net) for v in board.vias] + [(p.x, p.y, p.net) for p in board.pads() if p.plated_hole]
        self._walls = {}

    def wall(self, groove):
        if groove not in self._walls:
            self._walls[groove] = S.blocking(self.air, groove)
        return self._walls[groove]

    def sides(self, barrier):
        """(a, b, floating, barrels) as surface_path.shortest takes them."""
        a, b, floating = {}, {}, {}
        both = set(barrier.a) | set(barrier.b)
        for layer, copper in self.nets.items():
            for side, names in ((a, barrier.a), (b, barrier.b)):
                found = [copper[n] for n in names if n in copper]
                if found:
                    side[layer] = unary_union(found)
            floating[layer] = [(g, name) for name, geom in [*copper.items(), ("", self.loose[layer])] if name not in both
                               for g in S.polygons(geom)]
        return a, b, floating, [(x, y) for x, y, net in self.plated if net not in both]

    def net_at(self, x, y, layer, names):
        near = [(self.nets[layer][n].distance(Point(x, y)), n) for n in names if n in self.nets[layer]]
        return min(near)[1] if near else None


def _measure(ctx, faces, b, distance):
    """(mm or None when it is beyond what is measured, Path or None, how far it was measured)."""
    need = b.required[distance]
    limit = max(need * LIMIT_FACTOR, need + LIMIT_EXTRA_MM)
    a, other, floating, barrels = faces.sides(b.barrier)
    wall = None
    if distance == "creepage":
        wall = faces.wall(T.groove_mm(b.insulation.pollution_degree, b.required.get("clearance")))
    path = S.shortest(a, other, floating, faces.air, wall, faces.thickness, limit, barrels, ctx.stop)
    return (path.length if path else None), path, limit


def _finding(faces, b, distance, value, path, limit):
    ctx, need = b.ctx, b.required[distance]
    what = f"{b.name} ({b.barrier.insulation}): {distance}"
    data = {"barrier": b.name, "distance_mm": value, "required_mm": need}
    basis = "; ".join(b.steps[distance])
    if path is None:
        return Finding("info", f"{what} is more than {fmt(limit, 3)} mm, {fmt(need, 3)} mm needed ({basis})",
                       {"refs": []}, b.provenance(distance), {"rule_id": f"insulation.{distance}", **data})
    start, end = path.hops[0], path.hops[-1]
    ends = [faces.net_at(*start[0], start[2], b.barrier.a), faces.net_at(*end[1], end[2], b.barrier.b)]
    x, y, layer = path.middle
    bad = value < need - TOLERANCE_MM
    text = (f"{what} from {ends[0]} to {ends[1]} is {fmt(value, 3)} mm and {fmt(need, 3)} mm are needed ({basis})")
    floating = sorted(f or "loose copper" for f in path.floating)
    if floating:
        text += f"; the path crosses {', '.join(floating)}, in neither side: a floating conductive part, it adds nothing"
    if len({face for _p, _q, face in path.hops}) > 1:
        text += f"; it goes over an edge of the board, {fmt(faces.thickness, 3)} mm thick"
    data |= {"rule_id": f"insulation.{distance}", "floating": floating,
             "path": [{"from": [round(v, 3) for v in p], "to": [round(v, 3) for v in q], "layer": face}
                      for p, q, face in path.hops]}
    return Finding("error" if bad else "info", text,
                   {"x": round(x, 3), "y": round(y, 3), "layer": layer, "net": ends[0], "refs": []}, b.provenance(distance), data)


def _solid(ctx, b):
    """A warning when the two sides come within the required distance through the board material, which is not checked."""
    need = max(b.required.values(), default=None)
    if need is None:
        return None
    names = ctx.stack.names
    copper = [[(layer, ctx.board.copper(n, layer)) for n in side for layer in names] for side in (b.barrier.a, b.barrier.b)]
    a, other = ([(layer, g) for layer, g in side if not g.is_empty] for side in copper)
    if not a or not other:
        return None
    tree = STRtree([g for _layer, g in other])
    best = None
    for layer, g in a:
        for k in tree.query(g, predicate="dwithin", distance=need):
            second, h = other[k]
            if layer == second and ctx.is_outer(layer):
                continue                        # on a face: that is creepage and clearance
            d = g.distance(h)
            if best is None or d < best[0]:
                best = d, layer, second, g, h
    if best is None:
        return None
    d, layer, second, g, h = best
    point = g.intersection(h).representative_point() if d == 0 else g.centroid
    where = f"in {layer}" if layer == second else f"in {layer} and {second}"
    return Finding("warning", f"{b.name}: copper of the two sides {where} is {fmt(d, 3)} mm apart seen from above, with only "
                   "board material between them: the insulation through solid material (inner layers, thickness of the board) "
                   "is not checked", {"x": round(point.x, 3), "y": round(point.y, 3), "layer": layer, "refs": []},
                   [ctx.prov(f"barrier {b.name}", source_of(b.barrier, "a"))], {"rule_id": "insulation.solid", "barrier": b.name})


def _check_barrier(ctx, faces, b):
    """(row, findings) of one barrier."""
    findings, row = [], {"barrier": b.name, "insulation": b.barrier.insulation, "rms_v": b.rms.value, "peak_v": b.peak.value}
    where = {"refs": []}
    for distance in DISTANCES:
        if b.missing[distance]:
            findings.append(Finding("warning", f"{b.name}: {distance} is not evaluated, missing {'; '.join(b.missing[distance])}",
                                    where, [], {"rule_id": "insulation.not_evaluated", "barrier": b.name}))
    if ctx.board.outline.is_empty and b.required:
        findings.append(Finding("warning", f"{b.name}: the board has no outline: nothing is measured", where, [],
                                {"rule_id": "insulation.not_evaluated", "barrier": b.name}))
        b.required = {}
    empty = [side for side, names in (("a", b.barrier.a), ("b", b.barrier.b))
             if not any(n in copper for copper in faces.nets.values() for n in names or ())]
    if empty and b.required:
        findings.append(Finding("warning", f"{b.name}: no copper of side {' and '.join(empty)} on the outer layers: nothing "
                                "is measured", where, [], {"rule_id": "insulation.not_evaluated", "barrier": b.name}))
        b.required = {}
    for distance in DISTANCES:
        need = b.required.get(distance)
        row[f"required_{distance}_mm"] = need
        row[f"{distance}_mm"] = None
        if need is None:
            continue
        ctx.progress(f"Barrier {b.name}: {distance}")
        value, path, limit = _measure(ctx, faces, b, distance)
        row[f"{distance}_mm"] = value
        findings.append(_finding(faces, b, distance, value, path, limit))
    if b.required and not ctx.board.outline_closed:
        findings.append(Finding("warning", f"{b.name}: the board outline does not close, so the rectangle around it is used: "
                                "slots and cutouts may be lost and distances between faces may be overstated", where, [],
                                {"rule_id": "insulation.outline", "barrier": b.name}))
    solid = _solid(ctx, b)
    if solid:
        findings.append(solid)
    pd, group = b.insulation.pollution_degree, b.insulation.material_group
    if pd == 3 and group == "IIIb" and b.rms.value and b.rms.value > 630:
        findings.append(Finding("warning", f"{b.name}: material group IIIb is not recommended in pollution degree 3 above 630 V "
                                f"({T.CREEPAGE_TABLE}, footnote)", where, [], {"rule_id": "insulation.material", "barrier": b.name}))
    return row, findings


def _creepage(ctx):
    barriers = ctx.declared.barriers
    if not barriers:
        return Result("info", "no isolation barrier declared ([barriers.NAME] in cuprum.toml): creepage and clearance have "
                      "nothing to check", data={"rows": []})
    faces = _Faces(ctx)
    findings, rows = [], []
    for name, barrier in barriers.items():
        ctx.stop()
        row, found = _check_barrier(ctx, faces, _Barrier(ctx, name, barrier))
        rows.append(row)
        findings += found
    order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: order[f.severity])
    short = sum(1 for f in findings if f.severity == "error")
    open_ = len({f.data["barrier"] for f in findings if f.severity == "warning"})
    summary = f"{len(rows)} isolation barrier{'' if len(rows) == 1 else 's'} by {T.STANDARD}; "
    summary += f"{short} distance{'' if short == 1 else 's'} too short" if short else "no measured distance too short"
    if open_:
        summary += f"; {open_} with something not checked"
    return Result(worst_status(findings), f"{summary}; {NOT_62368}", findings, [], {"rows": rows})


register(Check("voltage.creepage", "Voltage", "Creepage and clearance (IEC 60664-1)", [], _creepage,
               inputs=("board", "settings.stackup", "settings.nets", "settings.insulation")))
