"""BoardModel from the text of a .kicad_pcb file of KiCad 10 (older files reach here already converted by kicad-cli).

In the file every item names its layers by KiCad's own names; pads and drawings of a footprint are written from its origin before turning it,
and their angles already include its rotation. Footprints on the back are written as they are seen through the board, so they need no mirror."""

from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from ...model.board import BoardModel, Drawing, Footprint, Layer, Pad, Track, Via, Zone
from .stackup import read_stackup
from .sexpr import atom, child, children, flag, number, parse, point
from .shapes import around, closed_areas, drawing, drawing_bounds, grow, line_of, pad_outline, placed, points_of, polygon, turned

KINDS = {"smd": "smd", "thru_hole": "pth", "np_thru_hole": "npth", "connect": "edge"}
SIDES = {"F.Cu": ("F.Mask", "front"), "B.Cu": ("B.Mask", "back")}
OLDEST = 20260206                       # file version of KiCad 10.0
TOUCH = 0.005                           # courtyards may touch: KiCad takes this off before comparing them
CHAR_WIDTH = 1.0                        # of a letter, in heights: on the wide side, see _text_box
CONNECT = {"0": "none", "1": "thermal", "2": "solid", "3": "tht"}       # (zone_connect N) of a footprint or a pad
ZONE_CONNECT = {"yes": "solid", "no": "none", "thru_hole_only": "tht"}  # (connect_pads X ...); without a word: thermal
THERMAL_MM = 0.5                        # gap and spoke width of a zone that does not write them


def _depth(std):
    return -1 if std == "F.Cu" else 10 ** 6 if std == "B.Cu" else int(std[2:-3])


def _named_layers(node):
    """Names in (layer X) or (layers X Y ...), with the groups KiCad writes as patterns."""
    c = child(node, "layers") or child(node, "layer") or []
    return [n for n in c[1:] if isinstance(n, str)]


def _on(names, layer):
    """Is `layer` among the names? "*.Cu" is every copper layer, "F&B.Mask" both sides."""
    ext = layer.split(".", 1)[1]
    return layer in names or f"*.{ext}" in names or (layer[:2] in ("F.", "B.") and f"F&B.{ext}" in names)


class _Reader:
    def __init__(self, root):
        self.root = root
        table = [l for l in child(root, "layers")[1:] if l[1].endswith(".Cu")]
        self.names = {l[1]: (l[3] if len(l) > 3 else l[1]) for l in sorted(table, key=lambda l: _depth(l[1]))}      # std -> name, in stack order
        setup = child(root, "setup") or []
        self.mask_margin = number(setup, "pad_to_mask_clearance", 0.0)
        tenting = child(setup, "tenting") or []
        self.tented = {side: flag(tenting, side) for side in ("front", "back")}
        self.nets = {}

    def net(self, node):
        name = atom(node, "net", "")
        if name and name not in self.nets:
            self.nets[name] = len(self.nets) + 1
        return name

    def copper_layers(self, node):
        names = _named_layers(node)
        return [std for std in self.names if _on(names, std)]

    def _margin(self, own, size):
        """Mask expansion, never shrinking an opening below nothing."""
        return max(own, -size / 2)

    # ---- tracks and vias ----
    def track(self, node):
        layers = _named_layers(node)
        width = number(node, "width")
        std = next(l for l in layers if l in self.names)
        opened = std in SIDES and SIDES[std][0] in layers
        margin = self._margin(number(node, "solder_mask_margin", self.mask_margin), width)
        return Track(self.net(node), self.names[std], point(node, "start"), point(node, "end"), width, point(node, "mid"),
                     margin if opened else None)

    def via(self, node):
        size, stds = number(node, "size"), list(self.names)
        top, bottom = (stds.index(l) for l in _named_layers(node))
        span = stds[min(top, bottom):max(top, bottom) + 1]
        sizes = {std: size for std in span}
        for std, extra in self._padstack(node, span).items():
            sizes[std] = number(extra, "size", size)
        own = child(node, "tenting") or []
        opened = {}
        for std, (_mask, side) in SIDES.items():
            covered = {"yes": True, "no": False}.get(atom(own, side), self.tented[side])
            if std in span and not covered:
                opened[self.names[std]] = self._margin(self.mask_margin, sizes[std])
        return Via(self.net(node), *point(node, "at"), number(node, "drill", 0.0), {self.names[s]: d for s, d in sizes.items()}, opened)

    @staticmethod
    def _padstack(node, stds):
        """{copper layer: node with its own shape} of a pad or a via that is not the same on every layer."""
        out = {}
        for l in children(child(node, "padstack") or [], "layer"):
            for std in (s for s in stds if s not in ("F.Cu", "B.Cu")) if l[1] == "Inner" else (l[1],):
                if std in stds:
                    out[std] = l
        return out

    # ---- zones ----
    def zone(self, node):
        filled = {std: [] for std in self.copper_layers(node)}
        for f in children(node, "filled_polygon"):
            std = atom(f, "layer")
            if std in filled:
                filled[std].append(polygon(points_of(f)))
        joins = child(node, "connect_pads") or []
        mode = next((v for v in joins[1:] if isinstance(v, str)), "")
        fill = child(node, "fill") or []
        drawn = [polygon(points_of(p)) for p in children(node, "polygon")]      # the first one; the others are its holes
        outline = drawn[0].difference(unary_union(drawn[1:])) if len(drawn) > 1 else drawn[0] if drawn else Polygon()
        return Zone(self.net(node), {self.names[s]: unary_union(p) for s, p in filled.items()}, ZONE_CONNECT.get(mode, "thermal"),
                    number(fill, "thermal_gap", THERMAL_MM), number(fill, "thermal_bridge_width", THERMAL_MM), outline)

    # ---- footprints ----
    def pad(self, ref, node, fp_at, fp_angle, fp_margin, fp_connect=None):
        _, number_, kind, shape = node[:4]
        at = child(node, "at")
        angle = float(at[3]) if len(at) > 3 else 0.0
        offset = turned((float(at[1]), float(at[2])), fp_angle)
        pos = (round(fp_at[0] + offset[0], 6), round(fp_at[1] + offset[1], 6))          # KiCad counts in nanometres
        size = child(node, "size")
        size = (float(size[1]), float(size[2]))
        hole = [float(v) for v in (child(node, "drill") or [])[1:] if isinstance(v, str) and v != "oval"]
        drill = (hole[0], hole[-1]) if hole else (0.0, 0.0)
        stds = self.copper_layers(node)
        own = self._padstack(node, stds)

        def outline(std):
            layer = own.get(std)
            src = node if layer is None else layer
            dims = child(src, "size")
            dims = size if dims is None else (float(dims[1]), float(dims[2]))
            shift = point(src, "offset") if layer is not None else point(child(node, "drill") or [], "offset")
            g = pad_outline(atom(src, "shape", shape) if layer is not None else shape, dims, src, node)
            return placed(g, shift, 0) if shift else g

        def settle(g):
            return placed(g, pos, angle)
        shapes = {std: outline(std) for std in stds}
        margin = self._margin(number(node, "solder_mask_margin", fp_margin), min(size)) if stds else 0.0    # without copper: as drawn
        layers = _named_layers(node)
        openings = {self.names[std]: settle(grow(shapes[std] if std in shapes else outline(std), margin))
                    for std, (mask, _side) in SIDES.items() if std in self.names and _on(layers, mask)}
        if not stds or kind == "np_thru_hole":
            number_ = ""                                    # KiCad keeps no number on them
        own_connect = CONNECT.get(atom(node, "zone_connect", ""), fp_connect)       # the pad's own wins over the footprint's
        return Pad(ref, number_, self.net(node), KINDS[kind], *pos, size, drill, {self.names[s]: settle(g) for s, g in shapes.items()}, openings,
                   own_connect, number(node, "thermal_gap"), number(node, "thermal_bridge_width"), number(node, "die_length", 0.0))

    def footprint(self, node):
        at = child(node, "at")
        pos, angle = (float(at[1]), float(at[2])), float(at[3]) if len(at) > 3 else 0.0
        fields = {p[1]: p for p in children(node, "property")}
        text = lambda name: fields[name][2] if name in fields else ""
        side = atom(node, "layer")[0]
        drawings = [d for d in node[1:] if type(d) is list and d[0].startswith("fp_")]
        shapes = [d for d in drawings if not d[0].startswith("fp_text")]
        on = lambda layer, items: [d for d in items if _on(_named_layers(d), layer)]
        margin = number(node, "solder_mask_margin", self.mask_margin)
        connect = CONNECT.get(atom(node, "zone_connect", ""))
        yard = [line_of(d) for d in on(f"{side}.CrtYd", shapes)]
        area = closed_areas([l for l in yard if l]) if yard else None
        return Footprint(text("Reference"), text("Value"), node[1], side, *pos, "smd" in (child(node, "attr") or []),
                         tuple(self.pad(text("Reference"), p, pos, angle, margin, connect) for p in children(node, "pad")),
                         placed(area.buffer(-TOUCH, join_style="mitre"), pos, angle) if area else Polygon(),
                         around([b for d in on(f"{side}.Fab", shapes) if (b := drawing_bounds(d, pos, angle))]),
                         bool(on("F.SilkS", drawings) or on("B.SilkS", drawings)))

    # ---- drawings on copper and on the solder mask ----
    def placements(self):
        """(node, prefix of its drawings, origin, angle) of the board itself and of every footprint."""
        yield self.root, "gr", (0, 0), 0.0
        for fp in children(self.root, "footprint"):
            at = child(fp, "at")
            yield fp, "fp", (float(at[1]), float(at[2])), float(at[3]) if len(at) > 3 else 0.0

    def drawn(self, layer):
        """(net, area) of every shape and text drawn on a layer, by the board and by its footprints."""
        for node, prefix, at, angle in self.placements():
            for d in node[1:]:
                if type(d) is not list or not _on(_named_layers(d), layer):
                    continue
                if d[0] in (f"{prefix}_text", f"{prefix}_text_box", "property"):
                    if not flag(d, "hide"):
                        yield "", placed(_text_box(d, -angle), at, angle)
                elif d[0].startswith(f"{prefix}_"):
                    yield self.net(d), placed(drawing(d), at, angle)

    def copper_drawings(self):
        return tuple(Drawing(net, name, g) for std, name in self.names.items() for net, g in self.drawn(std) if not g.is_empty)

    def mask_area(self, mask):
        """What is drawn on a mask layer: shapes, texts and zones of the board and of its footprints."""
        parts = [g for _net, g in self.drawn(mask)]
        for node, *_ in self.placements():                  # the points of a zone are on the board also inside a footprint
            for z in children(node, "zone"):
                if _on(_named_layers(z), mask) and child(z, "keepout") is None:
                    fill = [polygon(points_of(f)) for f in children(z, "filled_polygon") if atom(f, "layer") == mask]
                    parts.extend(fill or [polygon(points_of(p)) for p in children(z, "polygon")])
        return unary_union(parts)

    # ---- board ----
    def edges(self):
        """[(drawing, origin, angle)] on Edge.Cuts, of the board and of its footprints."""
        found = [(d, at, angle) for node, prefix, at, angle in self.placements() for d in node[1:]
                 if type(d) is list and d[0].startswith(f"{prefix}_") and _on(_named_layers(d), "Edge.Cuts")]
        return [e for e in found if line_of(e[0])]

    def outline(self):
        """(polygon, bounds, closed). An outline that does not close gives the rectangle around it."""
        lines, boxes = [], []
        for d, at, angle in self.edges():
            pts, closed = line_of(d)
            lines.append(([(x + at[0], y + at[1]) for x, y in (turned(p, angle) for p in pts)], closed))
            boxes.append(drawing_bounds(d, at, angle))
        if not boxes:
            return Polygon(), (0.0, 0.0, 0.0, 0.0), False
        bounds = around(boxes)
        area = closed_areas(lines)
        closed = area is not None and not area.is_empty
        return (area if closed else box(*bounds)), bounds, closed

    def board(self, min_spokes=2):
        outline, bounds, closed = self.outline()
        footprints = tuple(self.footprint(f) for f in children(self.root, "footprint"))
        tracks = tuple(self.track(t) for t in self.root[1:] if type(t) is list and t[0] in ("segment", "arc"))
        vias = tuple(self.via(v) for v in children(self.root, "via"))
        zones = tuple(self.zone(z) for z in children(self.root, "zone") if child(z, "keepout") is None)
        return BoardModel(layers=tuple(Layer(n, std) for std, n in self.names.items()), nets=self.nets,
                          stackup=read_stackup(child(child(self.root, "setup") or [], "stackup")), bbox=bounds, outline=outline,
                          tracks=tracks, vias=vias, zones=zones, footprints=footprints, drawings=self.copper_drawings(), min_spokes=min_spokes, outline_closed=closed,
                          mask_drawings={self.names[std]: self.mask_area(mask) for std, (mask, _s) in SIDES.items() if std in self.names})


def _text_box(node, turn):
    """The rectangle a text takes, as if its letters were wide and solid: on a mask layer it errs to the side of open copper."""
    font = child(child(node, "effects") or [], "font") or []
    size = child(font, "size")
    h, w = (float(size[1]), float(size[2])) if size else (1.0, 1.0)
    text = node[2] if node[0] == "property" or node[1] in ("user", "reference", "value") else node[1]
    lines = text.split("\n") or [""]
    width, height = max(map(len, lines)) * w * CHAR_WIDTH, len(lines) * h * 1.7
    justify = (child(child(node, "effects") or [], "justify") or [])[1:]
    side = (1 if "left" in justify else -1 if "right" in justify else 0) * (-1 if "mirror" in justify else 1)
    rise = 1 if "top" in justify else -1 if "bottom" in justify else 0
    cx, cy = side * width / 2, rise * height / 2
    at = child(node, "at") or child(node, "start") or ["at", "0", "0"]
    angle = float(at[3]) if len(at) > 3 else 0.0
    return placed(box(cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2), (float(at[1]), float(at[2])), angle + turn)


def read_board(text, min_spokes=2):
    """Raises RuntimeError when the text is not a board this reader knows."""
    try:
        root = parse(text)
    except ValueError as e:
        raise RuntimeError(f"not a KiCad board file ({e})") from e
    if root[0] != "kicad_pcb":
        raise RuntimeError("not a KiCad board file")
    if int(atom(root, "version", "0")) < OLDEST:
        raise RuntimeError("the installed KiCad is older than 10, the first one Cuprum works with")
    return _Reader(root).board(min_spokes)
