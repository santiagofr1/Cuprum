"""Convection and radiation of every cell at its own temperature (#34), against balances worked out by hand."""
import numpy as np
import pytest
from scipy.optimize import brentq

from cuprum.solvers import thermal as th

N, STEP, AMBIENT = 40, 1.0, 25.0


def plate(q, fill=1.0, **kw):
    """A two layer 40 x 40 mm plate with q (W per cell, an array) on both layers, `fill` of each cell copper."""
    ones = np.ones((N, N))
    return th.Model(STEP, ones.astype(bool), [35e-6] * 2, [fill * ones, fill * ones], [1.5], 0.8e-3, [q, q.copy()], AMBIENT, **kw)


def flux(rise, c, emissivity=0.9):
    """W/m2 lost by a surface `rise` K over the ambient: c * rise^1.25 by convection and eps sigma (Ts^4 - Ta^4)."""
    ta = AMBIENT + 273.15
    return c * rise ** 1.25 + emissivity * th.SIGMA * ((ta + rise) ** 4 - ta ** 4)


@pytest.mark.parametrize("factor,emissivity,watts", [(1.0, 0.9, 2.0), (1.0, 0.9, 8.0), (1.7, 0.3, 2.0)])
def test_evenly_heated_plate_solves_the_balance_of_its_two_faces(factor, emissivity, watts):
    sol = th.solve(plate(np.full((N, N), watts / 2 / N ** 2), conv_factor=factor, emissivity=emissivity))
    area, length = (N * 1e-3) ** 2, (N * 1e-3) ** 2 / (4 * N * 1e-3)      # L = area / perimeter
    c = factor * th.NATURAL_C / length ** 0.25
    rise = brentq(lambda x: area * (flux(x, c, emissivity) + flux(x, c / 2, emissivity)) - watts, 0.01, 1000)
    # the two layers are 1.5 mm of FR4 apart and the faces lose differently: their mean is the lumped value within 1 %
    assert np.mean([t.mean() for t in sol.T]) - AMBIENT == pytest.approx(rise, rel=0.01)
    assert sol.balance_err < 1e-4
    assert sol.rad_top_w + sol.rad_bottom_w < sol.q_out == pytest.approx(watts, rel=1e-4)


def test_a_hot_spot_sheds_more_per_area_than_the_board_around_it():
    q = np.zeros((N, N))
    q[18:22, 18:22] = 1.0 / 16
    m = plate(q, fill=0.05)      # little copper, so that the spot stands out
    net = th.Network(m)
    sol = th.solve(m, net)
    hA = sol.hA[net.top].reshape(N, N)
    assert hA[20, 20] > 1.2 * hA[0, 0] and sol.h["top_max"] > sol.h["top"] > sol.h["top_min"]
    # each cell's coefficient is that of its own temperature, not of the mean of the face
    for i, j in ((20, 20), (0, 0)):
        rise = sol.T[0][i, j] - AMBIENT
        conv, rad, _ = th.face_h(m, rise, "top")
        assert hA[i, j] == pytest.approx((conv + rad) * net.cell_area)
    assert sol.balance_err < 1e-4
    # with one coefficient for the whole face, that of its mean rise, the spot came out hotter
    top, bottom = sol.dT_faces
    mean = np.zeros(net.n)
    for face, nodes, rise in (("top", net.top, top), ("bottom", net.bottom, bottom)):
        conv, rad, _ = th.face_h(m, rise, face)
        mean[nodes] += (conv + rad) * net.cell_area
    assert np.nanmax(th.solve(m, net, hA=mean).T[0]) > np.nanmax(sol.T[0]) + 0.5


def test_no_heat_stays_at_the_ambient_and_a_warm_start_gives_the_same():
    sol = th.solve(plate(np.zeros((N, N))))
    assert np.nanmax(np.abs(sol.T[0] - AMBIENT)) < 1e-6 and sol.q_out == pytest.approx(0, abs=1e-6)
    m = plate(np.full((N, N), 1e-3))
    a = th.solve(m)
    b = th.solve(m, start=a.rise)
    assert b.iterations == 1 and np.allclose(a.T[0], b.T[0], atol=th.TOL_K)
