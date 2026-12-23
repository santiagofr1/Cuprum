"""The board as plain data, read from a small board with one of each thing, and no KiCad object outside cuprum/ingest."""
import math

import pytest
from shapely.geometry import Point, box

from boards_common import REPO
from cuprum.ingest import load_board
from pcb_text import edges, footprint, track, via, write_board

ZONE = """(zone (net "GND") (layers "In1.Cu") (hatch edge 0.5) (connect_pads yes (clearance 0.3)) (min_thickness 0.2)
    (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) (polygon (pts (xy 2 2) (xy 18 2) (xy 18 12) (xy 2 12))))"""


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    pads = ['(pad "1" smd rect (at -1 0) (size 1 2) (layers "F.Cu" "F.Mask") (net "A"))',
            '(pad "2" thru_hole oval (at 1 0) (size 1.2 2) (drill oval 0.6 1.4) (layers "*.Cu" "*.Mask") (net "GND"))',
            '(pad "" np_thru_hole circle (at 0 3) (size 1 1) (drill 1) (layers "*.Cu" "*.Mask"))']
    items = [*edges(0, 0, 30, 20), ZONE, footprint("J1", 25, 10, pads, "through_hole"),
             track((5, 5), (10, 5), 0.5, "F.Cu", "A"),
             '(arc (start 10 5) (mid 12 7) (end 10 9) (width 0.5) (layer "F.Cu") (net "A"))',
             via(5, 5, 0.6, 0.3, "A"), '(via blind (at 15 5) (size 0.5) (drill 0.2) (layers "F.Cu" "In1.Cu") (net "GND"))']
    return load_board(write_board(tmp_path_factory.mktemp("b") / "T.kicad_pcb", items, 4, {"F.Cu": "Top"}))


def test_layers_nets_and_outline(board):
    assert [(l.name, l.std) for l in board.layers] == [("Top", "F.Cu"), ("In1.Cu", "In1.Cu"), ("In2.Cu", "In2.Cu"), ("B.Cu", "B.Cu")]
    assert set(board.nets) == {"A", "GND"}
    assert board.outline.area == pytest.approx(600) and board.bbox == pytest.approx((-0.05, -0.05, 30.05, 20.05))


def test_tracks_and_vias(board):
    straight, arc = sorted(board.tracks, key=lambda t: t.mid is not None)
    assert straight.mid is None and straight.length == pytest.approx(5)
    assert arc.length == pytest.approx(2 * math.pi, rel=1e-2) and arc.shape().area == pytest.approx(math.pi + math.pi / 16, rel=0.02)
    through, blind = sorted(board.vias, key=lambda v: v.x)
    assert through.layers == ("Top", "In1.Cu", "In2.Cu", "B.Cu") and blind.layers == ("Top", "In1.Cu")


def test_pads(board):
    hole, one, two = sorted(board.footprint("J1").pads, key=lambda p: p.number)
    assert (one.id, one.kind, one.layers, one.plated_hole) == ("J1.1", "smd", ("Top",), False)
    assert one.shapes["Top"].equals(box(23.5, 9, 24.5, 11))
    assert two.plated_hole and sorted(two.drill) == [0.6, 1.4] and len(two.layers) == 4 and set(two.openings) == {"Top", "B.Cu"}
    assert hole.kind == "npth" and not hole.plated_hole and hole.net == ""


def test_copper_is_worked_out_once(board):
    copper = board.copper("A", "Top")
    assert board.copper("A", "Top") is copper
    assert copper.contains(Point(5.2, 5)) and copper.contains(Point(24, 10)) and not copper.contains(Point(26, 10))
    assert not board.copper("A", "Top", pads=False).intersects(Point(24, 10))
    assert board.copper("A", "B.Cu", vias=False).is_empty and not board.copper("A", "B.Cu").is_empty
    assert set(board.copper_by_net("In1.Cu")) == {"A", "GND"}
    every = board.copper(None, "Top")
    assert every.area >= copper.area + board.copper("GND", "Top").area - 1e-9


def test_the_pour_keeps_its_clearance(board):
    pour = board.copper("GND", "In1.Cu", pads=False, vias=False)
    assert pour.distance(Point(5, 5)) == pytest.approx(0.6, abs=0.01)        # ring 0.3 + clearance 0.3
    assert pour.contains(Point(15, 5))


def test_nothing_uses_the_library_kicad_11_removes():
    for path in (REPO / "cuprum").rglob("*.py"):
        text = path.read_text().replace('"pcbnew.DRCTool.runDRC"', "")     # the name of an action of the editor (kicad.py)
        assert "pcbnew" not in text, path


def test_copper_drawn_as_a_graphic(tmp_path):
    """Two pads joined by a drawn rectangle: it carries current like a track, also after a snapshot. Without a net it is loose copper."""
    from cuprum.model.encode import pack, unpack
    from cuprum.solvers import dc
    bar = ('(gr_rect (start 5 9) (end 25 11) (stroke (width 0) (type solid)) (fill yes) (layer "F.Cu") (net "A"))')
    loose = '(gr_text "AB" (at 15 4 0) (layer "F.Cu") (effects (font (size 2 2) (thickness 0.3))))'
    pads = [f'(pad "{n}" smd rect (at {x} 0) (size 2 2) (layers "F.Cu" "F.Mask") (net "A"))' for n, x in ((1, 0), (2, 20))]
    path = write_board(tmp_path / "T.kicad_pcb", edges(0, 0, 30, 20) + [bar, loose, footprint("J1", 5, 10, pads)])
    read = load_board(path)
    for board in (read, unpack(*pack(read))):
        assert board.copper("A", "F.Cu").area == pytest.approx(22 * 2)
        assert board.copper("", "F.Cu").bounds == pytest.approx((13, 2.3, 17, 5.7)) and "" not in board.copper_by_net("F.Cu")
        stack = dc.Stack.from_board(board, {"F.Cu": 35})
        ends = [dc.Injection(i, a, [p for p in board.pads() if p.id == i]) for i, a in (("J1.1", 1.0), ("J1.2", -1.0))]
        res = dc.solve(board, "A", ends, stack)
        assert not res.errors and abs(res.drops[1]["mv"]) == pytest.approx(1.72e-8 * 18e-3 / (2e-3 * 35e-6) * 1e3, rel=0.05)
