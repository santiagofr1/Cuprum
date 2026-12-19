"""The triangular mesh of the copper, the currents solved on it and the cross sections measured on the outline."""
import sys
from pathlib import Path

import numpy as np
import pytest
import shapely
from shapely.geometry import Point, box

sys.path.insert(0, str(Path(__file__).resolve().parent / "validation"))

from accuracy import TRACKS, track  # noqa: E402
from boards_common import copy_into, load_env  # noqa: E402
from cuprum.geometry import Grid  # noqa: E402
from cuprum.solvers import dc  # noqa: E402
from cuprum.solvers.mesh import triangulate  # noqa: E402
from cuprum.solvers.sections import cross_sections  # noqa: E402
from test_phase3 import TOML  # noqa: E402


def mesh_of(geom, extra=(), size=0.3):
    x0, y0, x1, y1 = geom.bounds
    grid = Grid(0.2, (x0 - 1, y0 - 1, x1 + 1, y1 + 1))
    return triangulate(geom, grid, grid.raster(geom), size, extra)


@pytest.fixture(scope="module")
def plane():
    """A 30 x 20 mm plane with clearances and a narrow neck to another piece."""
    holes = [Point(x, y).buffer(0.6) for x in range(3, 28, 3) for y in (4, 9, 14)]
    return shapely.union_all([box(0, 0, 30, 20).difference(shapely.union_all(holes)), box(30, 9.9, 33, 10.1), box(33, 5, 40, 15)])


def test_mesh_covers_the_copper_and_nothing_else(plane):
    points = [(5.0, 1.0), (31.0, 10.0)]
    mesh, numbers = mesh_of(plane, points)
    assert mesh.area.sum() == pytest.approx(plane.area, rel=1e-3) and (mesh.area > 0).all()
    assert mesh.xy[numbers] == pytest.approx(np.array(points), abs=1e-9)
    assert len(mesh.xy) < 0.35 * plane.area / 0.04                          # against one node per cell of 0.2 mm
    linear = 3 * mesh.xy[:, 0] - 2 * mesh.xy[:, 1]
    assert mesh.gradient(linear) == pytest.approx(np.tile([3.0, -2.0], (len(mesh.tri), 1)))
    used = np.unique(mesh.tri)
    assert mesh.smooth(mesh.gradient(linear))[used] == pytest.approx(np.tile([3.0, -2.0], (len(used), 1)))


def test_a_point_finds_its_triangle(plane):
    mesh, _ = mesh_of(plane)
    rng = np.random.default_rng(3)
    xy = rng.uniform((0, 0), (40, 20), (2000, 2))
    inside = shapely.contains_xy(plane.buffer(-0.02), *xy.T)
    t = mesh.at(xy)
    corners = shapely.polygons(mesh.xy[mesh.tri[t[inside]]])
    assert (shapely.distance(corners, shapely.points(xy[inside])) < 1e-6).all() and (t >= 0).all()


@pytest.mark.parametrize("angle,width", TRACKS)
def test_tracks_by_hand(angle, width):
    """Drop, width and current of a track of any width at any angle."""
    drop, by_hand, res, (x, y) = track(angle, width, True)
    assert drop == pytest.approx(by_hand, rel=0.01)
    sec = cross_sections(res.V["F.Cu"], res.edges("F.Cu"), res.Jx["F.Cu"], res.Jy["F.Cu"], res.step, exact=res.exact["F.Cu"])
    cells = np.argwhere(sec.width > 0)
    i, j = cells[np.argmin(np.hypot(*(cells - res.grid.cell(x, y)).T))]
    assert sec.width[i, j] == pytest.approx(width, rel=0.02) and sec.amps[i, j] == pytest.approx(1.0, rel=0.02)


def test_the_grid_is_off_on_narrow_tracks():
    """Why the mesh is the default: what docs/ACCURACY.md says of the grid."""
    for angle, width, least in ((0, 0.25, -0.3), (30, 0.3, 0.5), (45, 0.4, 0.3)):
        drop, by_hand, _res, _ = track(angle, width, False)
        assert (drop / by_hand - 1) / least > 1, (angle, width, drop / by_hand - 1)


def test_mesh_and_grid_agree_on_wide_copper(tmp_path):
    _project, _inp, ctx = load_env(copy_into(tmp_path, "Load", TOML))
    for case in ctx.cases():
        mesh, grid = (dc.solve(ctx.board, case.net, case.injections, ctx.stack, triangles=t) for t in (True, False))
        assert [d["mv"] for d in mesh.drops] == pytest.approx([d["mv"] for d in grid.drops], rel=0.05), case.net
        assert mesh.loss_w == pytest.approx(grid.loss_w, rel=0.05)
        # what goes in comes out, and the loss is the one of the currents and drops
        assert mesh.loss_w == pytest.approx(sum(-d["amps"] * -d["mv"] / 1000 for d in mesh.drops), rel=0.02)
        assert sum(a.sum() for a in mesh.loss_cell.values()) == pytest.approx(mesh.loss_w - mesh.via_loss_w)


def test_hot_copper_conducts_less(tmp_path):
    _project, _inp, ctx = load_env(copy_into(tmp_path, "Load", TOML))
    case = ctx.cases()[0]
    cold, hot = ctx.dc(case), ctx.dc(case, temperature=100.0)
    by_layer = ctx.dc(case, temperature={n: np.full(m.shape, 100.0) for n, m in cold.mask.items()})
    assert hot.drops[1]["mv"] == pytest.approx(cold.drops[1]["mv"] * (1 + dc.ALPHA_CU * 80), rel=1e-6)
    assert by_layer.drops[1]["mv"] == pytest.approx(hot.drops[1]["mv"], rel=1e-9)


def test_grid_on_request(tmp_path):
    from cuprum.config import load_toml, toml_text
    _project, _inp, ctx = load_env(copy_into(tmp_path, "Load", TOML + '\n[run]\nmesh = "grid"\n'))
    assert not ctx.triangles and not ctx.dc(ctx.cases()[1]).flow
    path = tmp_path / "x.toml"
    path.write_text('[run]\nmesh = "grid"\n')
    path.write_text(toml_text(load_toml(path)))
    assert load_toml(path).run == {"mesh": "grid"}
    path.write_text('[run]\nmesh = "other"\n')
    assert load_toml(path).run == {}
