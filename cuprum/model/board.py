"""The board as plain data: numbers, strings and shapely geometry in millimetres (y down). No KiCad objects.

`cuprum/ingest/` fills it. Layers are named as the board names them; `Layer.std` keeps the KiCad name ("F.Cu") for the rules that
need it. The copper of a net on a layer is worked out once and kept (`BoardModel.copper`).
"""
import hashlib
import math
from dataclasses import dataclass, field
from functools import cached_property
from typing import Dict, Optional, Tuple

from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

ARC_POINTS = 24
XY = Tuple[float, float]


def arc_points(start, mid, end):
    """Points along the arc through start, mid and end."""
    (x1, y1), (x2, y2), (x3, y3) = start, mid, end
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
    pts = [(ux + r * math.cos(a1 + sweep * k / n), uy + r * math.sin(a1 + sweep * k / n)) for k in range(n + 1)]
    pts[0], pts[-1] = (x1, y1), (x3, y3)
    return pts


@dataclass(frozen=True)
class Layer:
    name: str                           # as the board calls it
    std: str                            # KiCad's own name: F.Cu, In1.Cu, B.Cu


@dataclass(frozen=True)
class Track:
    net: str
    layer: str
    start: XY
    end: XY
    width: float
    mid: Optional[XY] = None            # a point on the way: the track is an arc
    open_margin: Optional[float] = None   # the solder mask is open over it, this much wider on each side; None: covered

    @property
    def points(self):
        return arc_points(self.start, self.mid, self.end) if self.mid else [self.start, self.end]

    @property
    def length(self):
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))

    def shape(self, grow=0.0):
        return LineString(self.points).buffer(self.width / 2 + grow, 8)


@dataclass(frozen=True)
class Via:
    net: str
    x: float
    y: float
    drill: float
    diameter: Dict[str, float]          # ring per copper layer it spans, in stack order
    open_margin: Dict[str, float] = field(default_factory=dict)    # outer layers where it is not tented -> mask margin

    @property
    def layers(self):
        return tuple(self.diameter)

    def shape(self, layer, grow=0.0):
        return Point(self.x, self.y).buffer(self.diameter[layer] / 2 + grow, 16)


@dataclass(frozen=True)
class Zone:
    net: str
    filled: Dict[str, BaseGeometry]     # per copper layer
    connect: Optional[str] = None       # how it joins the pads of its net: thermal, solid, none or tht (thermal reliefs on
                                        # through-hole pads, solid on the others); None: not known (an older snapshot)
    gap: float = 0.0                    # of a thermal relief
    spoke_width: float = 0.0            # as set; what was filled is in `filled`
    outline: BaseGeometry = field(default_factory=Polygon)       # as drawn


@dataclass(frozen=True)
class Drawing:
    """Copper drawn as a shape or a text instead of routed."""
    net: str                            # empty: loose copper
    layer: str
    area: BaseGeometry


@dataclass(frozen=True)
class Pad:
    ref: str
    number: str
    net: str
    kind: str                           # smd, pth, npth or edge (connector contact)
    x: float
    y: float
    size: XY
    drill: XY                           # (0, 0) without a hole; a slot has two sizes
    shapes: Dict[str, BaseGeometry]     # copper per layer, in stack order
    openings: Dict[str, BaseGeometry] = field(default_factory=dict)    # solder mask opening per outer copper layer
    connect: Optional[str] = None       # its own way of joining zones (values of Zone.connect), or its footprint's; None: the zone's
    gap: Optional[float] = None         # of its thermal relief, when it is not the zone's
    spoke_width: Optional[float] = None
    die_mm: float = 0.0                 # length inside the package from this pad to the die (KiCad's pad-to-die)

    @property
    def id(self):
        return f"{self.ref}.{self.number}"

    @property
    def layers(self):
        return tuple(self.shapes)

    @property
    def plated_hole(self):
        return self.kind == "pth" and max(self.drill) > 0


@dataclass(frozen=True)
class Footprint:
    ref: str
    value: str
    fpid: str
    side: str                           # F or B
    x: float
    y: float
    smd: bool                           # placed as a surface mount part
    pads: Tuple[Pad, ...]
    courtyard: BaseGeometry = field(default_factory=Polygon)       # on its own side
    fab_box: Optional[Tuple[float, float, float, float]] = None      # bounds of its drawings on the fabrication layer
    silkscreen: bool = False            # it has drawings on a silkscreen layer


@dataclass
class BoardModel:
    """Treat it as read only: the derived geometry is kept the first time it is asked for."""
    layers: Tuple[Layer, ...]           # copper, in stack order
    nets: Dict[str, int]                # name -> code, without the empty net
    stackup: dict                       # see ingest.stackup.parse_stackup
    bbox: Tuple[float, float, float, float]     # of the board edges, half the width of their line included
    outline: BaseGeometry
    tracks: Tuple[Track, ...] = ()
    vias: Tuple[Via, ...] = ()
    zones: Tuple[Zone, ...] = ()
    footprints: Tuple[Footprint, ...] = ()
    mask_drawings: Dict[str, BaseGeometry] = field(default_factory=dict)    # outer copper layer -> drawings, texts, zones on its mask
    drawings: Tuple[Drawing, ...] = ()      # on copper layers
    min_spokes: int = 2                     # a thermal relief with fewer is starved (a setting of the project)
    outline_closed: bool = True             # False: the edges do not close, `outline` is the rectangle around them
    net_classes: Dict[str, Tuple[str, ...]] = field(default_factory=dict)    # net -> its net classes; absent: Default

    def __post_init__(self):
        self._index = None              # (net, layer) -> {kind: [shapes]}
        self._copper = {}

    @cached_property
    def content_hash(self):
        """Identifies the board by what it holds, not by its file."""
        from .encode import pack
        digest = hashlib.sha256()
        for part in pack(self):
            digest.update(part)
        return digest.hexdigest()

    def net_hash(self, net):
        """Identifies the copper of one net: its shapes on every layer and the holes that join them."""
        digest = hashlib.sha256()
        for (name, layer), kinds in self._parts().items():
            if name == net:
                for kind, shapes in kinds.items():
                    digest.update(f"{layer} {kind} {len(shapes)} ".encode())
                    for s in shapes:
                        digest.update(s.wkb)
        holes = [(v.x, v.y, v.drill, v.layers) for v in self.vias if v.net == net]
        holes += [(p.id, p.x, p.y, p.drill, p.layers) for p in self.pads() if p.net == net and p.plated_hole]
        digest.update(repr((self.layer_names, holes)).encode())
        return digest.hexdigest()

    # ---- lookups ----
    @property
    def layer_names(self):
        return [l.name for l in self.layers]

    def pads(self):
        return (p for fp in self.footprints for p in fp.pads)

    def footprint(self, ref):
        return next((fp for fp in self.footprints if fp.ref == ref), None)

    # ---- copper ----
    def _parts(self):
        if self._index is None:
            index = {}

            def add(net, layer, kind, shape):
                index.setdefault((net, layer), {}).setdefault(kind, []).append(shape)
            for z in self.zones:
                for layer, g in z.filled.items():
                    add(z.net, layer, "zone", g)
            for t in self.tracks:
                add(t.net, t.layer, "track", t.shape())
            for d in self.drawings:
                add(d.net, d.layer, "drawing", d.area)
            for v in self.vias:
                for layer in v.layers:
                    add(v.net, layer, "via", v.shape(layer))
            for p in self.pads():
                for layer, g in p.shapes.items():
                    add(p.net, layer, "pad", g)
            self._index = index
        return self._index

    def copper(self, net, layer, pads=True, vias=True):
        """Copper of one net (of every net when None, unconnected pads included) on one layer."""
        key = (net, layer, pads, vias)
        if key not in self._copper:
            kinds = ("zone", "track", "drawing") + (("via",) if vias else ()) + (("pad",) if pads else ())
            if net is None:
                groups = [g for (_n, l), g in self._parts().items() if l == layer]
            else:
                groups = [self._parts().get((net, layer), {})]
            self._copper[key] = unary_union([s for kind in kinds for g in groups for s in g.get(kind, ())])
        return self._copper[key]

    def copper_by_net(self, layer, pads=True, vias=True):
        """{net: copper} of every named net on one layer, without the empty ones."""
        found = {n: self.copper(n, layer, pads, vias) for n, l in self._parts() if l == layer and n}
        return {n: g for n, g in found.items() if not g.is_empty}

    def mask_openings(self, layer):
        """Where the solder mask over an outer copper layer is open: pads, vias not tented on that side, tracks with an opening
        and what is drawn on the mask layer."""
        parts = [p.openings[layer] for p in self.pads() if layer in p.openings]
        parts += [v.shape(layer, v.open_margin[layer]) for v in self.vias if layer in v.open_margin]
        parts += [t.shape(t.open_margin) for t in self.tracks if t.layer == layer and t.open_margin is not None]
        return unary_union(parts + [self.mask_drawings.get(layer, Polygon())])
