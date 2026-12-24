"""Shortest path between two sets of copper over a board: along its surface (creepage) or through the air (clearance).

The faces are the two outer layers. On a face a path is straight but for the corners of the slots it has to go around, so it
is a shortest path over the visibility graph of the copper shapes and those corners. Copper of neither set is a floating
conductive part: crossing it adds nothing to the distance (IEC 60664-1, example 11 of the measurement rules). A path changes
face over the board edge or the wall of a slot, where it adds the board thickness, at points sampled every EDGE_STEP mm
(which can only make it longer, by microns).

Slots narrower than the groove width of the standard are bridged for the creepage: `blocking` leaves them out. The air
passes through a slot of any width.
"""
import heapq
from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry import LineString, Point, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.strtree import STRtree

EDGE_STEP = 0.25        # mm between the points of an edge where a path may change face
PIECE = 0.5             # mm, the longest piece of a copper outline looked at when a wall hides the closest points
BATCH = 256             # candidate lines tested for walls at a time
TOUCH = 1e-6            # a path may run along the wall of a slot, not through it
MARGIN = 20.0           # air around the board


def polygons(geom):
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


def air_of(outline, holes=()):
    """Everything around and through the board that is not board: outside its outline, its cutouts and `holes`."""
    x0, y0, x1, y1 = outline.bounds
    air = box(x0 - MARGIN, y0 - MARGIN, x1 + MARGIN, y1 + MARGIN).difference(outline)
    return unary_union([air, *holes]) if holes else air


def blocking(air, groove):
    """The air a creepage path has to go around: without the parts narrower than `groove` (equal is kept)."""
    r = max(groove / 2 - 1e-4, 0)
    return air.buffer(-r, join_style="mitre").buffer(r, join_style="mitre").intersection(air)


def _corners(area):
    """Vertices a shortest path around `area` can turn at: its convex corners."""
    out = []
    for p in polygons(area):
        p = orient(p, 1.0)                  # the area is on the left of every ring
        for ring in (p.exterior, *p.interiors):
            c = np.asarray(ring.coords)[:-1]
            if len(c) < 3:
                continue
            a, b = c - np.roll(c, 1, axis=0), np.roll(c, -1, axis=0) - c
            out.extend(map(tuple, c[a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0] > 1e-12]))
    return out


def _edge_points(air):
    out = set()
    for ring in shapely.get_parts(air.boundary):
        out.update((round(x, 6), round(y, 6)) for x, y in shapely.segmentize(ring, EDGE_STEP).coords)
    return sorted(out)


@dataclass
class Path:
    length: float
    hops: list              # [((x, y), (x, y), face)] straight pieces in order; a change of face has equal ends
    floating: set           # tags of the floating parts it crosses

    @property
    def middle(self):
        """(x, y, face) halfway along the path."""
        left = sum(np.hypot(q[0] - p[0], q[1] - p[1]) for p, q, _f in self.hops) / 2
        for p, q, face in self.hops:
            d = float(np.hypot(q[0] - p[0], q[1] - p[1]))
            if d >= left and d > 0:
                t = left / d
                return p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t, face
            left -= d
        p, _q, face = self.hops[0]
        return p[0], p[1], face


class _Graph:
    def __init__(self, wall):
        self.wall = None
        if wall is not None and not wall.is_empty:
            self.wall = wall.buffer(-TOUCH, join_style="mitre")
            shapely.prepare(self.wall)
        self.geom, self.face, self.kind, self.tag = [], [], [], []
        self.jumps = {}             # node -> [(node, cost)]: changes of face
        self._segments = {}

    def add(self, geom, face, kind, tag=None):
        self.geom.append(geom)
        self.face.append(face)
        self.kind.append(kind)          # a | b | float | corner | edge
        self.tag.append(tag)
        return len(self.geom) - 1

    def jump(self, i, j, cost):
        self.jumps.setdefault(i, []).append((j, cost))
        self.jumps.setdefault(j, []).append((i, cost))

    def segments(self, i):
        if i not in self._segments:
            g = self.geom[i]
            parts = []
            for ring in shapely.get_parts(g.boundary):
                c = np.asarray(shapely.segmentize(ring, PIECE).coords)
                parts.extend(LineString(c[k:k + 2]) for k in range(len(c) - 1))
            self._segments[i] = np.array(parts or [g], dtype=object)
        return self._segments[i]

    def seen(self, lines):
        if self.wall is None:
            return np.ones(len(lines), dtype=bool)
        return ~shapely.intersects(self.wall, lines) | (shapely.length(lines) < 1e-9)

    def _around(self, i, j, point, limit):
        """(line, length) of the shortest clear line between the pieces of the outlines of two nodes, or None."""
        one = np.array([self.geom[i]], dtype=object) if point[0] else self.segments(i)
        two = np.array([self.geom[j]], dtype=object) if point[1] else self.segments(j)
        first, second = STRtree(two).query(one, predicate="dwithin", distance=limit)
        order = np.argsort(shapely.distance(one[first], two[second]), kind="stable")
        for k in range(0, len(order), BATCH):
            pick = order[k:k + BATCH]
            lines = shapely.shortest_line(one[first[pick]], two[second[pick]])
            ok = np.nonzero(self.seen(lines))[0]
            if len(ok):
                return lines[ok[0]], shapely.length(lines[ok[0]])
        return None

    def links(self, i, others, limit):
        """(node, length, (p, q)) of the shortest straight and clear way from node i to each of `others` within `limit`."""
        if not len(others):
            return
        lines = shapely.shortest_line(self.geom[i], np.array([self.geom[j] for j in others], dtype=object))
        lengths = shapely.length(lines)
        near = lengths <= limit
        clear = np.zeros(len(others), dtype=bool)
        clear[near] = self.seen(lines[near])
        for k in np.nonzero(near)[0]:
            j, line, length = others[k], lines[k], lengths[k]
            if not clear[k]:
                # a wall hides the closest points: the shortest clear way may leave from another side of the copper
                point = self.kind[i] in ("corner", "edge"), self.kind[j] in ("corner", "edge")
                if all(point):
                    continue
                found = self._around(i, j, point, limit)
                if found is None:
                    continue
                line, length = found
            c = line.coords
            yield j, float(length), ((float(c[0][0]), float(c[0][1])), (float(c[-1][0]), float(c[-1][1])))


def shortest(a, b, floating, air, wall, thickness, limit, barrels=(), stop=lambda: None):
    """The shortest Path from copper `a` to copper `b`, or None when there is none up to `limit` mm.

    a, b: {face: geometry}. floating: {face: [(geometry, tag)]}. air: from air_of. wall: what a path cannot cross
    (`blocking`), None for a path through the air. barrels: [(x, y)] of the plated holes of floating copper, which join its
    two faces. `stop` is called between steps and may raise."""
    graph = _Graph(wall)
    faces = sorted(set(a) | set(b) | set(floating))
    for kind, side in (("a", a), ("b", b)):
        for face, geom in side.items():
            for p in polygons(geom):
                graph.add(p, face, kind)
    used = {f for f in faces if f in a or f in b}
    crossing = len(used) > 1
    parts = {face: [(graph.add(g, face, "float", tag), g) for g, tag in floating.get(face, ())] for face in faces}
    if crossing and len(faces) == 2:
        for x, y in barrels:
            hit = [next((i for i, g in parts[face] if g.intersects(Point(x, y))), None) for face in faces]
            if None not in hit:
                graph.jump(*hit, 0.0)
    if wall is not None:
        corners = _corners(wall)
        for face in faces:
            for c in corners:
                graph.add(Point(c), face, "corner")
    if crossing:
        points = [Point(p) for p in _edge_points(air)]
        ends = [unary_union(list(side.values())) for side in (a, b)]
        near = np.ones(len(points), dtype=bool)
        if not any(floating.values()):
            near = sum(shapely.distance(np.array(points, dtype=object), e) for e in ends) + thickness <= limit
        for p, ok in zip(points, near):
            if ok:
                graph.jump(graph.add(p, faces[0], "edge"), graph.add(p, faces[1], "edge"), thickness)

    trees = {}
    for face in faces:
        ids = [i for i in range(len(graph.geom)) if graph.face[i] == face]
        trees[face] = (np.array(ids), STRtree([graph.geom[i] for i in ids]))

    best = {i: 0.0 for i in range(len(graph.geom)) if graph.kind[i] == "a"}
    came, done = {}, set()
    queue = [(0.0, i) for i in best]
    heapq.heapify(queue)
    while queue:
        stop()
        d, i = heapq.heappop(queue)
        if i in done:
            continue
        done.add(i)
        if graph.kind[i] == "b":
            return _trace(graph, came, i, d)
        ids, tree = trees[graph.face[i]]
        found = ids[tree.query(graph.geom[i], predicate="dwithin", distance=limit - d)]
        others = [int(j) for j in found if j != i and j not in done and graph.kind[j] != "a"
                  and not (graph.kind[i] == "edge" and graph.kind[j] == "edge")]
        steps = [(j, length, ends) for j, length, ends in graph.links(i, others, limit - d)]
        at = graph.geom[i]
        steps += [(j, cost, None) for j, cost in graph.jumps.get(i, ()) if j not in done and d + cost <= limit]
        for j, length, ends in steps:
            if d + length < best.get(j, np.inf) - 1e-9:
                best[j] = d + length
                came[j] = (i, ends or ((at.representative_point().x, at.representative_point().y),) * 2)
                heapq.heappush(queue, (d + length, j))
    return None


def _trace(graph, came, last, length):
    hops, floating, i = [], set(), last
    while i in came:
        j, (p, q) = came[i]
        hops.append((p, q, graph.face[i]))
        if graph.kind[j] == "float":
            floating.add(graph.tag[j])
        i = j
    return Path(length, hops[::-1], floating)
