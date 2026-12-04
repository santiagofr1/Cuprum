"""The conjugate gradient path of both solvers, forced with a zero threshold, against the direct solve."""
import sys

import numpy as np
import pytest
import scipy.sparse as sp

sys.path.append("/usr/lib/python3/dist-packages")
pcbnew = pytest.importorskip("pcbnew")

from cuprum.solvers import dc, linear, thermal  # noqa: E402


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


def test_no_convergence_is_an_error(monkeypatch):
    A, b = system()
    monkeypatch.setattr(linear, "MAXITER", 2)
    with pytest.raises(ValueError, match="did not converge"):
        linear.solve_spd(A, b, 0, rtol=1e-10)


def test_dc_by_conjugate_gradients(monkeypatch):
    board = pcbnew.BOARD()
    net = pcbnew.NETINFO_ITEM(board, "/P")
    board.Add(net)
    track = pcbnew.PCB_TRACK(board)
    track.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(10), pcbnew.FromMM(10)))
    track.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(30), pcbnew.FromMM(10)))
    track.SetWidth(pcbnew.FromMM(2))
    track.SetLayer(pcbnew.F_Cu)
    track.SetNet(net)
    board.Add(track)
    ends = [dc.Injection("in", 5.0, point=(10, 10, "F.Cu")), dc.Injection("out", -5.0, point=(30, 10, "F.Cu"))]
    stack = dc.Stack.from_board(board, {"F.Cu": 70, "B.Cu": 70})
    direct = dc.solve(board, "/P", ends, stack).V["F.Cu"]
    monkeypatch.setattr(dc, "CG_THRESHOLD", 0)
    iterative = dc.solve(board, "/P", ends, stack).V["F.Cu"]
    drop = np.nanmax(direct) - np.nanmin(direct)
    assert drop > 0 and np.allclose(iterative, direct, rtol=0, atol=1e-6 * drop, equal_nan=True)
