"""The board as plain data, read from a small board with one of each thing, and no KiCad object outside cuprum/ingest."""
import math
import re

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
    one, two, hole = board.footprint("J1").pads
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


def test_kicad_objects_stay_in_the_readers():
    for path in (REPO / "cuprum").rglob("*.py"):
        if "ingest" not in path.relative_to(REPO).parts:
            text = path.read_text()
            assert "pcbnew" not in text and not re.search(r"\.Get[A-Z]\w+\(|\.IsOnLayer\(", text), path
