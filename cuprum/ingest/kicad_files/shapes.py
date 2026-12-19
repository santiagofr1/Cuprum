"""Polygons of what a board file describes: pads, drawings, outlines. Millimetres, y down, angles in degrees as KiCad writes them."""
import math

from shapely import affinity
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import unary_union

from ...model.board import arc_points
from .sexpr import atom, child, number, point

MAX_ERROR = 0.001                       # mm between a curve and the polygon drawn inside it
MAX_QUADS = 64
JOIN = 0.011                            # ends of outline pieces this close are one corner (KiCad's own tolerance is 0.01)


def _quads(radius):
    """Segments per quarter of a circle for MAX_ERROR."""
    if radius <= 2 * MAX_ERROR:
        return 2
    return max(2, min(MAX_QUADS, math.ceil(math.pi / 4 / math.acos(1 - MAX_ERROR / radius))))


def grow(shape, by):
    return shape if not by else shape.buffer(by, _quads(abs(by)))


def disc(x, y, radius):
    return Point(x, y).buffer(radius, _quads(radius)) if radius > 0 else Polygon()


def stroke(points, width):
    """A line drawn with a round pen."""
    if len(set(points)) == 1:
        return disc(*points[0], width / 2)
    return LineString(points).buffer(width / 2, _quads(width / 2)) if width > 0 else Polygon()


def placed(shape, at, angle):
    """Turned `angle` counterclockwise as seen on the board (y down) and moved to `at`."""
    if angle % 360:
        shape = affinity.rotate(shape, -angle, origin=(0, 0))
    return affinity.translate(shape, *at) if at != (0, 0) else shape


def turned(p, angle):
    if not angle % 360:
        return p
    a = math.radians(angle)
    return (p[0] * math.cos(a) + p[1] * math.sin(a), -p[0] * math.sin(a) + p[1] * math.cos(a))


# ---- point lists ----
def points_of(node):
    """Points of a (pts (xy x y) (arc (start) (mid) (end)) ...) child."""
    out = []
    for p in (child(node, "pts") or [])[1:]:
        if p[0] == "xy":
            out.append((float(p[1]), float(p[2])))
        elif p[0] == "arc":
            out += arc_points(point(p, "start"), point(p, "mid"), point(p, "end"))
    return out


def polygon(points):
    """Polygon of one closed line; KiCad joins holes to the outside with a slit, which buffer(0) opens again."""
    return Polygon(points).buffer(0) if len(set(points)) >= 3 else Polygon()


def _bezier(p):
    n = 64
    at = lambda t, i: ((1 - t) ** 3 * p[0][i] + 3 * (1 - t) ** 2 * t * p[1][i] + 3 * (1 - t) * t * t * p[2][i] + t ** 3 * p[3][i])
    return [(at(k / n, 0), at(k / n, 1)) for k in range(n + 1)]


# ---- drawings (gr_*, fp_* and the primitives of custom pads) ----
def _kind(node):
    return node[0].split("_", 1)[1]


def _width(node):
    s = child(node, "stroke")
    return number(s if s else node, "width", 0.0)


def line_of(node):
    """(points, closed) of the line a drawing follows; None when it is not a shape."""
    kind = _kind(node)
    if kind == "line":
        return [point(node, "start"), point(node, "end")], False
    if kind == "arc":
        return arc_points(point(node, "start"), point(node, "mid"), point(node, "end")), False
    if kind == "circle":
        c, e = point(node, "center"), point(node, "end")
        ring = disc(*c, math.dist(c, e))
        return (list(ring.exterior.coords), True) if not ring.is_empty else ([c, c], True)
    if kind == "rect":
        (x1, y1), (x2, y2), r = point(node, "start"), point(node, "end"), number(node, "radius", 0.0)
        if r > 0:
            return list(round_rect(abs(x2 - x1), abs(y2 - y1), r, ((x1 + x2) / 2, (y1 + y2) / 2)).exterior.coords), True
        return [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)], True
    if kind == "poly":
        pts = points_of(node)
        return (pts + pts[:1], True) if pts else None
    if kind == "curve":
        return _bezier(points_of(node)), False
    return None


def _filled(node):
    return atom(node, "fill", "no") not in ("no", "none")


def drawing(node, filled=None):
    """Area a drawing covers: its line with its width, and the inside when it is filled."""
    line = line_of(node)
    if line is None:
        return Polygon()
    pts, closed = line
    area = stroke(pts, _width(node))
    return unary_union([area, polygon(pts)]) if closed and (_filled(node) if filled is None else filled) else area


def drawing_bounds(node, at=(0, 0), angle=0.0):
    """Bounds of a drawing once placed, half the width of its line included."""
    line = line_of(node)
    if line is None:
        return None
    pts = [turned(p, angle) for p in line[0]]
    x, y, w = [p[0] + at[0] for p in pts], [p[1] + at[1] for p in pts], _width(node) / 2
    return (min(x) - w, min(y) - w, max(x) + w, max(y) + w)


def around(boxes):
    """Bounds of all the bounds; None without any."""
    return tuple(f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max))) if boxes else None


# ---- pads ----
def round_rect(w, h, r, at=(0, 0)):
    r = min(r, w / 2, h / 2)
    if r <= 0:
        return box(at[0] - w / 2, at[1] - h / 2, at[0] + w / 2, at[1] + h / 2)
    iw, ih = w / 2 - r, h / 2 - r
    core = [(at[0] + sx * iw, at[1] + sy * ih) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return MultiPoint(core).convex_hull.buffer(r, _quads(r))


CORNERS = {"top_left": (-1, -1), "top_right": (1, -1), "bottom_left": (-1, 1), "bottom_right": (1, 1)}


def _chamfered(w, h, r, cut, corners):
    """A rectangle with rounded corners, some of them cut straight."""
    shape = round_rect(w, h, r)
    for sx, sy in (CORNERS[c] for c in corners if c in CORNERS):
        x, y = sx * w / 2, sy * h / 2
        size = max(cut, r)
        corner = Polygon([(x, y), (x - sx * size, y), (x - sx * size, y - sy * size), (x, y - sy * size)])
        shape = shape.difference(corner).union(Polygon([(x - sx * cut, y), (x, y - sy * cut), (x, y - sy * size), (x - sx * size, y - sy * size),
                                                        (x - sx * size, y)]).buffer(0)) if cut > 0 else shape
    return shape


def pad_outline(kind, size, node, whole):
    """Polygon of a pad around its own centre, before turning it. `node` holds the parameters of the shape, `whole` is the pad (the parts
    of a custom shape are there)."""
    w, h = size
    if kind == "circle":
        return disc(0, 0, w / 2)
    if kind == "oval":
        d = min(w, h)
        dx, dy = (w - d) / 2, (h - d) / 2
        return stroke([(-dx, -dy), (dx, dy)], d)
    if kind == "roundrect":
        r = number(node, "roundrect_rratio", 0.0) * min(w, h)
        corners = (child(node, "chamfer") or [])[1:]
        return _chamfered(w, h, r, number(node, "chamfer_ratio", 0.0) * min(w, h), corners) if corners else round_rect(w, h, r)
    if kind == "trapezoid":
        delta = child(node, "rect_delta")
        dx, dy = (float(delta[1]) / 2, float(delta[2]) / 2) if delta else (0.0, 0.0)
        hw, hh = w / 2, h / 2
        return Polygon([(-hw - dy, hh + dx), (hw + dy, hh - dx), (hw - dy, -hh + dx), (-hw + dy, -hh - dx)]).buffer(0)
    if kind == "custom":
        options = child(node, "options") or child(whole, "options") or []
        anchor = disc(0, 0, w / 2) if atom(options, "anchor", "circle") == "circle" else box(-w / 2, -h / 2, w / 2, h / 2)
        prims = child(node, "primitives") or []
        return unary_union([anchor] + [drawing(p) for p in prims[1:] if type(p) is list and p[0].startswith("gr_")])
    return box(-w / 2, -h / 2, w / 2, h / 2)        # rect


# ---- closed areas from loose lines ----
def closed_areas(lines):
    """Polygons, with their holes, of drawings that together close an outline: [(points, closed)]. None when a line is left open."""
    rings = [pts for pts, closed in lines if closed]
    loose = [list(pts) for pts, closed in lines if not closed]
    while loose:
        chain = loose.pop()
        while math.dist(chain[0], chain[-1]) > JOIN or len(chain) < 3:
            end = chain[-1]
            best = min(((math.dist(end, p[k]), i, k) for i, p in enumerate(loose) for k in (0, -1)), default=None)
            if best is None or best[0] > JOIN:
                return None
            piece = loose.pop(best[1])
            chain += (piece if best[2] == 0 else piece[::-1])[1:]
        rings.append(chain)
    polys = sorted((p for p in map(polygon, rings) if not p.is_empty), key=lambda p: -p.area)
    out = Polygon()
    for p in polys:                     # from the largest: inside copper it is a hole, inside a hole it is an island
        out = out.difference(p) if out.contains(p.representative_point()) else out.union(p)
    return out
