"""Manufacturing checks on the geometry of the board that KiCad's DRC does not make: solder mask bridges too narrow to
stay, slivers of copper narrower than the fab can etch, and acid traps where a track meets copper of its own net.

DRC reports openings that already run into each other, tracks below the minimum width and, with its own fixed
tolerances, slivers of zones: none of them is repeated here."""
import math

import numpy as np
from shapely.geometry import LineString, Point
from shapely.geometry.polygon import orient
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree

from .. import fab_rules
from . import Check, Finding, Result, filters, fmt, register, worst_status
from .integrity import _fab_limits, _joints

GAP_EPS = 0.001          # mm: curves are polygons drawn inside them by up to this
TOUCH = 0.0001           # openings closer than this run into each other: DRC's solder mask bridge
NOISE = 0.01             # mm: copper thinner than this is an artifact of the fill or of the polygons, not a sliver
SLIVER_LONG = 2.0        # a sliver is at least this many minimum widths long; shorter is the tip of a corner
LEG = 0.05               # mm along the outline to each side of a vertex: the sides of a wedge are measured there
TRAP_DEG = 80.0          # a wedge sharper than this holds etchant; the 10 degrees under a right angle are slack for
                         # tracks that enter a pad a little off square
WARN_DEG = 44.0          # a trap sharper than this is a warning, the rest are listed as info. Leaving a pad at 45 degrees is
                         # how boards are routed: 1 degree of slack keeps those out despite the rounding of the outline
MAX_LISTED = 60


def _polygons(geom):
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


def _where(x, y, layer, net=None, refs=()):
    out = {"x": round(float(x), 3), "y": round(float(y), 3), "layer": layer}
    if net:
        out["net"] = net
    if refs:
        out["refs"] = sorted(refs)
    return out


def _capped(findings):
    if len(findings) <= MAX_LISTED:
        return findings
    return findings[:MAX_LISTED] + [Finding("info", f"... and {len(findings) - MAX_LISTED} more")]


# ---------------------------------------------------------------- solder mask bridges
def _openings(board, layer):
    """[(opening, label, ref or None, net)] of the pads and untented vias of one outer layer."""
    out = [(p.openings[layer], p.id if p.number else p.ref, p.ref, p.net) for p in board.pads()
           if layer in p.openings and layer in p.shapes and p.kind != "npth" and not p.openings[layer].is_empty]
    out += [(v.shape(layer, v.open_margin[layer]), f"via at ({fmt(v.x, 5)}, {fmt(v.y, 5)})", None, v.net)
            for v in board.vias if layer in v.open_margin]
    return out


def mask_bridges(board, layer, width):
    """[(gap, x, y, a, b)] of the openings of one layer, not of one net, with less than `width` of mask between them;
    a and b as in _openings. Where the mask layer is drawn open between them there is no bridge to lose."""
    items = _openings(board, layer)
    if not items:
        return []
    shapes = [i[0] for i in items]
    drawn = board.mask_drawings.get(layer)
    out = []
    for i, j in STRtree(shapes).query(shapes, predicate="dwithin", distance=width).T:
        a, b = items[i], items[j]
        if i >= j or a[1] == b[1] or a[3] and a[3] == b[3]:
            continue
        gap = a[0].distance(b[0])
        if not TOUCH < gap < width - GAP_EPS:
            continue
        p, q = nearest_points(a[0], b[0])
        x, y = (p.x + q.x) / 2, (p.y + q.y) / 2
        if drawn is not None and drawn.covers(Point(x, y)):
            continue
        out.append((gap, x, y, a, b))
    return out


def _bridges(ctx):
    fab = ctx.env("fab")
    lim, copper_prov = _fab_limits(ctx, fab)
    prov = [ctx.env_prov("fab", "fab rule set"), ctx.prov("cuprum/fab_rules.py: solder mask bridge of the fab", "default"),
            ctx.prov("mask openings read from the board", "declared")] + copper_prov
    layers = {l.std: l.name for l in ctx.board.layers}
    findings, used, total = [], {}, 0
    for std in ("F.Cu", "B.Cu"):
        layer = layers.get(std)
        if layer is None:
            continue
        green, dark = fab_rules.MASK_BRIDGE[fab][lim["layers"][std]["oz"] >= 2]
        used[std] = {"green_mm": green, "black_white_mm": dark}
        groups = {}
        for hit in mask_bridges(ctx.board, layer, dark):
            if not ctx.judges(*((net, ref) for _shape, _label, ref, net in hit[3:5])):
                continue
            refs = tuple(sorted({r for r in (hit[3][2], hit[4][2]) if r}))
            groups.setdefault((hit[0] >= green - GAP_EPS, refs), []).append(hit)
        for (dark_only, refs), hits in sorted(groups.items()):
            gap, x, y, a, b = min(hits, key=lambda h: (h[0], h[1], h[2]))
            total += len(hits)
            many = f"{len(hits)} solder mask bridges" if len(hits) > 1 else "solder mask bridge"
            least = (f"under {fmt(dark)} mm, the minimum of black or white mask (green holds from {fmt(green)} mm)" if dark_only
                     else f"under the {fmt(green)} mm minimum of {fab}: the mask is likely to come off and let solder run across")
            text = (f"{' and '.join(refs) or 'vias'}: {many} on {layer} {least}. Narrowest {fmt(gap)} mm, between "
                    f"{a[1]} and {b[1]}")
            nets = sorted({n for h in hits for n in (h[3][3], h[4][3]) if n})
            findings.append(Finding("info" if dark_only else "warning", text, _where(x, y, layer, a[3] or b[3], refs), prov,
                                    {"rule_id": f"fab.mask_bridge.{std}{'.dark' if dark_only else ''}", "components": list(refs),
                                     "nets": nets, "gap_mm": gap, "min_mm": dark if dark_only else green, "places": len(hits)}))
    findings.sort(key=lambda f: (f.severity != "warning", f.data["gap_mm"]))
    summary = (f"{total} solder mask bridge(s) narrower than the {fab} minimum" if total
               else f"no solder mask bridge narrower than the {fab} minimum")
    return Result(worst_status(findings), summary, _capped(findings), [], {"fab": fab, "limits": used, "bridges": total})


# ---------------------------------------------------------------- slivers
def copper_slivers(board, layer, width):
    """[(length, x, y, net)] of the parts of the copper of one layer narrower than `width`, tracks that are narrow as
    routed apart (DRC reports those)."""
    copper = board.copper(None, layer)
    if copper.is_empty:
        return []
    r = width / 2 - GAP_EPS
    # what a disc of the minimum width cannot reach (opening of the copper)
    thin = copper.difference(copper.buffer(-r, 8).buffer(r + 2 * GAP_EPS, 8))
    narrow = [t.shape(GAP_EPS) for t in board.tracks if t.layer == layer and t.width < width - GAP_EPS]
    if narrow:
        thin = thin.difference(unary_union(narrow))
    nets = board.copper_by_net(layer)
    out = []
    for piece in _polygons(thin):
        if piece.area < 0.25 * width * width or piece.buffer(-NOISE / 2).is_empty:
            continue
        ring = list(piece.minimum_rotated_rectangle.exterior.coords)
        length = max(math.dist(ring[0], ring[1]), math.dist(ring[1], ring[2]))
        if length < SLIVER_LONG * width:
            continue
        inside = piece.representative_point()
        net = next((n for n, g in sorted(nets.items()) if g.intersects(inside)), "")
        out.append((length, inside.x, inside.y, net))
    return out


def _slivers(ctx):
    fab = ctx.env("fab")
    lim, copper_prov = _fab_limits(ctx, fab)
    prov = [ctx.env_prov("fab", "fab rule set"),
            ctx.prov("minimum track width of the fab, as the narrowest copper it can etch (no fab publishes a sliver width)",
                     "default")] + copper_prov
    findings, total = [], 0
    for std, name in ((l.std, l.name) for l in ctx.board.layers):
        ctx.stop()
        width = lim["layers"][std]["track_mm"]
        groups = {}
        for hit in copper_slivers(ctx.board, name, width):
            if not ctx.judges_net(hit[3]):
                continue
            groups.setdefault(hit[3], []).append(hit)
        for net, hits in sorted(groups.items()):
            length, x, y, _net = max(hits, key=lambda h: (h[0], h[1], h[2]))
            total += len(hits)
            text = (f"{net or 'copper without a net'} on {name}: {len(hits)} sliver(s) of copper narrower than {fmt(width)} mm "
                    f"(the minimum of {fab}), the longest {fmt(length, 2)} mm. They can lift or etch away and short what is near")
            findings.append(Finding("warning", text, _where(x, y, name, net), prov,
                                    {"rule_id": f"fab.sliver.{std}", "nets": [net], "min_mm": width, "places": len(hits),
                                     "at": [[round(h[1], 3), round(h[2], 3)] for h in hits[:20]]}))
    summary = f"{total} copper sliver(s) narrower than the {fab} minimum" if total else f"no copper slivers below the {fab} minimum"
    return Result(worst_status(findings), summary, _capped(findings), [],
                  {"fab": fab, "min_mm": {n: v["track_mm"] for n, v in lim["layers"].items()}, "slivers": total})


# ---------------------------------------------------------------- acid traps
def _wedges(ring):
    """[(angle in degrees of the space outside the copper, x, y, a point in that space)] of the vertices of a ring (copper
    on its left) where two sides close a wedge sharper than TRAP_DEG."""
    pts = np.asarray(ring.coords)[:-1]
    if len(pts) < 3:
        return []
    closed = np.vstack([pts, pts[:1]])
    along = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(closed, axis=0).T))])
    total = along[-1]
    if total < 4 * LEG:
        return []

    def at(s):
        s = np.mod(s, total)
        return np.column_stack([np.interp(s, along, closed[:, 0]), np.interp(s, along, closed[:, 1])])
    behind, ahead = at(along[:-1] - LEG), at(along[:-1] + LEG)
    before, after = pts - behind, ahead - pts
    cross = before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]
    angle = 180.0 - np.degrees(np.arctan2(np.abs(cross), (before * after).sum(axis=1)))
    inside = (behind + ahead) / 2
    return [(float(angle[i]), float(pts[i, 0]), float(pts[i, 1]), (float(inside[i, 0]), float(inside[i, 1])))
            for i in np.flatnonzero((cross < 0) & (angle < TRAP_DEG))]


def _corner_joints(board):
    """{(net, layer): [(tracks, point)]}: the pairs of tracks that meet at a point outside pads and vias. What they make
    there is the angle check's to judge (a branch at 45 degrees off a straight track is fine)."""
    vias = [(v.x, v.y, v.diameter) for v in board.vias]
    pads = {}
    for p in board.pads():
        for layer, shape in p.shapes.items():
            pads.setdefault((p.net, layer), []).append(shape)
    out = {}
    for net, layer, x, y in _joints([t for t in board.tracks if t.mid is None]):
        point = Point(x / 1e6, y / 1e6)
        if any(layer in d and math.hypot(point.x - a, point.y - b) < d[layer] / 2 for a, b, d in vias) or \
                any(s.intersects(point) for s in pads.get((net, layer), ())):
            continue
        out.setdefault((net, layer), []).append(point)
    return out


def acid_traps(board):
    """[(angle, x, y, layer, net)] of the wedges of bare laminate where a track meets a pad, a via or another track of its
    net and no pour fills them. Where two tracks meet in the open is the angle check's."""
    joints = _corner_joints(board)
    tracks, others, pours = {}, {}, {}
    for t in board.tracks:
        tracks.setdefault((t.net, t.layer), []).append(t)
    for p in board.pads():
        for layer, shape in p.shapes.items():
            others.setdefault((p.net, layer), []).append(shape)
    for v in board.vias:
        for layer in v.layers:
            others.setdefault((v.net, layer), []).append(v.shape(layer))
    for z in board.zones:
        for layer, shape in z.filled.items():
            pours.setdefault((z.net, layer), []).append(shape)
    out = []
    for key, own in sorted(tracks.items()):
        net, layer = key
        shapes = [t.shape() for t in own]
        tree = STRtree([s.exterior for s in shapes])
        pour = prep(unary_union(pours.get(key, [])))
        found = []
        for poly in _polygons(unary_union(shapes + others.get(key, []))):
            poly = orient(poly)                     # outside counterclockwise, holes clockwise: copper on the left
            for ring in (poly.exterior, *poly.interiors):
                found += _wedges(ring)
        taken = []
        for angle, x, y, inside in sorted(found):
            vertex = Point(x, y)
            near = tree.query(vertex, predicate="dwithin", distance=2 * GAP_EPS)
            if not len(near) or any(math.hypot(x - a, y - b) < 2 * LEG for a, b in taken):
                continue
            if pour.intersects(Point(inside)) or _joined_in_the_open([own[i] for i in near], joints.get(key, ()), vertex):
                continue
            taken.append((x, y))
            out.append((angle, x, y, layer, net))
    return out


def _joined_in_the_open(tracks, joints, vertex):
    """Is the wedge at `vertex` made by two of these tracks that meet at one of the `joints`?"""
    for point in joints:
        if len(tracks) < 2:
            return False
        meeting = [t for t in tracks if LineString(t.points).distance(point) <= t.width / 2]
        if len(meeting) > 1 and point.distance(vertex) <= 4 * max(t.width for t in meeting):
            return True
    return False


def _traps(ctx):
    prov = [ctx.prov(f"copper of the board; no fab publishes a limit, Cuprum takes a wedge sharper than {TRAP_DEG:g} "
                     "degrees as a trap and warns only below about 45", "default")]
    groups = {}
    for hit in acid_traps(ctx.board):
        if not ctx.judges_net(hit[4]):
            continue
        groups.setdefault((hit[3], hit[4]), []).append(hit)
    std = {l.name: l.std for l in ctx.board.layers}
    findings, total, sharp = [], 0, 0
    for (layer, net), hits in sorted(groups.items()):
        angle, x, y = min(hits)[:3]
        below = sum(h[0] < WARN_DEG for h in hits)
        total += len(hits)
        sharp += below
        many = f", {below} of them sharper than 45" if 0 < below < len(hits) else ""
        text = (f"{net or 'copper without a net'} on {layer}: {len(hits)} acid trap(s) where a track meets copper of its net, "
                f"the sharpest {fmt(angle, 2)} degrees{many}. Enter the pad or the track at a right angle, or fill the wedge")
        findings.append(Finding("warning" if below else "info", text, _where(x, y, layer, net), prov,
                                {"rule_id": f"fab.acid_trap.{std[layer]}", "nets": [net], "angle_deg": angle, "places": len(hits),
                                 "sharp": below, "at": [[round(h[1], 3), round(h[2], 3)] for h in hits[:20]]}))
    findings.sort(key=lambda f: f.data["angle_deg"])
    summary = (f"{total} acid trap(s) at track junctions, {sharp} sharper than 45 degrees" if total
               else "no acid traps at track junctions")
    return Result(worst_status(findings), summary, _capped(findings), [], {"traps": total, "sharp": sharp})


def _opening_pins(ctx):
    return [(p.ref, p.net, p.number) for p in ctx.board.pads() if p.openings and p.kind != "npth"]


def _copper_nets(ctx):
    return sorted(ctx.board.nets)


def _track_nets(ctx):
    return sorted({t.net for t in ctx.board.tracks if t.net})


register(
    Check("integrity.mask_bridges", "Integrity", "Solder mask bridges", [], _bridges,
          inputs=("board", "settings.environment", "settings.stackup"), scope=filters.pins(_opening_pins)),
    Check("integrity.slivers", "Integrity", "Copper slivers", [], _slivers,
          inputs=("board", "settings.environment", "settings.stackup"), scope=filters.nets(_copper_nets)),
    Check("integrity.acid_traps", "Integrity", "Acid traps", [], _traps, inputs=("board",), scope=filters.nets(_track_nets)),
)
