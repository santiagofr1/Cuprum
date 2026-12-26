"""The multigrid path of both solvers, forced with a zero threshold or on a large system, against the direct solve."""
import numpy as np
import pytest
import scipy.sparse as sp
from shapely.geometry import Polygon

from cuprum.model.board import BoardModel, Layer, Track
from cuprum.solvers import dc, linear, thermal


def system(n=40):
    """A grid Laplacian with a leak to ground in every node: symmetric positive definite."""
    one = sp.diags([-np.ones(n - 1), 2 * np.ones(n), -np.ones(n - 1)], [-1, 0, 1])
    A = sp.kronsum(one, one).tocsr() + 0.01 * sp.identity(n * n)
    b = np.zeros(n * n)
    b[n + 1], b[-n - 2] = 1.0, -0.5
    return A.tocsr(), b


def test_thermal_by_conjugate_gradients(monkeypatch):
    A, b = system()
    direct = thermal._linsolve(A, b)
    monkeypatch.setattr(thermal, "CG_THRESHOLD", 0)
    assert np.allclose(thermal._linsolve(A, b), direct, rtol=0, atol=1e-7 * np.abs(direct).max())


def test_a_kept_preconditioner_gives_the_same_and_is_built_again_when_it_no_longer_serves(monkeypatch):
    A, b = system()
    reuse = linear.Reuse()
    linear.solve_spd(A, b, 0, 1e-12, reuse=reuse)
    first = reuse.M
    for leak, kept in ((0.02, True), (100.0, False)):
        B = A + leak * sp.identity(A.shape[0])
        if not kept:                                   # too few iterations for the old one: it falls back to a new one
            monkeypatch.setattr(linear, "MAXITER", 8)
        x = linear.solve_spd(B, b, 0, 1e-12, reuse=reuse)
        assert np.allclose(x, linear.solve_spd(B, b, 10 ** 9, 1e-12), rtol=0, atol=1e-9 * np.abs(x).max())
        assert (reuse.M is first) == kept


def test_a_system_too_ill_conditioned_for_single_precision_is_solved_in_double():
    A, b = system()
    A = (A + 1e40 * sp.identity(A.shape[0])).tocsr()     # beyond the range of single precision
    reuse = linear.Reuse()
    x = linear.solve_spd(A, b, 0, 1e-10, reuse=reuse)
    assert reuse.dtype is None and np.allclose(x, b / 1e40, rtol=1e-6, atol=1e-50)


def test_no_convergence_is_an_error(monkeypatch):
    A, b = system()
    monkeypatch.setattr(linear, "MAXITER", 2)
    with pytest.raises(ValueError, match="did not converge"):
        linear.solve_spd(A, b, 0, rtol=1e-10)


def test_dc_by_conjugate_gradients(monkeypatch):
    board = BoardModel((Layer("F.Cu", "F.Cu"), Layer("B.Cu", "B.Cu")), {"/P": 1}, {}, (0, 0, 40, 20), Polygon(),
                       (Track("/P", "F.Cu", (10, 10), (30, 10), 2),))
    ends = [dc.Injection("in", 5.0, point=(10, 10, "F.Cu")), dc.Injection("out", -5.0, point=(30, 10, "F.Cu"))]
    stack = dc.Stack.from_board(board, {"F.Cu": 70, "B.Cu": 70})
    direct = dc.solve(board, "/P", ends, stack).V["F.Cu"]
    monkeypatch.setattr(dc, "CG_THRESHOLD", 0)
    iterative = dc.solve(board, "/P", ends, stack).V["F.Cu"]
    drop = np.nanmax(direct) - np.nanmin(direct)
    assert drop > 0 and np.allclose(iterative, direct, rtol=0, atol=1e-6 * drop, equal_nan=True)


def patchy_board(n, layers=4):
    """Thermal model of a board with patches of copper and bare FR4 in every layer, heated at its centre."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(1)
    fill = [(gaussian_filter(rng.random((n, n)), 6) > 0.5).astype(float) for _ in range(layers)]
    q = [np.zeros((n, n)) for _ in range(layers)]
    q[0][n // 2 - 8:n // 2 + 8, n // 2 - 8:n // 2 + 8] = 5 / 256
    return thermal.Model(0.25, np.ones((n, n), bool), [35e-6] * layers, fill, [0.2, 1.1, 0.2], 1.6e-3 / layers, q, 25.0)


def test_iterations_do_not_grow_with_the_board(monkeypatch):
    """Large boards ended in an error: the iterations grew with the size. The stop callback counts them."""
    monkeypatch.setattr(thermal, "CG_THRESHOLD", 0)
    counts = []
    for n in (60, 240):                                       # 14 400 and 230 400 unknowns
        calls = []
        # no radiation and a fixed h: a linear system, solved once, so the calls are the iterations of the linear solver
        sol = thermal.solve(patchy_board(n), radiation=False, h_fixed=10.0, stop=lambda: calls.append(1))
        assert sol.balance_err < 1e-6
        counts.append(len(calls))
    assert counts[1] < 60 and counts[1] < 2 * counts[0]


def test_patchy_board_is_the_same_by_both_ways(monkeypatch):
    m = patchy_board(100)
    direct = thermal.solve(m).T
    monkeypatch.setattr(thermal, "CG_THRESHOLD", 0)
    assert np.allclose(thermal.solve(m).T, direct, rtol=0, atol=1e-5)


def test_a_plane_with_more_than_a_million_unknowns(tmp_path):
    """The ground plane of Load on a 0.1 mm grid: 1.3 million unknowns, which did not converge before."""
    from phase5_common import TOML5, make_env
    ctx = make_env(tmp_path, TOML5)[2]
    case = next(c for c in ctx.cases() if c.net == "GND")
    coarse = ctx.dc(case)
    fine = dc.solve(ctx.board, "GND", case.injections, ctx.stack, step=0.1)
    assert fine.step == 0.1 and sum(int(m.sum()) for m in fine.live.values()) > 1_000_000
    for a, b in zip(coarse.drops, fine.drops):
        assert b["mv"] == pytest.approx(a["mv"], rel=0.03)
