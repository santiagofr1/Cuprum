"""Cells refined around the heated parts (#173): the result of the default grid does not depend on the mesh."""
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import LineString, box
from shapely.ops import unary_union

from cuprum.solvers import thermal as th
from cuprum.solvers import thermal_board as tb


def small_part(x=20.13, y=20.21):
    """A board of 40 x 40 mm with a part whose pads (0.3 x 0.6 mm) and tracks (0.25 mm) are narrower than the 0.5 mm grid."""
    pads = [box(x + dx - 0.15, y + dy - 0.3, x + dx + 0.15, y + dy + 0.3) for dx in (-0.95, 0, 0.95) for dy in (-1.1, 1.1)]
    tracks = [LineString([(p.centroid.x, p.centroid.y), (p.centroid.x, p.centroid.y + 5 * np.sign(p.centroid.y - y))]).buffer(0.125)
              for p in pads]
    copper = {"F.Cu": unary_union(pads + tracks), "B.Cu": box(0, 0, 0.01, 0.01)}
    part = SimpleNamespace(pads=[SimpleNamespace(shapes={"F.Cu": g}, x=g.centroid.x, y=g.centroid.y) for g in pads])
    return SimpleNamespace(bbox=(0, 0, 40, 40), outline=box(0, 0, 40, 40), copper=lambda net, layer: copper[layer],
                           footprint=lambda ref: part, pads=lambda: [], vias=[])


def rise(step, board=None, watts=0.5):
    stack = SimpleNamespace(names=["F.Cu", "B.Cu"], copper_um={"F.Cu": 70.0, "B.Cu": 70.0}, gaps_mm=[1.43])
    res = tb.run_scenario("m", board or small_part(), stack, 1.57, {"U1": watts}, [], None,
                          {"ambient": 25.0, "airflow": "natural", "speed": 0.0}, step=step, copper_loss=False)
    return res.parts["U1"]["t_board"] - 25.0, res


def test_a_part_smaller_than_the_grid_reads_as_on_a_fine_mesh():
    fine = rise(0.125)[0]
    default, res = rise(0.5)
    # not tighter: where thin tracks fall on the cells moves the fine result itself by 3 %
    assert fine * 0.97 < default < fine * 1.06
    assert res.step == 0.5 and res.T["F.Cu"].shape == res.inside.shape      # the maps stay on the grid
    assert res.nodes < 0.1 * rise(0.125)[1].nodes
    assert res.sol.balance_err < 1e-4 and res.balance()["error"] < 1e-4


def test_the_slabs_under_a_heated_face_are_thin_enough(monkeypatch):
    default = rise(0.25)[0]
    monkeypatch.setattr(th, "SLAB_MM", 0.05)
    assert default == pytest.approx(rise(0.25)[0], rel=0.04)


def test_without_refinement_it_read_low(monkeypatch):
    fine = rise(0.125)[0]
    monkeypatch.setattr(tb, "MIN_REFINE_W", 10.0)
    assert rise(0.5)[0] < 0.95 * fine


def test_cells_of_three_sizes_along_a_fin():
    """A fin heated at one end: cells of 4, 2 and 1 pixels in a row give the temperatures of the closed formula."""
    h, t_cu, pixel, board, watts = 10.0, 70e-6, 0.25, 1.6e-3, 0.5
    ny, nx = 40, 400
    q = np.zeros((ny, nx))
    q[:, :4] = watts / (ny * 4)
    side = np.full((ny // 4, nx // 4), 4)
    side[:, 10:25], side[:, 25:40] = 2, 1
    m = th.Model(pixel, np.ones((ny, nx), bool), [t_cu], [np.ones((ny, nx))], [], board, [q], 25.0, block=4, side=side)
    sol = th.solve(m, radiation=False, h_fixed=h)
    sheet = th.K_CU * t_cu + th.K_FR4_XY * board
    mm, length, w = np.sqrt(2 * h / sheet), nx * pixel * 1e-3, ny * pixel * 1e-3
    x = (np.arange(nx) + 0.5) * pixel * 1e-3 - 0.5e-3           # from the centre of the heated cells
    exact = watts * np.cosh(mm * (length - 0.5e-3 - x)) / (sheet * w * mm * np.sinh(mm * length))
    assert np.allclose(sol.T[0].mean(axis=0)[8:] - 25, exact[8:], rtol=0.01)
    assert sol.q_out == pytest.approx(watts, rel=1e-9)
    assert np.ptp(sol.T[0], axis=0).max() < 0.02 * sol.T[0].max()      # straight across the change of size


def test_refinement_goes_to_the_hottest_parts_first(monkeypatch):
    first, second = small_part(10.0, 10.0).footprint("U1"), small_part(30.0, 30.0).footprint("U1")
    board = small_part()
    board.footprint = {"U1": first, "U2": second, "R9": second}.get
    grid = tb.grid_for(board)
    inside = grid.raster(board.outline)
    monkeypatch.setattr(tb, "MIN_EXTRA", 3000)          # room for one part
    monkeypatch.setattr(tb, "EXTRA_SHARE", 0.0)
    cuts, left = tb.refined_cells(board, grid, inside, {"U2": 0.5, "U1": 1.0, "R9": 0.001}, 4)
    assert left == ["U2"] and cuts[grid.cell(10, 10)] == 4 and cuts[grid.cell(30, 30)] == 1
