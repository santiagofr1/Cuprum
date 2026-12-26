"""BoardModel from KiCad's own Python library, the reference the reader of Cuprum is compared with. KiCad 11 removes that library."""
import sys

sys.path.append("/usr/lib/python3/dist-packages")
import pcbnew  # noqa: E402
from shapely.geometry import Polygon  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

from cuprum.model.board import BoardModel, Footprint, Layer, Pad, Track, Via, Zone  # noqa: E402
from cuprum.ingest.kicad_files.stackup import parse_stackup  # noqa: E402

MM = pcbnew.ToMM
ERROR = pcbnew.FromMM(0.0005)           # ten times finer than KiCad's own, to compare shapes and not the corners of their curves
KINDS = {pcbnew.PAD_ATTRIB_SMD: "smd", pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_NPTH: "npth", pcbnew.PAD_ATTRIB_CONN: "edge"}
CONNECT = {pcbnew.ZONE_CONNECTION_NONE: "none", pcbnew.ZONE_CONNECTION_THERMAL: "thermal", pcbnew.ZONE_CONNECTION_FULL: "solid",
           pcbnew.ZONE_CONNECTION_THT_THERMAL: "tht"}
MASKS = {pcbnew.F_Cu: pcbnew.F_Mask, pcbnew.B_Cu: pcbnew.B_Mask}


def load(path):
    board = pcbnew.LoadBoard(str(path))
    if board is None:                   # going on would crash the whole program
        raise RuntimeError("KiCad cannot read this board file")
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.GetDesignSettings().m_MaxError = ERROR
    return from_pcbnew(board, parse_stackup(path))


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


def _xy(p):
    return (MM(p.x), MM(p.y))


def _pad_shape(pad, layer, grow=0):
    ps = pcbnew.SHAPE_POLY_SET()
    pad.TransformShapeToPolygon(ps, layer, grow, ERROR, pcbnew.ERROR_INSIDE)
    return poly_set(ps)


def _graphic_shape(item, mask):
    """A drawing or a text on a mask layer (dimensions and pictures are ignored)."""
    ps = pcbnew.SHAPE_POLY_SET()
    if item.GetClass() == "PCB_SHAPE":
        item.TransformShapeToPolygon(ps, mask, 0, ERROR, pcbnew.ERROR_INSIDE)
    elif hasattr(item, "TransformTextToPolySet"):
        item.TransformTextToPolySet(ps, 0, ERROR, pcbnew.ERROR_INSIDE)
    return poly_set(ps)


def _zone_shape(zone, mask):
    filled = poly_set(zone.GetFilledPolysList(mask))
    return poly_set(zone.Outline()) if filled.is_empty else filled       # zones of footprints are not filled


def _mask_drawings(board, mask):
    items, zones = list(board.GetDrawings()), list(board.Zones())
    for fp in board.GetFootprints():
        items += list(fp.GraphicalItems()) + [x for x in fp.GetFields() if x.IsVisible()]
        zones += list(fp.Zones())
    return unary_union([_graphic_shape(i, mask) for i in items if i.IsOnLayer(mask)]
                       + [_zone_shape(z, mask) for z in zones if not z.GetIsRuleArea() and z.IsOnLayer(mask)])


def _bounds(boxes):
    if not boxes:
        return None
    return (min(MM(b.GetLeft()) for b in boxes), min(MM(b.GetTop()) for b in boxes),
            max(MM(b.GetRight()) for b in boxes), max(MM(b.GetBottom()) for b in boxes))


def _pad(ref, pad, names, fp_connect):
    connect = CONNECT.get(pad.GetLocalZoneConnection(), fp_connect)
    gap, width = pad.GetLocalThermalGapOverride(), pad.GetLocalThermalSpokeWidthOverride()
    return Pad(ref, str(pad.GetNumber()), pad.GetNetname(), KINDS[pad.GetAttribute()], *_xy(pad.GetPosition()), _xy(pad.GetSize()),
               _xy(pad.GetDrillSize()), {n: _pad_shape(pad, i) for i, n in names.items() if pad.IsOnLayer(i)},
               {names[cu]: _pad_shape(pad, mask, pad.GetSolderMaskExpansion(cu)) for cu, mask in MASKS.items()
                if cu in names and pad.IsOnLayer(mask)}, connect, None if gap is None else MM(gap), None if width is None else MM(width),
               MM(pad.GetPadToDieLength()))


def _footprint(fp, names):
    back = fp.IsFlipped()
    courtyard, fab = (pcbnew.B_CrtYd, pcbnew.B_Fab) if back else (pcbnew.F_CrtYd, pcbnew.F_Fab)
    drawings = list(fp.GraphicalItems())
    ref = fp.GetReference()
    return Footprint(ref, fp.GetValue(), fp.GetFPIDAsString(), "B" if back else "F", *_xy(fp.GetPosition()),
                     bool(fp.GetAttributes() & pcbnew.FP_SMD), tuple(_pad(ref, p, names, CONNECT.get(fp.GetLocalZoneConnection())) for p in fp.Pads()),
                     poly_set(fp.GetCourtyard(courtyard)), _bounds([d.GetBoundingBox() for d in drawings if d.GetLayer() == fab and d.GetClass() == "PCB_SHAPE"]),
                     any(d.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS) for d in drawings))


def _via(via, names):
    ids = list(names)
    top, bottom = via.TopLayer(), via.BottomLayer()
    if top in ids and bottom in ids:
        a, b = sorted((ids.index(top), ids.index(bottom)))
        ids = ids[a:b + 1]
    margin = MM(via.GetSolderMaskExpansion())
    return Via(via.GetNetname(), *_xy(via.GetPosition()), MM(via.GetDrillValue()), {names[i]: MM(via.GetWidth(i)) for i in ids},
               {names[i]: margin for i in ids if i in MASKS and not via.IsTented(MASKS[i])})     # IsTented knows the board default


def _track(t, names):
    return Track(t.GetNetname(), names[t.GetLayer()], _xy(t.GetStart()), _xy(t.GetEnd()), MM(t.GetWidth()),
                 _xy(t.GetMid()) if t.GetClass() == "PCB_ARC" else None, MM(t.GetSolderMaskExpansion()) if t.HasSolderMask() else None)


def from_pcbnew(board, stackup=None):
    """BoardModel of an open pcbnew board, with its zones as they are."""
    names = {i: board.GetLayerName(i) for i in board.GetEnabledLayers().CuStack()}
    edges = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(edges, True)
    tracks = list(board.GetTracks())
    return BoardModel(
        layers=tuple(Layer(n, board.GetStandardLayerName(i)) for i, n in names.items()),
        nets={n.GetNetname(): n.GetNetCode() for n in board.GetNetInfo().NetsByNetcode().values() if n.GetNetCode() != 0},
        stackup=stackup or parse_stackup(None),
        bbox=_bounds([board.GetBoardEdgesBoundingBox()]),
        outline=poly_set(edges),
        tracks=tuple(_track(t, names) for t in tracks if t.GetClass() != "PCB_VIA" and t.GetLayer() in names),
        vias=tuple(_via(t, names) for t in tracks if t.GetClass() == "PCB_VIA"),
        zones=tuple(Zone(z.GetNetname(), {n: poly_set(z.GetFilledPolysList(i)) for i, n in names.items() if z.IsOnLayer(i)},
                         CONNECT[z.GetPadConnection()], MM(z.GetThermalReliefGap()), MM(z.GetThermalReliefSpokeWidth()),
                         poly_set(z.Outline()))
                    for z in board.Zones() if not z.GetIsRuleArea()),
        min_spokes=board.GetDesignSettings().m_MinResolvedSpokes,
        footprints=tuple(_footprint(fp, names) for fp in board.GetFootprints()),
        mask_drawings={names[cu]: _mask_drawings(board, mask) for cu, mask in MASKS.items() if cu in names})
