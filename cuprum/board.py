"""Plain summary of the board used by the inference rules and the forms."""

WIDE_TRACK_MM = 0.8


def board_facts(board):
    """{nets, pads, footprints, tracks, layers, stackup} of a BoardModel, as JSON types."""
    footprints = {fp.ref: {"value": fp.value, "fpid": fp.fpid, "side": fp.side} for fp in board.footprints}
    pads = [{"id": p.id, "ref": p.ref, "num": p.number, "net": p.net, "drill": max(p.drill), "size": max(p.size), "narrow": min(p.size),
             "x": p.x, "y": p.y, "layers": list(p.layers)} for p in board.pads()]
    tracks = {}
    for t in board.tracks:
        rec = tracks.setdefault(t.net, {"len": 0.0, "wide": 0.0})
        rec["len"] += t.length
        if t.width >= WIDE_TRACK_MM:
            rec["wide"] += t.length
    return {"nets": list(board.nets), "pads": pads, "footprints": footprints, "tracks": tracks,
            "layers": board.layer_names, "stackup": board.stackup}
