"""The loss of the via barrels is heat in the board (#35): placed at the via, half in each layer it joins, in the balance."""
import math
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import box

from cuprum.geometry import Grid
from cuprum.solvers import dc
from cuprum.solvers.thermal_board import loss_to_grid


def two_layers(amps, triangles, temperature=None):
    """A strip on F.Cu and one on B.Cu that overlap under one via: all the current goes through its barrel."""
    copper = {"F.Cu": box(0, 0, 11, 2), "B.Cu": box(9, 0, 20, 2)}
    pads = [SimpleNamespace(shapes={"F.Cu": box(0, 0, 1, 2)}, x=0.5, y=1.0),
            SimpleNamespace(shapes={"B.Cu": box(19, 0, 20, 2)}, x=19.5, y=1.0)]
    via = SimpleNamespace(net="N", x=10.0, y=1.0, drill=0.3, layers=("F.Cu", "B.Cu"))
    board = SimpleNamespace(vias=(via,), pads=lambda: [], copper=lambda net, layer: copper[layer])
    stack = dc.Stack(["F.Cu", "B.Cu"], {"F.Cu": 35.0, "B.Cu": 35.0}, [1.5])
    return dc.solve(board, "N", [dc.Injection("in", amps, pads[:1]), dc.Injection("out", -amps, pads[1:])], stack,
                    triangles=triangles, temperature=temperature), stack


def barrel_ohms(temperature=20.0):
    return dc.rho_at(temperature) * 1e3 * 1.5 / (math.pi * 0.3 * dc.PLATING_UM * 1e-3)     # ohm*mm * mm / mm2


@pytest.mark.parametrize("triangles", [False, True], ids=["grid", "mesh"])
def test_barrel_loss_is_i2r_and_goes_half_to_each_layer(triangles):
    res, stack = two_layers(3.0, triangles)
    assert res.via_loss_w == pytest.approx(9 * barrel_ohms(), rel=1e-4)          # I^2 R by hand (the ring of a mesh shares it unevenly)
    assert res.vias[0]["segment_loss_w"] == pytest.approx([res.via_loss_w])
    grid = Grid(0.5, (0, 0, 20, 2))
    inside = np.ones((grid.ny, grid.nx), bool)
    q = [np.zeros(inside.shape), np.zeros(inside.shape)]
    placed, lost = loss_to_grid(res, stack, grid, inside, q)
    assert placed == pytest.approx(res.via_loss_w)
    assert q[0].sum() + q[1].sum() + lost == pytest.approx(res.loss_w, rel=1e-6)
    sheets = [np.zeros(inside.shape), np.zeros(inside.shape)]
    res.vias = []
    loss_to_grid(res, stack, grid, inside, sheets)
    i, j = grid.cell(10, 1)
    for k in (0, 1):
        assert (q[k] - sheets[k])[i, j] == pytest.approx(placed / 2)
        assert (q[k] - sheets[k]).sum() == pytest.approx(placed / 2)


@pytest.mark.parametrize("triangles", [False, True], ids=["grid", "mesh"])
def test_barrel_resistance_follows_the_temperature(triangles):
    grid = two_layers(3.0, triangles)[0].grid
    T = {n: np.full((grid.ny, grid.nx), t) for n, t in (("F.Cu", 100.0), ("B.Cu", 60.0))}
    res, _ = two_layers(3.0, triangles, temperature=T)
    assert res.via_loss_w == pytest.approx(9 * barrel_ohms(80.0), rel=1e-4)


def test_a_via_outside_the_outline_is_lost_not_placed():
    res, stack = two_layers(3.0, False)
    grid = Grid(0.5, (0, 0, 20, 2))
    inside = np.zeros((grid.ny, grid.nx), bool)
    q = [np.zeros(inside.shape), np.zeros(inside.shape)]
    placed, lost = loss_to_grid(res, stack, grid, inside, q)
    assert placed == 0 and lost == pytest.approx(res.loss_w, rel=1e-6) and not q[0].any()
