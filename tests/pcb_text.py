"""Small boards written as KiCad 10 text, for tests that need one particular shape on an otherwise empty board."""
from pathlib import Path

from mini_board import LAYERS


def line(a, b, layer, width=0.1):
    return f'(gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (stroke (width {width}) (type default)) (layer "{layer}"))'


def rect(a, b, layer):
    return (f'(gr_rect (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (stroke (width 0) (type solid)) (fill yes) (layer "{layer}"))')


def edges(x0, y0, x1, y1):
    c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return [line(a, b, "Edge.Cuts") for a, b in zip(c, c[1:] + c[:1])]


def track(a, b, width, layer, net="", extra=""):
    return f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {width}) {extra or f"(layer {chr(34)}{layer}{chr(34)})"} (net "{net}"))'


def via(x, y, size, drill, net="", extra=""):
    return f'(via (at {x} {y}) (size {size}) (drill {drill}) (layers "F.Cu" "B.Cu") {extra} (net "{net}"))'


def footprint(ref, x, y, pads, attr="smd", layer="F.Cu", extra=""):
    return (f'(footprint "Test:{ref}" (layer "{layer}") (at {x} {y}) (property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab") (hide yes) '
            f'(effects (font (size 1 1) (thickness 0.15)))) (property "Value" "{ref}" (at 0 0 0) (layer "F.Fab") (hide yes) '
            f'(effects (font (size 1 1) (thickness 0.15)))) (attr {attr}) {extra} {" ".join(pads)})')


def write_board(path, items=(), layers=2, names=None, setup=""):
    """A .kicad_pcb (and an empty .kicad_pro) at `path` with these items. `names`: {standard copper layer: name of the board}."""
    path = Path(path)
    text = LAYERS
    if layers == 4:
        text = text.replace('(2 "B.Cu" signal)', '(4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal)')
    for std, name in (names or {}).items():
        text = text.replace(f'"{std}" signal)', f'"{std}" signal "{name}")')
    path.write_text(f'(kicad_pcb (version 20260206) (generator "cuprum-tests") (generator_version "10.0")\n'
                    f'  (general (thickness 1.6) (legacy_teardrops no))\n  (paper "A4")\n  {text}\n'
                    f'  (setup (pad_to_mask_clearance 0) {setup})\n  ' + "\n  ".join(items) + "\n)\n", encoding="utf-8")
    path.with_suffix(".kicad_pro").touch(exist_ok=True)
    return path
