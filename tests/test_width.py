"""Local conductor width on synthetic copper: the width of the conductor, also on its sides."""
import numpy as np
import pytest

from cuprum.solvers.width import local_width

STEP = 0.2


def copper(shape, *rects, holes=()):
    """Mask with the rectangles (row0, row1, col0, col1; ends excluded) set and the holes cleared."""
    m = np.zeros(shape, bool)
    for r0, r1, c0, c1 in rects:
        m[r0:r1, c0:c1] = True
    for r0, r1, c0, c1 in holes:
        m[r0:r1, c0:c1] = False
    return m


def about(mm):
    return pytest.approx(mm, abs=STEP + 1e-9)


def test_uniform_plane_has_its_width_up_to_the_edges():
    m = copper((80, 200), (10, 70, 5, 195))                      # 12 mm wide
    w, edt = local_width(m, STEP)
    for row in (10, 12, 18, 25, 40, 69):                         # 0, 0.4, 1.6 and 3 mm from one edge, middle, other edge
        assert w[row, 100] == about(12), row
    assert w[~m].max() == 0 and edt[10, 100] == 1
    # a true corner stays narrow (no large inscribed disk reaches it); the full width is back within half a width
    assert w[10, 5] < 2 and w[10, 5 + 30] == about(12)


@pytest.mark.parametrize("cells", [3, 8, 15])
def test_straight_track(cells):
    m = copper((40, 120), (10, 10 + cells, 5, 115))
    w, _ = local_width(m, STEP)
    assert w[10:10 + cells, 20:100] == about(cells * STEP)


def test_l_shaped_track():
    m = copper((100, 100), (70, 86, 10, 90), (10, 86, 10, 26))   # two 3.2 mm arms
    w, _ = local_width(m, STEP)
    for cell in [(70, 60), (78, 60), (85, 60), (40, 10), (40, 18), (40, 25)]:
        assert w[cell] == about(3.2), cell


def test_plane_with_a_hole():
    m = copper((80, 300), (10, 70, 5, 295), holes=[(30, 50, 130, 170)])
    w, _ = local_width(m, STEP)
    for row in (10, 19, 29, 50, 60, 69):                         # the two 4 mm sides of the hole
        assert w[row, 150] == about(4), row
    for row in (10, 40, 69):                                     # far from the hole
        assert w[row, 60] == about(12) and w[row, 240] == about(12), row


def test_narrow_track_on_a_wide_plane_keeps_its_width():
    m = copper((80, 200), (10, 70, 5, 100), (36, 44, 100, 180))  # 12 mm plane, 1.6 mm track out of it
    w, _ = local_width(m, STEP)
    for col in (104, 110, 140, 170):
        assert w[36:44, col] == about(1.6), col
    assert w[10, 60] == about(12) and w[40, 60] == about(12)


def test_wide_copper_and_empty_mask():
    m = copper((420, 420), (10, 410, 10, 410))                   # 80 mm square: radii above the exact levels
    w, _ = local_width(m, STEP)
    assert w[10, 210] == pytest.approx(80, rel=0.07) and w[210, 210] == pytest.approx(80, rel=0.07)
    assert local_width(np.zeros((5, 5), bool), STEP)[0].max() == 0
