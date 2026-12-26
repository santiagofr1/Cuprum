"""Stubs and differential pairs of the covered nets (signals.py), from a graph of the tracks of each net.

A track that ends in nothing is reported by kicad-cli DRC: here only when the DRC did not run or did not say it."""
import heapq
import math
import re
import statistics
import subprocess

from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import unary_union
from shapely.strtree import STRtree

from . import Finding, Result, fmt
from .signals import NONE_TEXT, covered, covered_text, kind_prov, pairs

ON_TRACK_MM = 0.002     # a point this close to the middle of a track joins it there
DRC_NEAR_MM = 0.05
TEST_POINT = re.compile(r"TestPoint", re.I)
STEP_MM = 0.25          # pairs are compared this often
COUPLED_MM = 1.0        # edges farther apart than this are not running as a pair
GAP_TOL_MM = 0.2        # wider than the usual gap of the pair by more than this is uncoupled


def _key(layer, x, y):
    return layer, round(x, 3), round(y, 3)


class NetTracks:
    """The tracks of one net as a graph: nodes are (layer, x, y), edges carry millimetres. A track is split where
    another one of its net and layer, or a via, meets its middle; vias and pads join what ends inside them."""

    def __init__(self, board, net):
        self.tracks = [t for t in board.tracks if t.net == net]
        self.vias = [v for v in board.vias if v.net == net]
        self.pads = [p for p in board.pads() if p.net == net]
        self.edges = {}             # node -> {other node: mm}
        self.half = {}              # end of a track -> half the width of the widest one: how far its round end reaches
        for t in self.tracks:
            for x, y in (t.start, t.end):
                node = _key(t.layer, x, y)
                self.half[node] = max(t.width / 2, self.half.get(node, 0.0))
        cuts = {}
        for t in self.tracks:
            for x, y in (t.start, t.end):
                cuts.setdefault(t.layer, []).append(Point(x, y))
        for v in self.vias:
            for layer in v.layers:
                cuts.setdefault(layer, []).append(Point(v.x, v.y))
        trees = {layer: STRtree(points) for layer, points in cuts.items()}
        for t in self.tracks:
            line = LineString(t.points)
            points, tree = cuts[t.layer], trees[t.layer]
            found = tree.query(line, predicate="dwithin", distance=ON_TRACK_MM)
            marks = [(0.0, _key(t.layer, *t.start)), (line.length, _key(t.layer, *t.end))]
            for i in found:
                along = line.project(points[i])
                if ON_TRACK_MM < along < line.length - ON_TRACK_MM:
                    marks.append((along, _key(t.layer, points[i].x, points[i].y)))
            marks.sort()
            for (s0, a), (s1, b) in zip(marks, marks[1:]):
                self._link(a, b, s1 - s0)
        nodes = list(self.edges)
        self.pad_nodes, self.via_nodes = {}, {}
        for v in self.vias:
            here = [n for n in nodes if n[0] in v.layers and math.dist(n[1:], (v.x, v.y)) <= v.diameter[n[0]] / 2 + self.half.get(n, 0.0)]
            self._join(("via", v.x, v.y), here, (v.x, v.y))
            for n in here:
                self.via_nodes.setdefault(n, []).append(v)
        for i, p in enumerate(self.pads):
            here = [n for n in nodes if n[0] in p.shapes and p.shapes[n[0]].dwithin(Point(n[1], n[2]), self.half.get(n, 0.0))]
            self.pad_nodes[i] = here
            self._join(("pad", i), here, (p.x, p.y))

    def _link(self, a, b, length):
        if a == b:
            return
        for p, q in ((a, b), (b, a)):
            row = self.edges.setdefault(p, {})
            row[q] = min(length, row.get(q, math.inf))

    def _join(self, hub, nodes, at):
        for n in nodes:
            self._link(hub, n, math.dist(n[1:], at))

    def _beside(self, layer, path):
        """The tracks of a layer that are not of the branch `path` (its last node is where it joins the rest)."""
        own = set(path[:-1])
        return [t for t in self.tracks if t.layer == layer and not {_key(layer, *t.start), _key(layer, *t.end)} & own]

    def runs_into(self, node, path):
        """Whether the round end of the track at `node` overlaps another track of the net, one that is not of `path`."""
        point = Point(node[1], node[2])
        return any(LineString(t.points).dwithin(point, self.half.get(node, 0.0) + t.width / 2)
                   for t in self._beside(node[0], path))

    def leads_on(self, via, node, path, pours):
        """Whether the via at the end `node` of the branch `path` connects it to anything else: a track, a pour or a pad
        that its copper overlaps."""
        centre = Point(via.x, via.y)
        for layer in via.layers:
            reach = via.diameter[layer] / 2
            if layer in pours and pours[layer].intersects(centre):
                return True
            if any(layer in p.shapes and p.shapes[layer].dwithin(centre, reach) for p in self.pads):
                return True
            if any(LineString(t.points).dwithin(centre, reach + t.width / 2) for t in self._beside(layer, path)):
                return True
        return False

    def track_degree(self, node):
        """How many pieces of track meet at a node (the hubs of pads and vias are not tracks)."""
        return sum(1 for other in self.edges[node] if other[0] not in ("via", "pad"))

    def walk(self, start, pads):
        """From the node `start` along the only way, up to a junction, a pad or a via with more than one way out:
        ([nodes], mm, whether it met a junction)."""
        path, length, before, node = [start], 0.0, None, start
        while True:
            ways = [(o, d) for o, d in self.edges[node].items() if o != before and o not in path]
            if len(ways) > 1 and before is not None:
                return path, length, True
            if not ways:
                return path, length, False
            (other, d), before = ways[0], node
            length, node = length + d, other
            if other in pads:
                return path, length, False
            path.append(other)

    def longest(self):
        """Millimetres between the two pads farthest apart, along the copper and inside their packages (pad-to-die), or None
        when no two are joined by tracks."""
        ends = [("pad", i) for i, nodes in self.pad_nodes.items() if nodes]
        best = None
        for i, start in enumerate(ends):
            dist = {start: 0.0}
            queue = [(0.0, 0, start)]
            count = 0
            while queue:
                d, _n, node = heapq.heappop(queue)
                if d > dist[node]:
                    continue
                for other, step in self.edges.get(node, {}).items():
                    if d + step < dist.get(other, math.inf):
                        dist[other] = d + step
                        count += 1
                        heapq.heappush(queue, (d + step, count, other))
            die = self.pads[start[1]].die_mm
            found = [dist[e] + die + self.pads[e[1]].die_mm for e in ends[i + 1:] if e in dist]
            best = max(found + ([best] if best is not None else []), default=None)
        return best


def _is_test_point(board, ref):
    fp = board.footprint(ref)
    return bool(re.match(r"TP\d", ref) or (fp and TEST_POINT.search(fp.fpid)))


def dead_ends(ctx, graph):
    """[(node, path, mm)] of the branches of track that end on no pad, pour, or via that goes anywhere."""
    zones = {}
    for z in ctx.board.zones:
        for layer, shape in z.filled.items():
            zones.setdefault((z.net, layer), []).append(shape)
    net = graph.tracks[0].net if graph.tracks else None
    pours = {layer: unary_union(v) for (name, layer), v in zones.items() if name == net}
    hubs = {n for n in graph.edges if n[0] == "pad"}
    on_pad = {n for nodes in graph.pad_nodes.values() for n in nodes}
    out = []
    for node in sorted(n for n in graph.edges if n[0] not in ("via", "pad")):
        if graph.track_degree(node) != 1 or node in on_pad:
            continue
        layer, x, y = node
        if layer in pours and pours[layer].dwithin(Point(x, y), graph.half.get(node, 0.0)):
            continue
        path, length, _junction = graph.walk(node, hubs)
        if graph.runs_into(node, path) or any(graph.leads_on(v, node, path, pours) for v in graph.via_nodes.get(node, ())):
            continue                # the copper touches there, whatever the middle lines do
        out.append((node, path, length))
    return out


def test_point_branches(ctx, graph):
    """[(pad, mm)] of the branches that leave a route only to reach a test point."""
    hubs = {n for n in graph.edges if n[0] == "pad"}
    out = []
    for i, pad in enumerate(graph.pads):
        if not graph.pad_nodes.get(i) or not _is_test_point(ctx.board, pad.ref):
            continue
        _path, length, junction = graph.walk(("pad", i), hubs - {("pad", i)})
        if junction:
            out.append((pad, length))
    return out


def _drc_dangling(ctx):
    """[(x, y)] of the dangling tracks and vias the DRC of KiCad reported; empty when it cannot run."""
    ctx.note("drc")
    if not (ctx.has("kicad_files") and ctx.has("kicad_cli")):
        return []
    try:
        report = ctx.artifact("drc")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return []                   # the DRC check reports the failure
    return [(it["pos"]["x"], it["pos"]["y"]) for v in report.get("violations", [])
            if v.get("type") in ("track_dangling", "via_dangling") for it in v.get("items", []) if it.get("pos")]


def stubs(ctx):
    nets = {n: why for n, why in covered(ctx).items() if why != "switching node" and ctx.judges_net(n)}
    if not nets:
        return Result("info", NONE_TEXT)
    least = ctx.env("stub_mm")
    found = {}                      # net -> [(mm, x, y, layer, kind, points)]
    for net in nets:
        ctx.progress(f"Stubs of {net}")
        graph = NetTracks(ctx.board, net)
        for node, path, length in dead_ends(ctx, graph):
            if length > least:
                points = [(n[1], n[2]) for n in path if n[0] not in ("via", "pad")]
                found.setdefault(net, []).append((length, node[1], node[2], node[0], "a track that ends in nothing", points))
        for pad, length in test_point_branches(ctx, graph):
            if length > least:
                found.setdefault(net, []).append((length, pad.x, pad.y, pad.layers[0], f"a branch to test point {pad.ref}", None))
    said = _drc_dangling(ctx) if any(h[5] for hits in found.values() for h in hits) else []
    findings, total, by_drc = [], 0, 0
    for net, hits in sorted(found.items()):
        new = [h for h in hits if not (h[5] and any(math.dist(p, s) <= DRC_NEAR_MM for p in h[5] for s in said))]
        by_drc += len(hits) - len(new)
        if not new:
            continue
        length, x, y, layer, kind, _points = max(new, key=lambda h: (h[0], h[1], h[2]))
        total += len(new)
        many = f"{len(new)} stubs, the longest " if len(new) > 1 else "stub of "
        text = (f"{net}: {many}{fmt(length, 3)} mm ({kind}) at ({fmt(x, 4)}, {fmt(y, 4)}); over {fmt(least)} mm it reflects "
                "and radiates. Remove it or move the point onto the route")
        findings.append(Finding("warning", text, {"x": round(x, 3), "y": round(y, 3), "layer": layer, "net": net},
                                [kind_prov(ctx, net), ctx.env_prov("stub_mm", "longest stub, mm:")],
                                {"rule_id": "stub", "nets": [net], "places": len(new), "length_mm": length, "max_mm": least,
                                 "at": [[round(h[1], 3), round(h[2], 3)] for h in new[:20]]}))
    text = f"{len(nets)} nets checked: {covered_text(nets)}"
    extra = f"; {by_drc} dangling end(s) left to the DRC check, which reports them" if by_drc else ""
    summary = (f"{total} stub(s) longer than {fmt(least)} mm; {text}" if findings
               else f"no stub longer than {fmt(least)} mm besides what DRC reports; {text}")
    return Result("warn" if findings else "pass", summary + extra, findings, [], {"stubs": total, "in_drc": by_drc, "nets": nets})


# ---- differential pairs ----
def _spacing(a, b):
    """[(mm along, x, y, layer, gap between the edges or None without the partner on the layer)] of one net of a pair
    against the other, every STEP_MM."""
    other = {}
    for t in b.tracks:
        other.setdefault(t.layer, []).append(t)
    near = {}
    for layer, tracks in other.items():
        lines = [LineString(t.points) for t in tracks]
        near[layer] = (lines, [t.width for t in tracks], STRtree(lines))
    out = []
    for t in a.tracks:
        line = LineString(t.points)
        n = max(round(line.length / STEP_MM), 1)
        for k in range(n):
            p = line.interpolate((k + 0.5) / n, normalized=True)
            gap = None
            if t.layer in near:
                lines, widths, tree = near[t.layer]
                i = tree.nearest(p)
                gap = lines[i].distance(p) - (t.width + widths[i]) / 2
            out.append((line.length / n, p.x, p.y, t.layer, gap))
    return out


def pair_shape(board, a, b):
    """{lengths, mismatch, gap, uncoupled, at} of the pair of nets `a`, `b`; None when one of them has no tracks."""
    graphs = [NetTracks(board, n) for n in (a, b)]
    if not all(g.tracks for g in graphs):
        return None
    lengths = []
    for g in graphs:
        length = g.longest()
        lengths.append(length if length is not None else sum(t.length for t in g.tracks))
    sides = [_spacing(graphs[0], graphs[1]), _spacing(graphs[1], graphs[0])]
    coupled = [s[4] for side in sides for s in side if s[4] is not None and s[4] <= COUPLED_MM]
    gap = statistics.median(coupled) if coupled else None
    loose = [[s for s in side if gap is None or s[4] is None or s[4] > gap + GAP_TOL_MM] for side in sides]
    uncoupled, worst = max(((sum(s[0] for s in side), side) for side in loose), key=lambda x: x[0])
    at = None
    if worst:
        s = max(worst, key=lambda s: (math.inf if s[4] is None else s[4], s[1], s[2]))
        at = (round(s[1], 3), round(s[2], 3), s[3])
    return {"lengths": lengths, "mismatch": abs(lengths[0] - lengths[1]), "gap": gap, "uncoupled": uncoupled, "at": at}


def differential_pairs(ctx):
    found, left = pairs(ctx)
    found = [(a, b, how) for a, b, how in found if ctx.judges_net(a, b)]
    left = [(a, b, why) for a, b, why in left if ctx.judges_net(a, b)]
    out_text = "; ".join(f"{a} / {b} left out ({why})" for a, b, why in left)
    if not found:
        return Result("info", "no differential pair: nets named _P/_N, _DP/_DM or +/-, or declared with `pair` in cuprum.toml"
                      + (f"; {out_text}" if out_text else ""), data={"pairs": [], "left_out": [list(x) for x in left]})
    mismatch, loose = ctx.env("pair_mismatch_mm"), ctx.env("pair_uncoupled_mm")
    findings, rows = [], []
    for a, b, how in found:
        ctx.progress(f"Differential pair {a} / {b}")
        shape = pair_shape(ctx.board, a, b)
        if shape is None:
            continue
        rows.append({"a": a, "b": b, "how": how, "length_a_mm": shape["lengths"][0], "length_b_mm": shape["lengths"][1],
                     "mismatch_mm": shape["mismatch"], "gap_mm": shape["gap"], "uncoupled_mm": shape["uncoupled"]})
        base = [ctx.prov(f"{a} and {b}: {how}", "declared" if how == "declared pair" else "inferred"), kind_prov(ctx, a)]
        net = a if shape["lengths"][0] < shape["lengths"][1] else b
        at = shape["at"]
        where = {"net": net} | ({"x": at[0], "y": at[1], "layer": at[2]} if at else {})
        if shape["mismatch"] > mismatch:
            longer, shorter = sorted(zip(shape["lengths"], (a, b)), reverse=True)
            text = (f"{a} / {b}: the lengths differ by {fmt(shape['mismatch'], 3)} mm ({longer[1]} {fmt(longer[0], 4)} mm, "
                    f"{shorter[1]} {fmt(shorter[0], 4)} mm; limit {fmt(mismatch)} mm). Lengthen {shorter[1]}")
            findings.append(Finding("warning", text, where, base + [ctx.env_prov("pair_mismatch_mm", "length mismatch, mm:")],
                                    {"rule_id": "pair_length", "nets": [a, b], "mismatch_mm": shape["mismatch"],
                                     "max_mm": mismatch}))
        if shape["uncoupled"] > loose:
            usual = (f"wider than its usual {fmt(shape['gap'], 2)} mm gap or on different layers" if shape["gap"] is not None
                     else f"never within {fmt(COUPLED_MM)} mm of each other")
            text = (f"{a} / {b}: {fmt(shape['uncoupled'], 3)} mm of the pair runs uncoupled, {usual} (limit {fmt(loose)} mm)"
                    + (f", worst at ({fmt(at[0], 4)}, {fmt(at[1], 4)})" if at else ""))
            findings.append(Finding("warning", text, where, base + [ctx.env_prov("pair_uncoupled_mm", "uncoupled length, mm:")],
                                    {"rule_id": "pair_spacing", "nets": [a, b], "uncoupled_mm": shape["uncoupled"],
                                     "max_mm": loose}))
    names = ", ".join(f"{r['a']} / {r['b']} ({r['how']})" for r in rows)
    summary = f"{len(rows)} differential pair(s) checked: {names or 'none routed'}"
    if findings:
        summary = f"{len(findings)} asymmetries in " + summary
    if out_text:
        summary += f"; {out_text}"
    return Result("warn" if findings else "pass", summary, findings, [], {"pairs": rows, "left_out": [list(x) for x in left]})
