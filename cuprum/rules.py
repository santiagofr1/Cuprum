"""The public API of user rules (docs/RULES.md): everything a file of `cuprum_rules/` may import from Cuprum.

A rule file declares `API = 1` and `check(board)`, which returns Finding objects. This module is the contract: the internal
model may change, these names only with a new API_VERSION. A rule runs in a process of its own (rules_child.py) on a copy of
the data, so nothing it changes reaches Cuprum."""
import math
from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

API_VERSION = 1


class Skip(Exception):
    """Raise it when the rule cannot judge this board: it is shown as not evaluated, with the message, never as a pass."""


@dataclass(frozen=True)
class Finding:
    severity: str                       # "error", "warning" or "info"
    message: str
    net: Optional[str] = None           # where it is; all optional
    ref: Optional[str] = None
    x: Optional[float] = None           # mm, give both or none
    y: Optional[float] = None
    layer: Optional[str] = None


def error(message, **where):
    return Finding("error", message, **where)


def warning(message, **where):
    return Finding("warning", message, **where)


def info(message, **where):
    return Finding("info", message, **where)


@dataclass(frozen=True)
class Net:
    name: str
    kind: Optional[str]                 # power, ground, switching, analog, highspeed or signal
    kind_source: str                    # declared, field, proposed, inferred, default or missing
    v_max: Optional[float]              # V; None when nothing says it
    v_max_source: str
    v_min: Optional[float]
    v_min_source: str
    classes: Tuple[str, ...]            # net classes of the KiCad project


@dataclass(frozen=True)
class Pad:
    ref: str
    number: str
    net: str
    x: float
    y: float
    layers: Tuple[str, ...]

    @property
    def id(self):
        return f"{self.ref}.{self.number}"


@dataclass(frozen=True)
class Part:
    ref: str
    value: str
    side: str                           # "F" or "B"
    x: float
    y: float
    pads: Tuple[Pad, ...]
    fields: Mapping[str, str] = field(default_factory=dict)     # symbol fields of the schematic


@dataclass(frozen=True)
class Track:
    net: str
    layer: str
    width: float                        # mm
    points: Tuple[Tuple[float, float], ...]     # two, or more for an arc

    @property
    def length(self):
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))


@dataclass(frozen=True)
class Via:
    net: str
    x: float
    y: float
    drill: float
    diameter: float                     # of its largest ring
    layers: Tuple[str, ...]


class Board:
    """What a rule is given. Lengths are in mm, y grows down, geometry is shapely. When the rule declares OBJECTS and the
    user filters it, `nets` (or `parts`) only holds what is judged; `net()`, `part()`, copper, tracks and vias see it all."""

    def __init__(self, model, nets, parts, judged_nets=None, judged_parts=None):
        """For Cuprum: rules receive a Board, they do not make one."""
        self._model = model
        self._nets = {n.name: n for n in nets}
        self._parts = {p.ref: p for p in parts}
        self._judged_nets = judged_nets
        self._judged_parts = judged_parts

    @property
    def layers(self):
        """Copper layers in stack order."""
        return tuple(self._model.layer_names)

    @property
    def bbox(self):
        """(x0, y0, x1, y1) of the board edges."""
        return tuple(self._model.bbox)

    @property
    def outline(self):
        return self._model.outline

    @property
    def nets(self):
        return tuple(n for name, n in self._nets.items() if self._judged_nets is None or name in self._judged_nets)

    def net(self, name):
        """The Net of that name, or None."""
        return self._nets.get(name)

    @property
    def parts(self):
        return tuple(p for ref, p in self._parts.items() if self._judged_parts is None or ref in self._judged_parts)

    def part(self, ref):
        """The Part with that reference, or None."""
        return self._parts.get(ref)

    def copper(self, net, layer):
        """All the copper of a net on a layer (zones, tracks, pads, via rings) as one shapely geometry, empty when none."""
        return self._model.copper(net, layer)

    def tracks(self, net=None, layer=None):
        return tuple(Track(t.net, t.layer, t.width, tuple(t.points)) for t in self._model.tracks
                     if (net is None or t.net == net) and (layer is None or t.layer == layer))

    def vias(self, net=None):
        return tuple(Via(v.net, v.x, v.y, v.drill, max(v.diameter.values()), tuple(v.layers)) for v in self._model.vias
                     if net is None or v.net == net)
