"""BoardModel to bytes and back: JSON for everything but geometry, and the geometry as length-prefixed WKB, in the order it is met.

The same board always gives the same bytes, so their hash identifies its content (`BoardModel.content_hash`)."""
import dataclasses
import json
import struct

import shapely
from shapely.geometry.base import BaseGeometry

from .board import BoardModel, Drawing, Footprint, Layer, Pad, Track, Via, Zone

SHAPE = "$shape"                        # {"$shape": n}: the n-th geometry


def pack(board):
    """(JSON bytes, geometry bytes)."""
    shapes = []

    def plain(v):
        if isinstance(v, BaseGeometry):
            shapes.append(shapely.to_wkb(v, byte_order=1))
            return {SHAPE: len(shapes) - 1}
        if dataclasses.is_dataclass(v):
            return {f.name: plain(getattr(v, f.name)) for f in dataclasses.fields(v)}
        if isinstance(v, dict):
            return {k: plain(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [plain(x) for x in v]
        return v
    text = json.dumps(plain(board), separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return text.encode(), b"".join(struct.pack("<I", len(w)) + w for w in shapes)


def _shapes(data):
    out, at = [], 0
    while at < len(data):
        (size,) = struct.unpack_from("<I", data, at)
        if at + 4 + size > len(data):
            raise ValueError("the geometry is cut short")
        out.append(shapely.from_wkb(data[at + 4:at + 4 + size]))
        at += 4 + size
    return out


def unpack(text, geometry):
    """The BoardModel of `pack`. Raises ValueError, KeyError or TypeError on data that is not one."""
    shapes = _shapes(geometry)

    def plain(v):
        if isinstance(v, dict):
            return shapes[v[SHAPE]] if SHAPE in v else {k: plain(x) for k, x in v.items()}
        return [plain(x) for x in v] if isinstance(v, list) else v
    d = plain(json.loads(text))

    def make(cls, v, *points, **more):
        for name in points:
            v[name] = None if v[name] is None else tuple(v[name])
        return cls(**{**v, **more})
    return BoardModel(
        layers=tuple(make(Layer, v) for v in d["layers"]), nets=d["nets"], stackup=d["stackup"], bbox=tuple(d["bbox"]), outline=d["outline"],
        tracks=tuple(make(Track, v, "start", "end", "mid") for v in d["tracks"]), vias=tuple(make(Via, v) for v in d["vias"]),
        zones=tuple(make(Zone, v) for v in d["zones"]),
        footprints=tuple(make(Footprint, v, "fab_box", pads=tuple(make(Pad, p, "size", "drill") for p in v["pads"]))
                         for v in d["footprints"]),
        mask_drawings=d["mask_drawings"], drawings=tuple(make(Drawing, v) for v in d["drawings"]),
        min_spokes=d.get("min_spokes", 2), outline_closed=d.get("outline_closed", True),
        net_classes={n: tuple(c) for n, c in d.get("net_classes", {}).items()})
