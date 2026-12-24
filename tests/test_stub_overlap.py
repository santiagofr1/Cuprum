"""A track that ends off the middle of the copper it connects to is not a stub: its round end overlaps it, and KiCad's DRC
calls it connected (tests/validation/geometry.py compares the two on whole boards)."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent / "boards"))

from boardgen.cases import _P  # noqa: E402
from boardgen.project import write_libs  # noqa: E402

from cuprum.checks.routing import NetTracks, dead_ends  # noqa: E402
from cuprum.ingest import load_board  # noqa: E402

PAD = "TestPad_Rect_3x3mm"


def _ends(tmp_path, tracks, vias=()):
    """The (x, y) of the dead ends of /N: two pads, a track between them and `tracks` ([layer, points, width])."""
    p = _P("ends", 60, 40)
    for ref, x in (("J1", 10), ("J2", 40)):
        p.add(ref, "Conn_01x01", PAD, "N", x, 20, nets={"1": "/N"})
    p.track("/N", "F.Cu", [(10, 20), (40, 20)], 0.3)
    for layer, points, width in tracks:
        p.track("/N", layer, points, width)
    for x, y in vias:
        p.via("/N", x, y, 0.8, 0.4)
    p.write(tmp_path)
    write_libs(tmp_path, {PAD})
    board = load_board(tmp_path / "ends" / "ends.kicad_pcb")
    return sorted((round(node[1], 3), round(node[2], 3)) for node, _path, _mm in
                  dead_ends(SimpleNamespace(board=board), NetTracks(board, "/N")))


def test_a_real_dead_end_is_found(tmp_path):
    assert _ends(tmp_path, [("F.Cu", [(25, 20), (25, 28)], 0.3)]) == [(25, 28)]


def test_an_end_just_outside_a_pad_whose_copper_overlaps_it(tmp_path):
    # the pad of J1 ends at y 21.5: the track stops 0.1 mm short of it with a 0.15 mm radius
    assert _ends(tmp_path, [("F.Cu", [(25, 20), (25, 28), (10, 28), (10, 21.6)], 0.3)]) == []


def test_an_end_that_overlaps_another_track_off_its_middle(tmp_path):
    assert _ends(tmp_path, [("F.Cu", [(25, 20), (25, 28), (30, 28), (30, 20.2)], 0.3)]) == []


def test_an_end_on_a_via_that_a_track_of_the_other_side_passes_over(tmp_path):
    tracks = [("F.Cu", [(25, 20), (25, 28)], 0.3), ("B.Cu", [(20, 28.3), (30, 28.3)], 0.3)]
    assert (25, 28) not in _ends(tmp_path, tracks, vias=[(25, 28)])


def test_an_end_on_a_via_that_goes_nowhere(tmp_path):
    assert _ends(tmp_path, [("F.Cu", [(25, 20), (25, 28)], 0.3)], vias=[(25, 28)]) == [(25, 28)]
