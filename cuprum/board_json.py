"""Board -> JSON for the viewer (see docs/DESIGN.md, "Board JSON")."""
from shapely.geometry import box
from shapely.ops import unary_union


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


def _body(fp):
    """Footprint outline: courtyard, else the box of its fabrication drawings, else the box of its pads."""
    if not fp.courtyard.is_empty:
        return fp.courtyard
    if fp.fab_box:
        return box(*fp.fab_box)
    pads = unary_union([g for p in fp.pads for g in p.shapes.values()])
    return box(*pads.bounds) if not pads.is_empty else box(fp.x - 0.5, fp.y - 0.5, fp.x + 0.5, fp.y + 0.5)


def board_to_json(project, board):
    code = lambda net: board.nets.get(net, 0)
    r3 = lambda v: round(v, 3)
    copper = {}
    for name in board.layer_names:
        paths = {n: geom_to_path(g) for n, g in board.copper_by_net(name, pads=False, vias=False).items()}
        paths[""] = geom_to_path(board.copper("", name, pads=False, vias=False))
        copper[name] = [{"net": code(n), "d": d} for n, d in sorted(paths.items(), key=lambda i: code(i[0])) if d]
    pads = [{"id": p.id, "ref": p.ref, "num": p.number, "net": code(p.net), "layers": list(p.layers), "x": r3(p.x), "y": r3(p.y),
             "drill": r3(max(p.drill)), "d": geom_to_path(p.shapes[p.layers[0]], 0.002)} for p in board.pads() if p.layers]
    vias = [{"x": r3(v.x), "y": r3(v.y), "dia": r3(v.diameter[v.layers[0]]), "drill": r3(v.drill), "net": code(v.net),
             "layers": list(v.layers)} for v in board.vias]
    footprints = []
    for fp in board.footprints:
        shape = _body(fp)
        footprints.append({"ref": fp.ref, "value": fp.value, "side": fp.side, "x": r3(fp.x), "y": r3(fp.y),
                           "bbox": [r3(v) for v in shape.bounds], "d": geom_to_path(shape, 0.005)})
    stack = board.stackup
    return {
        "project": project.name,
        "bbox": [r3(v) for v in board.bbox],
        "outline": geom_to_path(board.outline, 0.005),
        "layers": [{"name": n, "index": k, "copper_um": stack["copper_um"].get(n, 35.0)} for k, n in enumerate(board.layer_names)],
        "stackup": {"board_thickness_mm": stack["board_thickness_mm"], "dielectrics": stack["dielectrics"],
                    "provenance": stack["provenance"]},
        "nets": [{"code": c, "name": n} for n, c in board.nets.items()],
        "copper": copper, "pads": pads, "vias": vias, "footprints": footprints,
    }
