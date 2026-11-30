"""Board -> JSON for the viewer (see docs/DESIGN.md, "Board JSON")."""
import sys

sys.path.append("/usr/lib/python3/dist-packages")
import pcbnew  # noqa: E402
from shapely.geometry import box  # noqa: E402

from .board import copper_layers, parse_stackup  # noqa: E402
from .geometry import MM, copper_by_net, outline, pad_geom, poly_set, via_layer_ids  # noqa: E402


def _ring(coords):
    pts = list(coords)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        return ""
    return "M " + " L ".join(f"{x:.3f} {y:.3f}" for x, y in pts) + " Z"


def geom_to_path(geom, simplify=0.005):
    """Shapely geometry -> SVG path (one ring per polygon boundary, holes as extra rings)."""
    if geom is None or geom.is_empty:
        return ""
    if simplify:
        geom = geom.simplify(simplify, preserve_topology=True)
    polys = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    out = []
    for g in polys:
        if g.geom_type != "Polygon" or g.is_empty:
            continue
        out.append(_ring(g.exterior.coords))
        out.extend(_ring(h.coords) for h in g.interiors)
    return " ".join(r for r in out if r)


def _fab_or_pad_shape(fp, side):
    """Footprint outline: courtyard, else fab graphics bbox, else pad bbox."""
    layer = pcbnew.F_CrtYd if side == "F" else pcbnew.B_CrtYd
    try:
        cy = poly_set(fp.GetCourtyard(layer))
        if not cy.is_empty:
            return cy
    except Exception:
        pass
    fab = pcbnew.F_Fab if side == "F" else pcbnew.B_Fab
    boxes = [it.GetBoundingBox() for it in fp.GraphicalItems() if it.GetLayer() == fab]
    if boxes:
        x0 = min(MM(b.GetLeft()) for b in boxes)
        y0 = min(MM(b.GetTop()) for b in boxes)
        x1 = max(MM(b.GetRight()) for b in boxes)
        y1 = max(MM(b.GetBottom()) for b in boxes)
        return box(x0, y0, x1, y1)
    pads = [p.GetBoundingBox() for p in fp.Pads()]
    if pads:
        return box(min(MM(b.GetLeft()) for b in pads), min(MM(b.GetTop()) for b in pads),
                   max(MM(b.GetRight()) for b in pads), max(MM(b.GetBottom()) for b in pads))
    return box(MM(fp.GetPosition().x) - 0.5, MM(fp.GetPosition().y) - 0.5,
               MM(fp.GetPosition().x) + 0.5, MM(fp.GetPosition().y) + 0.5)


def board_to_json(project, board):
    layers = copper_layers(board)
    names = {i: n for i, n in layers}
    stack = parse_stackup(project.pcb)
    bb = board.GetBoardEdgesBoundingBox()
    out_geom = outline(board)

    nets = [{"code": n.GetNetCode(), "name": n.GetNetname()}
            for n in board.GetNetInfo().NetsByNetcode().values() if n.GetNetCode() != 0]

    copper = {}
    for lid, name in layers:
        entries = []
        for code, geom in sorted(copper_by_net(board, lid).items()):
            d = geom_to_path(geom)
            if d:
                entries.append({"net": code, "d": d})
        copper[name] = entries

    pads = []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            cu = [names[i] for i, _ in layers if pad.IsOnLayer(i)]
            if not cu:
                continue
            first = next(i for i, _ in layers if pad.IsOnLayer(i))
            drill = pad.GetDrillSize()
            pads.append({
                "id": f"{ref}.{pad.GetNumber()}", "ref": ref, "num": str(pad.GetNumber()),
                "net": pad.GetNetCode(), "layers": cu,
                "x": round(MM(pad.GetPosition().x), 3), "y": round(MM(pad.GetPosition().y), 3),
                "drill": round(MM(max(drill.x, drill.y)), 3),
                "d": geom_to_path(pad_geom(pad, first), 0.002),
            })

    vias = []
    for t in board.GetTracks():
        if t.GetClass() != "PCB_VIA":
            continue
        ids = via_layer_ids(board, t)
        vias.append({"x": round(MM(t.GetPosition().x), 3), "y": round(MM(t.GetPosition().y), 3),
                     "dia": round(MM(t.GetWidth(ids[0])), 3), "drill": round(MM(t.GetDrillValue()), 3),
                     "net": t.GetNetCode(), "layers": [names[i] for i in ids]})

    footprints = []
    for fp in board.GetFootprints():
        side = "B" if fp.IsFlipped() else "F"
        shape = _fab_or_pad_shape(fp, side)
        x0, y0, x1, y1 = shape.bounds
        footprints.append({
            "ref": fp.GetReference(), "value": fp.GetValue(), "side": side,
            "x": round(MM(fp.GetPosition().x), 3), "y": round(MM(fp.GetPosition().y), 3),
            "bbox": [round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)],
            "d": geom_to_path(shape, 0.005),
        })

    return {
        "project": project.name,
        "bbox": [round(MM(bb.GetLeft()), 3), round(MM(bb.GetTop()), 3),
                 round(MM(bb.GetRight()), 3), round(MM(bb.GetBottom()), 3)],
        "outline": geom_to_path(out_geom, 0.005),
        "layers": [{"name": n, "index": k, "copper_um": stack["copper_um"].get(n, 35.0)}
                   for k, (_, n) in enumerate(layers)],
        "stackup": {"board_thickness_mm": stack["board_thickness_mm"], "dielectrics": stack["dielectrics"],
                    "provenance": stack["provenance"]},
        "nets": nets, "copper": copper, "pads": pads, "vias": vias, "footprints": footprints,
    }
