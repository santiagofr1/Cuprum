"""The own reader of board files against KiCad's library, which KiCad 11 removes: the same copper, pads, vias, openings and stackup.

Skipped where that library is not installed. Curves are compared finer than in use, so that only the geometry counts."""
import pytest

from boards_common import BOARDS
from cuprum.model.encode import pack, unpack
from cuprum.ingest.kicad_files import load, shapes
from parity import differences
from pcb_text import edges, footprint, line, rect, track, via, write_board

NAMES = sorted(p.parent.name for p in BOARDS.glob("*/*.kicad_pcb"))


@pytest.fixture(scope="module")
def reference():
    return pytest.importorskip("pcbnew_reference", exc_type=ImportError).load


@pytest.fixture(autouse=True)
def fine(monkeypatch):
    monkeypatch.setattr(shapes, "MAX_ERROR", 0.0003)
    monkeypatch.setattr(shapes, "MAX_QUADS", 256)


@pytest.mark.parametrize("name", NAMES)
def test_test_boards(reference, name):
    path = BOARDS / name / f"{name}.kicad_pcb"
    assert differences(reference(path), load(path)) == []


CU, ALL = '(layers "F.Cu" "F.Mask")', '(layers "*.Cu" "*.Mask")'
PADS = {
    "rect": f'smd rect (at 1 0.5 {{a}}) (size 2 1) {CU} (net "A")',
    "offset": f'smd rect (at 1 0.5 {{a}}) (size 2 1) (drill (offset 0.4 0.1)) {CU} (net "A")',
    "oval": f'thru_hole oval (at 1 0.5 {{a}}) (size 2 1.2) (drill oval 1.4 0.6 (offset 0.1 0)) {ALL} (net "A")',
    "roundrect": f'smd roundrect (at 1 0.5 {{a}}) (size 2 1) {CU} (roundrect_rratio 0.3) (solder_mask_margin 0.07) (net "A")',
    "chamfered": f'smd roundrect (at 1 0.5 {{a}}) (size 2 1) {CU} (roundrect_rratio 0.1) (chamfer_ratio 0.3) (chamfer top_left bottom_right)'
                 ' (net "A")',
    "trapezoid": f'smd trapezoid (at 1 0.5 {{a}}) (size 2 1) (rect_delta 0.4 0) {CU} (net "A")',
    "trapezoid 2": f'smd trapezoid (at 1 0.5 {{a}}) (size 2 1) (rect_delta 0 0.5) {CU} (net "A")',
    "custom": f'smd custom (at 1 0.5 {{a}}) (size 0.5 0.5) {CU} (options (clearance outline) (anchor rect)) (primitives'
              ' (gr_poly (pts (xy 0 0) (xy 2 0) (xy 2 1) (xy 1 1.5)) (width 0.1) (fill yes)) (gr_line (start 0 0) (end -1 -1) (width 0.3))'
              ' (gr_rect (start -1 0.5) (end -0.5 1.2) (width 0) (fill yes)) (gr_circle (center 2 2) (end 2.5 2) (width 0.1) (fill no))'
              ' (gr_arc (start -1 -1) (mid -1.3 -0.3) (end -1 0.5) (width 0.2))) (net "A")',
    "npth": f'np_thru_hole circle (at 1 0.5 {{a}}) (size 1 1) (drill 1) {ALL}',
    "edge": 'connect rect (at 1 0.5 {a}) (size 2 1) (layers "F.Cu" "F.Mask") (net "A")',
    "only mask": 'smd circle (at 1 0.5 {a}) (size 2 2) (layers "F.Mask")',
    "per layer": f'thru_hole circle (at 1 0.5 {{a}}) (size 1.5 1.5) (drill 0.7) {ALL} (net "A") (padstack (mode front_inner_back)'
                 ' (layer "Inner" (shape rect) (size 1.2 1.4)) (layer "B.Cu" (shape roundrect) (size 2 1.8) (roundrect_rratio 0.2)))',
}


def placed_pads(angle, side):
    """One footprint per shape, turned `angle`, on one side."""
    out = []
    for k, (name, pad) in enumerate(PADS.items()):
        text = f'(pad "1" {pad.format(a=(angle + 20) % 360)})'
        if side == "B":
            text = text.replace('"F.', '"B.')
        fp = footprint(f"P{k}", 8 + 9 * (k % 4), 8 + 9 * (k // 4), [text], layer=f"{side}.Cu",
                       extra=f'(solder_mask_margin 0.03) (fp_line (start -1 -2) (end 3 1) (stroke (width 0.1) (type solid)) (layer "{side}.Fab"))'
                             f'(fp_rect (start -2 -2) (end 3 2) (stroke (width 0.05) (type solid)) (fill no) (layer "{side}.CrtYd"))'
                             f'(fp_circle (center 0 0) (end 0.5 0) (stroke (width 0.1) (type solid)) (fill no) (layer "{side}.Mask"))')
        out.append(fp.replace(f"(at {8 + 9 * (k % 4)} {8 + 9 * (k // 4)})", f"(at {8 + 9 * (k % 4)} {8 + 9 * (k // 4)} {angle})", 1))
    return out


@pytest.mark.parametrize("angle,side", [(0, "F"), (30, "F"), (90, "B"), (205, "B")])
def test_every_pad_shape(reference, tmp_path, angle, side):
    path = write_board(tmp_path / "T.kicad_pcb", [*edges(0, 0, 45, 35), *placed_pads(angle, side)], 4)
    assert differences(reference(path), load(path)) == []


ZONE = """(zone (net "G") (layers "F&B.Cu" "In1.Cu") (hatch edge 0.5) (connect_pads (clearance 0.3)) (min_thickness 0.2)
    (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) (polygon (pts (xy 1 1) (arc (start 25 1) (mid 28 10) (end 25 19)) (xy 1 19))))"""
KEEPOUT = """(zone (layers "F.Cu") (hatch edge 0.5) (connect_pads (clearance 0)) (min_thickness 0.2)
    (keepout (tracks allowed) (vias allowed) (pads allowed) (copperpour not_allowed) (footprints allowed)) (fill (thermal_gap 0.5)
    (thermal_bridge_width 0.5)) (polygon (pts (xy 10 10) (xy 14 10) (xy 14 14) (xy 10 14))))"""


@pytest.mark.parametrize("tenting", ["yes", "no"])
def test_tracks_vias_zones_and_outline(reference, tmp_path, tenting):
    items = [
        line((3, 0), (30, 0), "Edge.Cuts"), '(gr_arc (start 30 0) (mid 33 10) (end 30 20) (stroke (width 0.2) (type solid)) (layer "Edge.Cuts"))',
        line((30, 20), (0, 20), "Edge.Cuts"), line((0, 20), (0, 3), "Edge.Cuts"),
        '(gr_arc (start 0 3) (mid 0.8787 0.8787) (end 3 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))',
        '(gr_circle (center 20 15) (end 21.5 15) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts"))',
        footprint("H1", 5, 15, ['(pad "1" thru_hole circle (at 0 0) (size 2 2) (drill 1) (layers "*.Cu" "*.Mask") (net "G"))'],
                  extra='(fp_rect (start 2 -0.5) (end 4 0.5) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts"))'),
        ZONE, KEEPOUT, track((3, 5), (9, 5), 0.4, "F.Cu", "A"), track((3, 6), (9, 6), 0.4, "B.Cu", "A", '(layers "B.Cu" "B.Mask")'),
        track((3, 7), (9, 7), 0.4, "F.Cu", "A", '(layers "F.Cu" "F.Mask") (solder_mask_margin 0.1)'),
        '(arc (start 9 5) (mid 10 6) (end 9 7) (width 0.4) (layer "F.Cu") (net "A"))',
        via(3, 5, 0.8, 0.4, "A"), via(9, 5, 0.8, 0.4, "A", "(tenting (front yes) (back no))"), via(12, 5, 0.8, 0.4, "G"),
        '(via blind (at 15 5) (size 0.6) (drill 0.3) (layers "F.Cu" "In1.Cu") (net "G"))',
        '(via buried (at 17 5) (size 0.6) (drill 0.3) (layers "In1.Cu" "In2.Cu") (net "A"))',
        '(via micro (at 19 5) (size 0.4) (drill 0.1) (layers "In2.Cu" "B.Cu") (net "A"))',
        '(via (at 21 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (padstack (mode front_inner_back) (layer "Inner" (size 0.9))'
        ' (layer "B.Cu" (size 1.1))) (net "A"))',
        rect((22, 8), (24, 9), "F.Mask"), line((22, 11), (24, 12), "B.Mask", 0.3)]
    path = write_board(tmp_path / "T.kicad_pcb", items, 4, {"In1.Cu": "GND plane"},
                       setup=f"(pad_to_mask_clearance 0.05) (tenting (front {tenting}) (back no))")
    a, b = reference(path), load(path)
    assert differences(a, b) == []
    assert len(b.vias) == 7 and b.layer_names[1] == "GND plane" and not b.copper("G", "GND plane").is_empty
    assert len(b.outline.interiors) == 2


def test_an_open_outline_gives_the_rectangle_around_it(reference, tmp_path):
    path = write_board(tmp_path / "T.kicad_pcb", edges(0, 0, 10, 8)[:3])
    a, b = reference(path), load(path)
    assert b.outline.bounds == pytest.approx(a.outline.bounds, abs=0.06) and b.bbox == pytest.approx(a.bbox)
    assert not b.outline_closed and not unpack(*pack(b)).outline_closed
    assert load(write_board(tmp_path / "C.kicad_pcb", edges(0, 0, 10, 8))).outline_closed
