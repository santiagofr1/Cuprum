"""Shapely geometry of the copper per (net, layer), in board millimetres (y down)."""
import math
import sys

sys.path.append("/usr/lib/python3/dist-packages")
import numpy as np  # noqa: E402
import pcbnew  # noqa: E402
from shapely.geometry import LineString, Point, Polygon  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

MM = pcbnew.ToMM
ARC_POINTS = 24


def poly_set(ps):
    out = []
    for i in range(ps.OutlineCount()):
        o = ps.Outline(i)
        pts = [(MM(o.CPoint(k).x), MM(o.CPoint(k).y)) for k in range(o.PointCount())]
        if len(pts) < 3:
            continue
        g = Polygon(pts)
        for h in range(ps.HoleCount(i)):
            hh = ps.Hole(i, h)
            hole = [(MM(hh.CPoint(k).x), MM(hh.CPoint(k).y)) for k in range(hh.PointCount())]
            if len(hole) >= 3:
                g = g.difference(Polygon(hole))
        out.append(g.buffer(0))
    return unary_union(out) if out else Polygon()


def pad_geom(pad, layer, grow=0):
    """Shape of a pad on a layer, grown by `grow` (KiCad units, may be negative)."""
    ps = pcbnew.SHAPE_POLY_SET()
    pad.TransformShapeToPolygon(ps, layer, grow, pcbnew.FromMM(0.005), pcbnew.ERROR_INSIDE)
    return poly_set(ps)


def _xy(p):
    return (MM(p.x), MM(p.y))


def _arc_points(track):
    """Sample a PCB_ARC through its start, mid and end points."""
    (x1, y1), (x2, y2), (x3, y3) = _xy(track.GetStart()), _xy(track.GetMid()), _xy(track.GetEnd())
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [(x1, y1), (x3, y3)]
    ux = ((x1**2 + y1**2) * (y2 - y3) + (x2**2 + y2**2) * (y3 - y1) + (x3**2 + y3**2) * (y1 - y2)) / d
    uy = ((x1**2 + y1**2) * (x3 - x2) + (x2**2 + y2**2) * (x1 - x3) + (x3**2 + y3**2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1, a2, a3 = (math.atan2(y - uy, x - ux) for y, x in ((y1, x1), (y2, x2), (y3, x3)))
    tau = 2 * math.pi
    ccw = (a2 - a1) % tau < (a3 - a1) % tau
    sweep = (a3 - a1) % tau if ccw else -((a1 - a3) % tau)
    n = max(ARC_POINTS, int(abs(sweep) / tau * 64))
    pts = [(ux + r * math.cos(a1 + sweep * k / n), uy + r * math.sin(a1 + sweep * k / n))
           for k in range(n + 1)]
    pts[0], pts[-1] = (x1, y1), (x3, y3)
    return pts


def via_layer_ids(board, via):
    """Copper layer ids a via spans, using the stack order."""
    stack = [i for i in board.GetEnabledLayers().CuStack()]
    top, bot = via.TopLayer(), via.BottomLayer()
    if top in stack and bot in stack:
        a, b = sorted((stack.index(top), stack.index(bot)))
        return stack[a:b + 1]
    return stack


def net_copper(board, net_name, layer_id, include_pads=True, include_vias=True):
    """Copper of one net (every net when None) on one layer as a shapely geometry."""
    parts = []
    for z in board.Zones():
        if z.GetIsRuleArea() or not z.IsOnLayer(layer_id):
            continue
        if net_name is None or z.GetNetname() == net_name:
            parts.append(poly_set(z.GetFilledPolysList(layer_id)))
    for t in board.GetTracks():
        if net_name is not None and t.GetNetname() != net_name:
            continue
        cls = t.GetClass()
        if cls == "PCB_VIA":
            if include_vias and layer_id in via_layer_ids(board, t):
                p = t.GetPosition()
                parts.append(Point(MM(p.x), MM(p.y)).buffer(MM(t.GetWidth(layer_id)) / 2, 16))
        elif t.GetLayer() == layer_id:
            if cls == "PCB_ARC":
                line = LineString(_arc_points(t))
            else:
                line = LineString([_xy(t.GetStart()), _xy(t.GetEnd())])
            parts.append(line.buffer(MM(t.GetWidth()) / 2, 8))
    if include_pads:
        for fp in board.GetFootprints():
            for pad in fp.Pads():
                if (net_name is None or pad.GetNetname() == net_name) and pad.IsOnLayer(layer_id):
                    parts.append(pad_geom(pad, layer_id))
    return unary_union(parts)


def copper_by_net(board, layer_id):
    """{net code: geometry} of zones and tracks on one layer in a single pass (no pads, no vias)."""
    parts = {}
    for z in board.Zones():
        if not z.GetIsRuleArea() and z.IsOnLayer(layer_id):
            parts.setdefault(z.GetNetCode(), []).append(poly_set(z.GetFilledPolysList(layer_id)))
    for t in board.GetTracks():
        cls = t.GetClass()
        if cls == "PCB_VIA" or t.GetLayer() != layer_id:
            continue
        line = LineString(_arc_points(t) if cls == "PCB_ARC" else [_xy(t.GetStart()), _xy(t.GetEnd())])
        parts.setdefault(t.GetNetCode(), []).append(line.buffer(MM(t.GetWidth()) / 2, 8))
    return {code: unary_union(g) for code, g in parts.items()}


def copper_all_by_net(board, layer_id):
    """{net name: geometry} of zones, tracks, vias and pads on one layer, every net in a single pass."""
    parts = {}
    add = lambda name, g: parts.setdefault(name, []).append(g)
    for z in board.Zones():
        if not z.GetIsRuleArea() and z.IsOnLayer(layer_id):
            add(z.GetNetname(), poly_set(z.GetFilledPolysList(layer_id)))
    for t in board.GetTracks():
        cls = t.GetClass()
        if cls == "PCB_VIA":
            if layer_id in via_layer_ids(board, t):
                p = t.GetPosition()
                add(t.GetNetname(), Point(MM(p.x), MM(p.y)).buffer(MM(t.GetWidth(layer_id)) / 2, 16))
        elif t.GetLayer() == layer_id:
            line = LineString(_arc_points(t) if cls == "PCB_ARC" else [_xy(t.GetStart()), _xy(t.GetEnd())])
            add(t.GetNetname(), line.buffer(MM(t.GetWidth()) / 2, 8))
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.IsOnLayer(layer_id) and pad.GetNetname():
                add(pad.GetNetname(), pad_geom(pad, layer_id))
    return {n: unary_union(g) for n, g in parts.items() if n}


def _graphic_geom(item, mask):
    """A drawing or a text on a mask layer (dimensions and pictures are ignored)."""
    ps = pcbnew.SHAPE_POLY_SET()
    err = pcbnew.FromMM(0.005)
    if item.GetClass() == "PCB_SHAPE":
        item.TransformShapeToPolygon(ps, mask, 0, err, pcbnew.ERROR_INSIDE)
    elif hasattr(item, "TransformTextToPolySet"):
        item.TransformTextToPolySet(ps, 0, err, pcbnew.ERROR_INSIDE)
    return poly_set(ps)


def mask_openings(board, layer_id):
    """Where the solder mask over an outer copper layer is open: pads on the mask layer (with their mask expansion),
    vias not tented on that side, tracks with a mask opening, and drawings, texts and zones on the mask layer."""
    mask = pcbnew.F_Mask if layer_id == pcbnew.F_Cu else pcbnew.B_Mask
    parts, items, zones = [], list(board.GetDrawings()), list(board.Zones())
    for fp in board.GetFootprints():
        parts += [pad_geom(p, mask, p.GetSolderMaskExpansion(layer_id)) for p in fp.Pads() if p.IsOnLayer(mask)]
        items += list(fp.GraphicalItems()) + [x for x in fp.GetFields() if x.IsVisible()]
        zones += list(fp.Zones())
    for t in board.GetTracks():
        cls = t.GetClass()
        if cls == "PCB_VIA":
            if layer_id in via_layer_ids(board, t) and not t.IsTented(mask):       # IsTented resolves the board default
                parts.append(Point(_xy(t.GetPosition())).buffer(MM(t.GetWidth(layer_id)) / 2 + MM(t.GetSolderMaskExpansion()), 16))
        elif t.GetLayer() == layer_id and t.HasSolderMask():
            line = LineString(_arc_points(t) if cls == "PCB_ARC" else [_xy(t.GetStart()), _xy(t.GetEnd())])
            parts.append(line.buffer(MM(t.GetWidth()) / 2 + MM(t.GetSolderMaskExpansion()), 8))
    parts += [_graphic_geom(i, mask) for i in items if i.IsOnLayer(mask)]
    for z in zones:
        if not z.GetIsRuleArea() and z.IsOnLayer(mask):
            filled = poly_set(z.GetFilledPolysList(mask))
            parts.append(poly_set(z.Outline()) if filled.is_empty else filled)     # zones of footprints are not filled
    return unary_union(parts)


def outline(board):
    """Board outline (Edge.Cuts) as a shapely geometry."""
    ps = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(ps, True)
    return poly_set(ps)


THIN = 1.5      # cells: copper narrower than this is rasterized with this width


def _polygons(geom):
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


class Grid:
    """Raster grid over the board edges bounding box (or over `bbox` = x0, y0, x1, y1 in mm); `step` in mm.

    Cell (i, j) is centred at (x0 + j*step, y0 + i*step)."""

    def __init__(self, board, step, bbox=None):
        if bbox is None:
            bb = board.GetBoardEdgesBoundingBox()
            bbox = (MM(bb.GetLeft()), MM(bb.GetTop()), MM(bb.GetRight()), MM(bb.GetBottom()))
        self.bbox = tuple(bbox)
        self.x0, self.y0 = self.bbox[0], self.bbox[1]
        self.step = step
        self.nx = int(np.ceil((bbox[2] - bbox[0]) / step)) + 1
        self.ny = int(np.ceil((bbox[3] - bbox[1]) / step)) + 1

    def cell(self, x, y):
        return int(round((y - self.y0) / self.step)), int(round((x - self.x0) / self.step))

    def raster(self, geom):
        """Boolean mask (ny, nx) of the cells whose centre falls inside geom.

        Copper narrower than THIN cells could lose its continuity that way (neighbours are joined by their sides, and a
        diagonal track needs 1.41 cells), so those parts are widened to THIN cells first."""
        polys = _polygons(geom)
        mask = self._inside(polys)
        r = THIN / 2 * self.step
        whole = unary_union(polys)
        thin = [g for g in _polygons(whole.difference(whole.buffer(-r).buffer(r * 1.01))) if g.area > 0.3 * self.step ** 2]
        if thin:
            mask |= self._inside([g for t in thin for g in _polygons(t.buffer(max(0.0, r - t.area / t.length)))])
        return mask

    def _inside(self, polys):
        """Even-odd scan: in each row, every edge that crosses it flips the cells to its right."""
        flips = np.zeros((self.ny, self.nx + 1), np.int32)
        for g in polys:
            for ring in (g.exterior, *g.interiors):
                c = np.asarray(ring.coords)[:, :2]
                x, y = (c[:, 0] - self.x0) / self.step, (c[:, 1] - self.y0) / self.step
                xa, ya, xb, yb = x[:-1], y[:-1], x[1:], y[1:]
                first = np.clip(np.ceil(np.minimum(ya, yb)), 0, self.ny).astype(int)      # rows first <= i < last
                last = np.clip(np.ceil(np.maximum(ya, yb)), 0, self.ny).astype(int)
                n = last - first
                k = np.repeat(np.arange(len(n)), n)
                if len(k):
                    rows = first[k] + np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n)
                    at = xa[k] + (rows - ya[k]) * (xb - xa)[k] / (yb - ya)[k]
                    np.add.at(flips, (rows, np.clip(np.ceil(at), 0, self.nx).astype(int)), 1)
        return (np.cumsum(flips, axis=1)[:, :-1] & 1).astype(bool)
