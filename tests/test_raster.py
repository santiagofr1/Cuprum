"""Copper rasterized on a grid: what lies inside a hole of another polygon stays, whatever the order they come in."""
import itertools

import pytest
from shapely.geometry import MultiPolygon, box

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
