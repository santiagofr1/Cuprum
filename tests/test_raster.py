"""Copper rasterized on a grid: what lies inside a hole of another polygon stays, whatever the order they come in."""
import itertools

import pytest
from scipy.ndimage import label
from shapely.affinity import rotate
from shapely.geometry import LineString, MultiPolygon, Point, box
from shapely.ops import unary_union

from cuprum.geometry import Grid

PLANE = box(0, 0, 40, 40).difference(box(10, 10, 30, 30))
RING = box(12, 12, 28, 28).difference(box(16, 16, 24, 24))
ISLAND = box(18, 18, 22, 22)


@pytest.mark.parametrize("order", list(itertools.permutations((PLANE, RING, ISLAND))))
def test_islands_inside_a_hole_are_copper(order):
    grid = Grid(None, 0.5, (0, 0, 40, 40))
    mask = grid.raster(MultiPolygon(list(order)))
    for x, y, copper in ((5, 20, True), (11, 20, False), (14, 20, True), (17, 20, False), (20, 20, True)):
        assert mask[grid.cell(x, y)] == copper, (x, y)
    assert mask.sum() * 0.25 == pytest.approx(PLANE.area + RING.area + ISLAND.area, rel=0.06)


@pytest.mark.parametrize("step", [0.5, 0.2, 0.1])
@pytest.mark.parametrize("width", [1.0, 2.0, 5.0])
def test_a_track_keeps_its_width(step, width):
    """Averaged over its position on the grid, a strip has the cells of its real width: drawing its border too made it a cell wider."""
    grid = Grid(None, step, (0, 0, 20, 10))
    found = [grid.raster(box(1, 3 + d * step, 19, 3 + d * step + width))[:, grid.cell(10, 0)[1]].sum() * step
             for d in (0.05, 0.25, 0.45, 0.65, 0.85)]
    assert sum(found) / len(found) == pytest.approx(width, abs=0.3 * step)


def test_holes_do_not_eat_the_copper_around_them():
    """A ground pour full of clearances keeps its area."""
    holes = [Point(x + 0.03, y + 0.07).buffer(0.8) for x in range(2, 40, 3) for y in range(2, 40, 3)]
    pour = box(0, 0, 41, 41).difference(unary_union(holes))
    grid = Grid(None, 0.2, (0, 0, 41, 41))
    assert grid.raster(pour).sum() * 0.04 == pytest.approx(pour.area, rel=0.01)


@pytest.mark.parametrize("angle", [0, 17, 30, 45, 60, 90])
@pytest.mark.parametrize("width", [0.1, 0.15, 0.2, 0.25, 0.3, 0.4])
def test_a_narrow_track_is_not_cut(angle, width):
    """At any angle, the cells of a track join by their sides from end to end, even when it is thinner than a cell."""
    track = rotate(LineString([(-8, 0.07), (8, 0.07)]), angle, origin=(0, 0)).buffer(width / 2)
    mask = Grid(None, 0.2, (-10, -10, 10, 10)).raster(track)
    assert label(mask)[1] == 1
