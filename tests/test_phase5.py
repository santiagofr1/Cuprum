"""Phase 5: thermal solver (analytic + old termico.py), thermal checks, parts checks, scenarios (on tmp copies)."""
import math
import subprocess
import sys
import time

import numpy as np
import pytest
from scipy.special import k0

from cuprum.solvers import thermal as th
from boards_common import saved
from phase5_common import REPO, TOML5, TOML5_SOA, check, make_env

# ---------------------------------------------------------------- analytic checks of the network (no pcbnew)
def plate(n=40, layers=2, step=1.0, t_cu=35e-6, fill=1.0, gap=1.6, board_mm=1.6, ambient=25.0, q=None):
    inside = np.ones((n, n), bool)
    return th.Model(step, inside, [t_cu] * layers, [np.full((n, n), fill) for _ in range(layers)], [gap] * (layers - 1),
                    board_mm * 1e-3 / layers, q or [np.zeros((n, n)) for _ in range(layers)], ambient)


def test_uniform_plate_rise_is_q_over_h():
    m = plate()
    A = (m.step_mm * 1e-3) ** 2
    qc = 0.002                                     # W per cell and layer
    m.q = [np.full((40, 40), qc) for _ in range(2)]
    sol = th.solve(m, radiation=False, h_fixed=10.0)
    expected = 2 * qc / (2 * 10.0 * A)             # both faces at h = 10
    inner = sol.T[0][5:-5, 5:-5] - 25.0
    assert inner.mean() == pytest.approx(expected, rel=0.02)
    assert np.ptp(inner) < 0.02 * expected and sol.balance_err < 0.01
    assert sol.h["model"] == "fixed"


def test_vertical_conduction_through_the_dielectric():
    m = plate(gap=1.6)
    A = (m.step_mm * 1e-3) ** 2
    qc = 0.002
    m.q = [np.full((40, 40), qc), np.zeros((40, 40))]      # heat only on the top layer
    sol = th.solve(m, radiation=False, h_fixed=10.0)
    gv, hA = th.K_FR4_Z * A / 1.6e-3, 10.0 * A
    # top: q = hA*Tt + gv*(Tt-Tb); bottom: gv*(Tt-Tb) = hA*Tb
    Tt = qc * (hA + gv) / (hA * hA + 2 * hA * gv)
    Tb = gv * Tt / (hA + gv)
    assert sol.T[0][20, 20] - 25 == pytest.approx(Tt, rel=0.02)
    assert sol.T[1][20, 20] - 25 == pytest.approx(Tb, rel=0.02)
    # a via barrel adds conductance in parallel
    mv = plate(gap=1.6)
    mv.q = [np.full((40, 40), qc), np.zeros((40, 40))]
    mv.vias = [(20, 20, 0, 1, 0.3)]
    sv = th.solve(mv, radiation=False, h_fixed=10.0)
    assert sv.T[0][20, 20] < sol.T[0][20, 20] and sv.T[1][20, 20] > sol.T[1][20, 20]
    g_via = th.K_CU * math.pi * 0.3e-3 * th.PLATING_M / 1.6e-3
    assert g_via == pytest.approx(0.005670, rel=0.01)


def test_point_source_on_thick_copper_plate():
    n, s = 121, 1.0
    m = plate(n=n, layers=1, step=s, t_cu=1e-3, board_mm=1.6)
    c = n // 2
    m.q[0][c, c] = 1.0
    h_each = 1000.0
    sol = th.solve(m, radiation=False, h_fixed=h_each)          # one layer: both faces -> 2*h_each
    gs = th.K_CU * 1e-3 + th.K_FR4_XY * 1.6e-3
    A = (s * 1e-3) ** 2
    # independent finite differences: Neumann Laplacian by Kronecker products + convection on the diagonal
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl
    d = np.ones(n - 1)
    D = sp.diags([d, d], [-1, 1], shape=(n, n)).tolil()
    D.setdiag(-np.array([1] + [2] * (n - 2) + [1]))
    D = D.tocsr()
    I = sp.identity(n, format="csr")
    Lap = -gs * (sp.kron(D, I) + sp.kron(I, D))
    q = np.zeros(n * n)
    q[c * n + c] = 1.0
    ref = spl.spsolve((Lap + sp.identity(n * n) * 2 * h_each * A).tocsc(), q).reshape(n, n)
    assert np.allclose(sol.T[0] - 25.0, ref, rtol=1e-6)
    # far field of the continuous problem: T(r) = q / (2 pi gs) K0(r / lambda)
    lam = math.sqrt(gs / (2 * h_each)) * 1e3 / 1.0                # mm
    for r in (6, 9, 12, 18):
        analytic = 1.0 / (2 * math.pi * gs) * k0(r / lam)
        assert sol.T[0][c, c + r] - 25.0 == pytest.approx(analytic, rel=0.05)
    assert sol.balance_err < 0.01


def test_natural_and_forced_convection_laws():
    m = plate(n=100, layers=2, step=1.0)                          # 100 x 100 mm
    m.q = [np.full((100, 100), 0.0005) for _ in range(2)]
    L = m.area_m2 / m.perimeter_m
    assert L == pytest.approx(0.1 * 0.1 / 0.4)
    (top, rad, _), (bottom, _, _) = th.face_h(m, 20.0, "top"), th.face_h(m, 20.0, "bottom")
    assert top == pytest.approx(1.32 * (20.0 / L) ** 0.25) and bottom == pytest.approx(top / 2)
    assert rad == pytest.approx(0.9 * th.SIGMA * ((25 + 273.15 + 20) ** 4 - (25 + 273.15) ** 4) / 20)
    sol = th.solve(m)
    assert sol.balance_err < 0.01 and sol.h["model"] == "natural" and sol.h["top"] > sol.h["bottom"]
    m.airflow, m.speed_ms = "forced", 2.0
    assert th.face_h(m, 20.0, "top")[0] == th.face_h(m, 20.0, "bottom")[0] == pytest.approx(3.9 * math.sqrt(2.0 / 0.1))
    assert th.solve(m).h["model"] == "forced"
    m.speed_ms = 0.0
    assert th.convection_model(m) == "natural"          # forced without air speed falls back to natural


def test_helpers():
    from cuprum.checks.parts_semi import soa_current
    from cuprum.checks.thermal_data import derate_factor, n_vias_needed
    assert derate_factor(70) == 1 and derate_factor(112.5) == pytest.approx(0.5) and derate_factor(155) == 0 and derate_factor(200) == 0
    assert n_vias_needed(0.5) == 2 and n_vias_needed(1.0) == 4 and n_vias_needed(0.51) == 3
    pts = [[1, 60], [10, 6], [60, 0.5]]
    assert soa_current(pts, 10) == pytest.approx(6) and soa_current(pts, 0.5) == 60 and soa_current(pts, 61) == 0
    assert soa_current(pts, math.sqrt(10)) == pytest.approx(math.sqrt(360), rel=1e-6)          # log-log midpoint of the first segment
    assert soa_current([], 5) is None


# ---------------------------------------------------------------- configuration: scenarios
def test_scenario_roundtrip_and_validation(tmp_path):
    from cuprum import config
    from cuprum.config_validate import Ctx, validate
    d = config.declared_from_dict({"currents": [{"name": "a", "net": "N", "injections": []},
                                                {"name": "b", "net": "N", "injections": [], "scenario": "full load"}]})
    assert [c.scenario for c in d.currents] == ["main", "full load"]
    text = config.toml_text(d, "x")
    assert text.count("scenario") == 1 and 'scenario = "full load"' in text
    out = tmp_path / "c.toml"
    out.write_text(text)
    assert [c.scenario for c in config.load_toml(out).currents] == ["main", "full load"]
    assert "scenario" not in d.to_dict()["currents"][0]
    ctx = Ctx(["N"], ["F.Cu"], lambda p: "N", lambda *a: True)
    raw = {"currents": [{"name": "a", "net": "N", "scenario": "  ", "injections": []}]}
    assert any(e["path"] == "currents[0].scenario" for e in validate(raw, ctx)[1])


def test_scenario_cases_add_up(tmp_path):
    """Two cases of one scenario through the same pad add up; in different scenarios they do not."""
    from cuprum.config import CurrentCase
    from cuprum.infer_parts import through_current
    inj = lambda a: [{"pad": "Q1.3", "amps": a}, {"pad": "R5.1", "amps": -a}]
    together = [CurrentCase("a", "/SP1", inj(3)), CurrentCase("b", "/SP1", inj(4))]
    assert through_current("R5", together) == pytest.approx(7.0)
    assert through_current("R5", together[:1]) == pytest.approx(3.0)


# ---------------------------------------------------------------- Load
@pytest.fixture(scope="module")
def pot5(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("p5"), TOML5)


def test_scenarios_and_part_power(pot5):
    from cuprum.config import merged
    from cuprum.infer_parts import part_power
    project, inp, ctx = pot5
    assert list(ctx.scenarios()) == ["full load"] and len(ctx.scenarios()["full load"]) == 4
    p = part_power(inp.inferred, "R5", ctx.scenario_cfg("full load"))
    assert p.value == pytest.approx(7.25 ** 2 * 0.02) and p.source == "inferred"
    m = merged(project, inp.facts, inp.netlist, inp.inferred)
    assert m["scenarios"] == ["full load"] and m["currents"][0]["scenario"] == "full load"
    row = next(r for r in m["parts"] if r["ref"] == "R5")
    assert row["power_w"]["value"] == pytest.approx(1.0513, rel=1e-3)


def test_thermal_solve_of_load(pot5):
    from cuprum.checks import thermal_data as td
    ctx = pot5[2]
    t = time.time()
    o = td.outcome(ctx, "full load")                                           # cold: includes the DC solves
    took = time.time() - t
    res = o.result
    print(f"\nthermal solve of 'full load': {took:.1f}s total, {res.seconds:.1f}s in the solver, {res.nodes} nodes, step {res.step} mm")
    print(res.summary()["h"], f"copper loss {res.loss1_w:.3f} W -> {res.loss2_w:.3f} W")
    assert o.error == "" and took < 120                                        # 13 s alone; the suite runs several at once
    assert res.sol.balance_err < 0.01 and not res.warnings and res.step == 0.5
    heated = {"R5", "R41", "D10", "U16", "Q3", "L1", "U5"}
    assert set(res.parts) == heated and all(p["t_board"] > 30 for p in res.parts.values())
    assert res.hottest()[0] < 100
    assert res.loss2_w > res.loss1_w > 0.2                                     # hotter copper loses more
    assert res.sol.h["model"] == "natural" and res.sol.h["top"] > res.sol.h["bottom"] > 0
    # knobs: a fixed h = 10, no radiation, no copper loss. With the layers tied together the heat of a part on one side spreads
    # in both, so it runs cooler than with only FR4 and vias between them.
    fixed = dict(copper_loss=False, radiation=False, h_fixed=10.0)
    lumped = td.outcome(ctx, "full load", vertical_scale=1e9, **fixed).result
    coupled = td.outcome(ctx, "full load", **fixed).result
    print("  lumped", {r: round(v["t_board"], 1) for r, v in lumped.parts.items()}, "coupled",
          {r: round(v["t_board"], 1) for r, v in coupled.parts.items()})
    assert coupled.parts["D10"]["t_board"] > lumped.parts["D10"]["t_board"]
    assert lumped.sol.balance_err < 0.01 and coupled.sol.balance_err < 0.01


def test_thermal_checks(pot5):
    ctx = pot5[2]
    m = check(ctx, "thermal.map")
    assert m.overlays and {o["layer"] for o in m.overlays} == {"F.Cu", "B.Cu"} and m.overlays[0]["colorbar"]["unit"] == "°C"
    assert len(m.overlays) == 4
    assert m.overlays[0]["colorbar"]["min"] == 30 and m.overlays[0]["id"].startswith("temperature:full load:")
    assert any("power unknown; enter it under Parts or add a Cuprum_P field" in f.message for f in m.findings)
    cu = next(f for f in m.findings if "Copper self-heating" in f.message)
    assert cu.severity == "info" and 0 < cu.data["rise"] < 10                      # own I2R only: the shunt's 1 W is not in it
    assert m.status == "warn" and m.summary.startswith("copper self-heating +")     # Q1, Q2: heatsinks without data
    assert "not computed: Q1, Q2" in m.summary
    assert {o["id"].split(":")[0] for o in m.overlays} == {"temperature", "selfheat"}
    sh = next(o for o in m.overlays if o["id"].startswith("selfheat"))
    assert sh["colorbar"]["unit"] == "K" and sh["colorbar"]["min"] == 0
    print("   summary:", m.summary)
    assert "full load" in m.data["scenarios"] and m.data["scenarios"]["full load"]["parts"]["R5"]["t_board"] > 30
    j = check(ctx, "thermal.junction")
    assert j.status == "warn"                                                   # Q1, Q2 not computed
    msgs = {f.where["refs"][0]: f.message for f in j.findings}
    assert "junction" in msgs["D10"] and "board temperature only (no θjb)" in msgs["R5"]
    v = check(ctx, "thermal.vias")
    assert v.status == "info"                                                   # nothing above 0.5 W has an exposed pad


def test_thermal_vias_under_exposed_pad(tmp_path):
    ctx = make_env(tmp_path, TOML5.replace("[parts.U16]\npower_w = 0.25", "[parts.U16]\npower_w = 1.0"))[2]
    v = check(ctx, "thermal.vias")
    row = next(r for r in v.data["rows"] if r["ref"] == "U16")
    assert row["needed"] == 4 and row["vias"] >= 0
    # nothing on the other side could take the heat: vias would not help, and the finding says so instead of asking for them
    assert row["vias"] == 0 and v.status == "pass" and "no copper of GND on another layer" in v.findings[0].message


def test_missing_power_without_heat_sources(tmp_path):
    ctx = make_env(tmp_path, "")[2]
    from cuprum.checks import all_checks
    run_without = next(c for c in all_checks() if c.id == "thermal.map").run_without
    res = run_without(ctx)
    assert res.status == "warn" and "not computed: Q1, Q2" in res.summary                  # inferred heatsinks without data
    assert any(f.message.startswith("U16: power unknown") for f in res.findings)


def test_resistor_power(pot5):
    from cuprum.values import Value
    ctx = pot5[2]
    res = check(ctx, "parts.resistors")
    unknown = next(f for f in res.findings if "No power rating known" in f.message)
    assert "R5 (1.05 W)" in unknown.message and "R41 (1.05 W)" in unknown.message     # R_Shunt_Vishay_WSR2_WSR3, value '0.02'
    assert res.data["unknown"] == ["R41", "R5"]
    part = ctx.inferred.parts["R5"]
    old = part.rated_watts
    try:
        for rated, status in ((3.0, "pass"), (1.5, "warn"), (0.9, "fail")):
            part.rated_watts = Value(rated, "field", "test")
            r = check(ctx, "parts.resistors")
            assert r.status == status, (rated, r.summary)
            row = next(x for x in r.data["rows"] if x["ref"] == "R5")
            assert row["allowed_w"] == pytest.approx(rated * min(1, (155 - row["t_board"]) / 85))
    finally:
        part.rated_watts = old


def test_capacitor_voltage(pot5):
    from cuprum.checks.parts import cap_kind
    from cuprum.infer_parts import PartInfo
    from cuprum.values import Value
    ctx = pot5[2]
    res = check(ctx, "parts.capacitors")
    assert res.data["rows"] and res.data["rows"][0]["ref"] == "C40" and res.data["rows"][0]["kind"] == "ceramic"
    assert "C8" in res.data["unknown"] and "C14" in res.data["unknown"] and "C2" in res.data["unknown"]
    assert next(f for f in res.findings if f.severity == "info").message.startswith("20 capacitors need a rated voltage")
    assert cap_kind(PartInfo("C1", "1u", "Capacitor_SMD:C_0805_2012Metric", lib="Device C")) == "ceramic"
    assert cap_kind(PartInfo("C1", "1u", "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm", lib="Device CP")) == "electrolytic"
    assert cap_kind(PartInfo("C1", "1u", "Capacitor_Tantalum_SMD:CP_EIA-3216-18_Kemet-A", lib="Device CP")) == "tantalum"
    assert cap_kind(PartInfo("C1", "1u", "Capacitor_THT:C_Rect_L7.2mm_W7.2mm_P5.00mm", lib="Device C")) == "other"
    parts = ctx.inferred.parts
    saved = {r: parts[r].rated_volts for r in ("C40", "C8")}
    try:
        for rated, status in ((30, "pass"), (20, "warn"), (11, "fail")):                 # C40: ceramic across 12 V
            parts["C40"].rated_volts = Value(rated, "inferred", "test")
            assert check(ctx, "parts.capacitors").status == status, rated
        parts["C40"].rated_volts = saved["C40"]
        parts["C8"].rated_volts = Value(14, "field", "test")                              # electrolytic across 12 V: limit 0.8 * 14 = 11.2
        r = check(ctx, "parts.capacitors")
        assert r.status == "fail" and "C8" in next(f for f in r.findings if f.severity == "error").message
        parts["C8"].rated_volts = Value(20, "field", "test")
        assert check(ctx, "parts.capacitors").status == "pass"
    finally:
        parts["C40"].rated_volts, parts["C8"].rated_volts = saved["C40"], saved["C8"]


def test_semiconductor_voltage(pot5):
    from cuprum.values import Value
    ctx = pot5[2]
    res = check(ctx, "parts.semis")
    info = next(f for f in res.findings if f.severity == "info")
    for ref in ("Q1", "Q2", "D9", "D10"):
        assert ref in info.where["refs"], ref
    assert "Cuprum_Vmax" in info.message and "D9 (60 V)" in info.message
    parts = ctx.inferred.parts
    saved = parts["D9"].rated_volts, parts["Q3"].rated_volts
    try:
        parts["D9"].rated_volts = Value(33.0, "field", "test")                           # TVS: stand-off below the 60 V net
        parts["Q3"].rated_volts = Value(14.0, "field", "test")                           # MOSFET across 12 V: 0.8 * 14 = 11.2
        r = check(ctx, "parts.semis")
        sev = {f.where["refs"][0]: f.severity for f in r.findings if f.severity != "info"}
        assert sev == {"D9": "warning", "Q3": "warning"} and r.status == "warn"
        assert "stand-off" in next(f for f in r.findings if f.where["refs"] == ["D9"]).message
        parts["Q3"].rated_volts = Value(10.0, "field", "test")
        assert check(ctx, "parts.semis").status == "fail"
    finally:
        parts["D9"].rated_volts, parts["Q3"].rated_volts = saved


def test_soa(tmp_path):
    ctx = make_env(tmp_path, TOML5_SOA)[2]
    res = check(ctx, "parts.soa")
    by = {f.where["refs"][0]: f for f in res.findings}
    assert by["Q1"].severity == "error" and "outside the DC SOA line" in by["Q1"].message
    assert by["Q2"].severity == "warning" and "inside the DC SOA line" in by["Q2"].message
    assert "case temperature is unknown (missing θcs of Q2; θsa of heatsink 'Q2')" in by["Q2"].message
    row = next(r for r in res.data["rows"] if r["ref"] == "Q1")
    assert row["amps"] == pytest.approx(7.25) and row["v"] == pytest.approx(60.0)
    assert row["allowed_25c"] == pytest.approx(math.exp(math.log(6) + (math.log(60 / 10) / math.log(6)) * math.log(0.5 / 6)), rel=1e-6)
    assert row["allowed"] == pytest.approx(row["allowed_25c"] * (125 - 30) / 100)      # heatsink of unknown θsa: derated for the air only
    assert res.status == "fail"
    # a MOSFET above 1 W without SOA data gets the reminder; heatsink parts stay out of the board heat
    ctx2 = make_env(tmp_path / "b", TOML5.replace("[parts.Q1]\nheatsink = true\n", "[parts.Q1]\nheatsink = true\npower_w = 12\n"))[2]
    r2 = check(ctx2, "parts.soa")
    assert any(f.message.startswith("Q1: dissipates 12 W; declare the DC SOA from the datasheet") for f in r2.findings)
    from cuprum.checks import thermal_data as td
    o = td.outcome(ctx2, "full load")
    assert o.excluded == ["Q1"] and "Q1" not in o.result.parts


def test_cli_run_lines(tmp_path):
    project, inp, ctx = make_env(tmp_path, TOML5)
    t = time.time()
    p = subprocess.run([sys.executable, "-m", "cuprum", str(project.dir), "--run"], cwd=REPO, capture_output=True, text=True, timeout=600)
    print(f"\n--run took {time.time() - t:.1f}s exit {p.returncode}\n{p.stdout}")
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("[") and ("Thermal ·" in ln or "Parts ·" in ln)]
    assert len(lines) == 8
    import json
    data = saved(project.dir)
    for row in data["checks"]:
        if row["group"] in ("Thermal", "Parts"):
            print(f"  {row['id']:20s} {row['elapsed_s']:6.2f}s {row['status']}")
    assert all(row["status"] != "fail" or row["id"] != "thermal.junction" for row in data["checks"])
    assert "thermal" in {row["id"].split(".")[0] for row in data["checks"]}


