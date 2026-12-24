"""Comparing with measured temperatures and fitting the convection factor and emissivity to them (#52). The measurements are made
up: the solve itself with other coefficients, or a 3D finite element model. Nothing here was measured on a real board."""
import sys

import pytest

from boards_common import BOARDS, copy_board, load_env, run_check
from cuprum import calibrate, cli, corners
from cuprum.checks import thermal_data as td
from cuprum.config import load_declared

BASE = (BOARDS / "heat" / "cuprum.toml").read_text()
POINTS = {"pad": (30, 30, "F.Cu"), "pour": (40, 30, "F.Cu"), "far": (52, 30, "B.Cu")}


def toml(temps, extra="", ambient=None):
    text = BASE + "\n" + extra
    for name, t in temps.items():
        x, y, layer = POINTS[name]
        text += f'\n[measurements.{name}]\ntemp_c = {t}\nx = {x}\ny = {y}\nlayer = "{layer}"\n'
        text += f"ambient_c = {ambient}\n" if ambient is not None else ""
    return text


def synthetic(tmp_path, factor, emissivity=0.9, ambient=25.0, noise=()):
    """What a board whose real coefficients are these would read."""
    ctx = load_env(copy_board(tmp_path / "truth", "heat", BASE))[2]
    res = td.outcome(ctx, "main", override={"ambient": ambient, "convection_factor": factor, "emissivity": emissivity}).result
    noise = list(noise) + [0.0] * len(POINTS)
    return {n: round(float(res.temp_at(x, y, layer)) + noise[i], 3) for i, (n, (x, y, layer)) in enumerate(POINTS.items())}


@pytest.mark.parametrize("factor,ambient", [(1.6, 25.0), (0.7, 40.0)])
def test_the_factor_behind_synthetic_measurements_is_found(tmp_path, factor, ambient):
    temps = synthetic(tmp_path, factor, ambient=ambient)
    ctx = load_env(copy_board(tmp_path, "heat", toml(temps, ambient=ambient)))[2]
    found = calibrate.fit(ctx)
    assert not found["problems"] and found["fitted"] == ["convection_factor"]
    assert found["convection_factor"] == pytest.approx(factor, rel=0.02)
    assert found["rms_after_k"] < 0.1 < found["rms_before_k"]


@pytest.mark.parametrize("factor", [1.6, 0.7])
def test_the_factor_behind_measurements_of_the_3d_model_is_found(tmp_path, factor):
    """The temperatures come from the finite element model of tests/validation under `factor` times the still air correlations,
    not from Cuprum: conduction and spreading are solved differently."""
    pytest.importorskip("skfem")
    sys.path.insert(0, str(BOARDS.parent / "validation"))
    import fem3d
    from boardgen import cases as C

    from cuprum.solvers import thermal as th
    dims = C.heat_dims()
    at = {(x, y) for x, y, _ in POINTS.values()}
    gap = load_env(copy_board(tmp_path / "stack", "heat", BASE))[2].stack.gaps_mm[0] * 1e-3
    rises = fem3d.rises(dims, at, th.K_CU, th.K_FR4_XY, th.K_FR4_Z, C.CU_UM * 1e-6, gap, fem3d.still_air(factor, 25.0, dims["board"] * 1e-3))
    temps = {n: round(25.0 + rises[x, y][layer == "B.Cu"], 3) for n, (x, y, layer) in POINTS.items()}
    ctx = load_env(copy_board(tmp_path, "heat", toml(temps, ambient=25.0)))[2]
    found = calibrate.fit(ctx)
    assert not found["problems"]
    assert found["convection_factor"] == pytest.approx(factor, rel=0.05)
    assert found["rms_after_k"] < 0.5 < found["rms_before_k"]


def test_noise_moves_the_fit_little_and_is_left_in_the_residual(tmp_path):
    temps = synthetic(tmp_path, 1.5, noise=(0.4, -0.4, 0.3))
    ctx = load_env(copy_board(tmp_path, "heat", toml(temps)))[2]
    found = calibrate.fit(ctx)
    assert found["convection_factor"] == pytest.approx(1.5, rel=0.1) and 0.1 < found["rms_after_k"] < 0.6


def test_written_as_proposed_with_its_origin_and_used_by_the_next_solve(tmp_path, capsys):
    temps = synthetic(tmp_path, 1.6)
    folder = copy_board(tmp_path, "heat", toml(temps))
    assert cli.main(["calibrate", str(folder), "--write"]) == 0
    env = load_declared(load_env(folder)[0]).environment
    assert env.convection_factor == pytest.approx(1.6, rel=0.02)
    assert {"convection_factor", "calibration_source"} <= set(env.proposed) and env.emissivity is None
    assert "cuprum calibrate" in env.calibration_source and "pad, pour, far" in env.calibration_source
    ctx = load_env(folder)[2]
    result = run_check(ctx, "thermal.map")
    rows = result.data["scenarios"]["main"]["measurements"]
    assert len(rows) == 3 and max(abs(r["difference_k"]) for r in rows) < 0.2
    assert "3 measured points" in result.summary
    assert "written to cuprum.toml" in capsys.readouterr().out


def test_points_that_cannot_tell_convection_from_emissivity_are_refused(tmp_path):
    temps = synthetic(tmp_path, 1.3)
    ctx = load_env(copy_board(tmp_path, "heat", toml(temps)))[2]
    found = calibrate.fit(ctx, fit_emissivity=True)
    assert found["problems"] and "alike" in found["problems"][0]
    with pytest.raises(ValueError, match="not to be kept"):
        calibrate.write(load_env(tmp_path / "boards" / "heat")[0], found)


def test_a_fit_at_its_limit_is_not_trusted(tmp_path):
    ctx = load_env(copy_board(tmp_path, "heat", toml({"pad": 26.0})))[2]       # far colder than any coefficient gives
    found = calibrate.fit(ctx)
    assert any("limit" in p for p in found["problems"])


def test_what_cannot_be_compared_is_said_and_nothing_to_fit_is_an_error(tmp_path):
    text = BASE + '\n[measurements.off]\ntemp_c = 50\nx = 500\ny = 500\nlayer = "F.Cu"\n' \
        '\n[measurements.top]\ntemp_c = 50\nref = "J1"\n\n[measurements.other]\ntemp_c = 50\nref = "J1"\nscenario = "no"\n'
    ctx = load_env(copy_board(tmp_path, "heat", text))[2]
    result = run_check(ctx, "thermal.map")
    said = [f.message for f in result.findings if "measured" in f.data]
    assert any("not on the board" in m for m in said) and any("θjc" in m for m in said) and any("no scenario 'no'" in m for m in said)
    with pytest.raises(ValueError, match="scenario"):
        calibrate.fit(ctx)
    with pytest.raises(ValueError, match="no measurements"):
        calibrate.fit(load_env(copy_board(tmp_path / "b", "heat", BASE))[2])


def test_the_worst_case_keeps_the_comparison_of_the_nominal_run(tmp_path):
    temps = synthetic(tmp_path, 1.0)
    ctx = load_env(copy_board(tmp_path, "heat", toml(temps, "[corners]\nambient_max_c = 70\n")))[2]
    declared, _rho = corners.worst_case(ctx.raw.declared, ctx.raw.merged)
    assert declared.measurements == {} and ctx.raw.declared.measurements
    nominal = run_check(ctx, "thermal.map")
    worst = type(nominal)("fail", "w", [], [], {})
    assert [f.message for f in corners.combine(nominal, worst).findings if "measured" in f.data] == \
        [f.message for f in nominal.findings if "measured" in f.data]
