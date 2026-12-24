"""Cross sections and the current checks on synthetic copper solved here (no board needed)."""
import math
from types import SimpleNamespace

import numpy as np
import pytest
import scipy.sparse as sp
import scipy.sparse.linalg as spl
from scipy import ndimage

from cuprum.checks import current
from cuprum.solvers import dc
from cuprum.solvers.sections import cross_sections
from cuprum.solvers.width import ipc_current, local_width

STEP, UM, DT, K = 0.2, 70.0, 10.0, 0.048
GS = UM * 1e-6 / dc.RHO_CU


def solve(mask, source, sink, amps):
    """Potential of one layer of copper: `amps` spread over the cells of `source`, taken out of those of `sink`."""
    idx = np.full(mask.shape, -1)
    idx[mask] = np.arange(mask.sum())
    pairs = []
    for a, c in ((idx[:-1, :], idx[1:, :]), (idx[:, :-1], idx[:, 1:])):
        ok = (a >= 0) & (c >= 0)
        pairs.append((a[ok], c[ok]))
    a, c = (np.concatenate([p[i] for p in pairs]) for i in (0, 1))
    n = int(mask.sum())
    adj = sp.coo_matrix((np.full(len(a), GS), (a, c)), shape=(n, n))
    adj = (adj + adj.T).tocsr()
    lap = (sp.diags(np.asarray(adj.sum(axis=1)).ravel()) - adj).tocsr()
    inject = np.zeros(n)
    inject[idx[source & mask]] += amps / (source & mask).sum()
    inject[idx[sink & mask]] -= amps / (sink & mask).sum()
    v = np.zeros(n)
    v[1:] = spl.spsolve(lap[1:, 1:].tocsc(), inject[1:])
    V = np.full(mask.shape, np.nan)
    V[mask] = v
    return V


def solved(mask, source, sink, amps):
    V = solve(mask, source, sink, amps)
    jx, jy = dc.current_density(V, GS, STEP)
    sec = cross_sections(V, dc.edge_currents(V, GS), jx, jy, STEP)
    return V, jx, jy, sec, current.layer_fields(sec, np.hypot(jx, jy), UM, DT, K)


def column(mask, col):
    m = np.zeros_like(mask)
    m[:, col] = True
    return m


def strip(rows, cols=200, holes=()):
    """A bar `rows` cells wide along x, fed over its whole left end and drained over its right end."""
    mask = np.zeros((rows + 20, cols + 10), bool)
    mask[10:10 + rows, 5:5 + cols] = True
    for r0, r1, c0, c1 in holes:
        mask[r0:r1, c0:c1] = False
    return mask, column(mask, 5), column(mask, 4 + cols)


def test_uniform_plane_full_width_up_to_the_edges():
    mask, src, snk = strip(60)                                              # 12 mm
    _, _, _, sec, _ = solved(mask, src, snk, 14.5)
    for row in (10, 12, 18, 25, 40, 69):
        assert sec.width[row, 100] == pytest.approx(12.0) and sec.amps[row, 100] == pytest.approx(14.5), row
    rows, cols = sec.cells(10, 100)
    assert list(rows) == list(range(10, 70)) and set(cols) == {100} and sec.middle(10, 100) == (40, 100)
    assert sec.width[~mask].max() == 0


def test_straight_track_matches_ipc_by_hand():
    mask, src, snk = strip(7)                                               # 1.4 mm
    _, _, _, sec, f = solved(mask, src, snk, 3.0)
    area_mil2 = (1.4 / 0.0254) * (70 / 25.4)
    by_hand = 3.0 / (0.048 * 10 ** 0.44 * area_mil2 ** 0.725)
    assert sec.width[10:17, 40:170] == pytest.approx(1.4) and sec.amps[10:17, 40:170] == pytest.approx(3.0)
    assert f["ratio"][10:17, 40:170] == pytest.approx(by_hand) and f["peak"][10:17, 40:170].max() == 0


@pytest.mark.parametrize("degrees", [20, 45, 70, 135])
def test_slanted_track(degrees):
    """The current of a section is the conserved current of the network; its width is off by a cell or so."""
    yy, xx = np.mgrid[0:220, 0:220] * STEP
    a = math.radians(degrees)
    along = (xx - 22) * math.cos(a) + (yy - 22) * math.sin(a)
    across = -(xx - 22) * math.sin(a) + (yy - 22) * math.cos(a)
    mask = (np.abs(across) <= 1.5) & (np.abs(along) <= 15)                  # 3 mm wide
    _, _, _, sec, _ = solved(mask, mask & (along < -14), mask & (along > 14), 5.0)
    mid = mask & (np.abs(along) < 8)
    assert sec.amps[mid] == pytest.approx(5.0, rel=1e-6)
    assert np.abs(sec.width[mid] - 3.0).max() <= 2.5 * STEP and np.median(sec.width[mid]) == pytest.approx(3.0, abs=STEP)


def test_hole_edge_peak_is_a_concentration_not_an_error():
    mask, src, snk = strip(100, 300, holes=[(50, 70, 154, 156)])            # 20 mm bar, a 4 x 0.4 mm slot across it
    amps = 0.9 * 2 * ipc_current(8.0, UM, DT, K)                            # enough copper in the two 8 mm sides
    _, jx, jy, sec, f = solved(mask, src, snk, amps)
    js = np.hypot(jx, jy)
    assert f["ratio"].max() < 1 and sec.amps.max() <= amps * (1 + 1e-9)
    assert sec.width[30, 155] == pytest.approx(8.0) and sec.amps[30, 155] == pytest.approx(amps / 2, rel=1e-6)
    # the density at the ends of the slot times the width around it (what the check used to compare) would fail it
    assert (js * local_width(mask, STEP)[0] / ipc_current(20.0, UM, DT, K))[mask].max() > 1.5
    i, j = np.unravel_index(f["peak"].argmax(), mask.shape)
    assert f["peak"].max() > 1 and abs(j - 155) <= 4 and min(abs(i - 49), abs(i - 70)) <= 3
    assert js[i, j] >= current.CONCENTRATION * sec.amps[i, j] / sec.width[i, j]


def test_neck_too_narrow_is_an_error():
    mask, src, snk = strip(60, 200, holes=[(10, 35, 80, 120), (45, 70, 80, 120)])   # 2 mm neck, 8 mm long
    amps = 1.3 * ipc_current(2.0, UM, DT, K)
    _, _, _, sec, f = solved(mask, src, snk, amps)
    assert sec.width[40, 100] == pytest.approx(2.0) and sec.amps[40, 100] == pytest.approx(amps, rel=1e-6)
    assert f["ratio"][35:45, 90:110] == pytest.approx(1.3, rel=1e-6)
    assert f["ratio"][10:70, 20:40].max() < 1


def test_parallel_arms_report_their_share():
    mask, src, snk = strip(40, 300, holes=[(20, 30, 40, 260)])             # arms of 2 mm and 4 mm
    _, _, _, sec, _ = solved(mask, src, snk, 9.0)
    top, bottom = sec.amps[15, 150], sec.amps[40, 150]
    assert sec.width[15, 150] == pytest.approx(2.0) and sec.width[40, 150] == pytest.approx(4.0)
    assert top == pytest.approx(3.0, rel=0.02) and bottom == pytest.approx(6.0, rel=0.02)
    assert top + bottom == pytest.approx(9.0, rel=1e-6)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_never_more_than_the_total_current(seed):
    rng = np.random.default_rng(seed)
    mask = np.zeros((120, 160), bool)
    mask[5:115, 5:155] = True
    yy, xx = np.mgrid[0:120, 0:160]
    for _ in range(60):
        r, c, rad = rng.integers(5, 115), rng.integers(5, 155), rng.integers(2, 9)
        mask &= (yy - r) ** 2 + (xx - c) ** 2 > rad ** 2
    lab, _n = ndimage.label(mask)
    mask = lab == np.bincount(lab[mask]).argmax()
    cells = np.argwhere(mask)
    near = lambda p: mask & ((yy - p[0]) ** 2 + (xx - p[1]) ** 2 <= 9)
    src, snk = near(cells[rng.integers(len(cells) // 4)]), near(cells[-1 - rng.integers(len(cells) // 4)])
    _, _, _, sec, _ = solved(mask, src, snk, 10.0)
    assert 1.0 < sec.amps.max() <= 10.0 * (1 + 1e-6) and sec.width[mask].min() > 0


def context(mask, src, snk, amps, fault=0.0):
    """Stand-in for checks.Context with one solved case on one layer."""
    V, jx, jy, _, _ = solved(mask, src, snk, amps)
    grid = SimpleNamespace(x0=0.0, y0=0.0, nx=mask.shape[1], ny=mask.shape[0])
    stack = dc.Stack(["F.Cu"], {"F.Cu": UM}, [])
    res = dc.DCResult("N", grid, stack, STEP, STEP, {"F.Cu": mask}, {"F.Cu": V}, {"F.Cu": GS})
    res.derive()
    case = SimpleNamespace(index=0, name="load", net="N", injections=[], amps=amps, fault={"value": fault, "source": "declared"})
    env = {"copper_rise_c": DT, "ambient_c": 25.0}
    prov = lambda *a: {"what": "test", "source": "declared"}
    sections = {"F.Cu": cross_sections(V, dc.edge_currents(V, GS), jx, jy, STEP)}
    return SimpleNamespace(cache={}, note=lambda *a: None, artifact=lambda *a: sections, stack=stack,
                           cases=lambda: [case], judged_cases=lambda: [case], dc=lambda c: res, env=env.get, k_ipc=lambda n: K, progress=lambda m: None,
                           nearest_pad=lambda *a: "J1.1", prov=prov, env_prov=prov, case_prov=lambda *a: [prov()])


def test_density_findings_name_sections_and_peaks():
    mask, src, snk = strip(60, 200, holes=[(10, 35, 80, 120), (45, 70, 80, 120)])
    amps = 1.3 * ipc_current(2.0, UM, DT, K)
    res = current._density(context(mask, src, snk, amps))
    errors = [f for f in res.findings if f.severity == "error"]
    assert res.status == "fail" and len(errors) == 1                        # one neck, one finding
    f = errors[0]
    assert f.message.startswith("1.3 x the allowed current: section of 2 mm in F.Cu carries ")
    assert "near J1.1 at (" in f.message and 16 <= f.where["x"] <= 24 and f.where["y"] == pytest.approx(8.0, abs=1.0)
    assert f.data["width_mm"] == pytest.approx(2.0) and f.data["amps"] == pytest.approx(amps, rel=1e-6)
    peaks = [f for f in res.findings if f.severity == "info"]
    assert 0 < len(peaks) <= current.MAX_PEAKS
    for p in peaks:
        assert p.message.startswith("current concentration: ") and "times the average of its section" in p.message
        assert "carries" not in p.message and "ratio" not in p.data
    # peaks alone never change the status
    calm = current._density(context(mask, src, snk, 0.6 * ipc_current(2.0, UM, DT, K)))
    assert calm.status == "pass" and all(f.severity == "info" for f in calm.findings)


def test_fusing_of_a_straight_track_by_hand():
    mask, src, snk = strip(7)                                               # 1.4 mm x 70 um
    res = current._fusing(context(mask, src, snk, 3.0, fault=30.0))
    a_cmil = 1.4 * 0.070 * 1973.5
    i_fuse = a_cmil * math.sqrt(math.log10(1 + (1083 - 25) / (234 + 25)) / (33 * 1))
    assert res.status == "fail" and res.data["rows"][0]["max_ratio"] == pytest.approx(30 / i_fuse, rel=1e-6)
    f = res.findings[0]
    assert len(res.findings) == 1 and f.data["I_fuse"] == pytest.approx(i_fuse) and f.data["I_local"] == pytest.approx(30.0)
    assert "section of 1.4 mm x 70 um carries 30 A" in f.message
