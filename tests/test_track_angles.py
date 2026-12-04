"""Track corners on synthetic boards: chamfered tees are fine, tracks ending on the middle of another one count."""
import sys

import pytest

sys.path.append("/usr/lib/python3/dist-packages")
pcbnew = pytest.importorskip("pcbnew")

from cuprum.checks.integrity import track_corners  # noqa: E402

TRUNK = [((0, 0), (10, 0)), ((10, 0), (20, 0))]
WHOLE = [((0, 0), (20, 0))]


def corners(segments):
    board = pcbnew.BOARD()
    net = pcbnew.NETINFO_ITEM(board, "/N")
    board.Add(net)
    point = lambda p: pcbnew.VECTOR2I(pcbnew.FromMM(50 + p[0]), pcbnew.FromMM(50 + p[1]))
    for a, b in segments:
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(point(a))
        t.SetEnd(point(b))
        t.SetWidth(pcbnew.FromMM(0.4))
        t.SetLayer(pcbnew.F_Cu)
        t.SetNet(net)
        board.Add(t)
    return [(kind, round(x - 50, 2), round(y - 50, 2)) for kind, _net, _layer, x, y in track_corners(board)]


@pytest.mark.parametrize("trunk", [TRUNK, WHOLE], ids=["split trunk", "ending on the middle"])
def test_a_45_degree_branch_off_a_straight_track_is_fine(trunk):
    assert corners(trunk + [((10, 0), (14, 4))]) == []
    assert corners(trunk + [((10, 0), (14, 4)), ((10, 0), (6, 4))]) == []       # chamfered on both sides


@pytest.mark.parametrize("trunk", [TRUNK, WHOLE], ids=["split trunk", "ending on the middle"])
def test_a_square_branch_is_reported_once(trunk):
    assert corners(trunk + [((10, 0), (10, 5))]) == [("right", 10, 0)]


@pytest.mark.parametrize("trunk", [TRUNK, WHOLE], ids=["split trunk", "ending on the middle"])
def test_a_sharper_branch_is_acute(trunk):
    assert corners(trunk + [((10, 0), (20, 3))]) == [("acute", 10, 0)]


def test_plain_corners():
    assert corners([((0, 0), (10, 0)), ((10, 0), (10, 5))]) == [("right", 10, 0)]
    assert corners([((0, 0), (10, 0)), ((10, 0), (6, 4))]) == [("acute", 10, 0)]      # 45 degrees with no trunk
    assert corners([((0, 0), (10, 0)), ((10, 0), (14, 4))]) == []
    assert corners(WHOLE + [((10, 3), (10, 8))]) == []                                # does not reach the track
