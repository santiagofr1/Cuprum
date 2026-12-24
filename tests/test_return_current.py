"""Return current of the power under the sensing area (#84)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "boards"))

from boardgen import cases as C  # noqa: E402
from boards_common import BOARDS, copy_board, load_env, run_check  # noqa: E402
from cuprum.checks.returncurrent import current_through, sensing  # noqa: E402
from cuprum.solvers import dc  # noqa: E402
from phase5_common import TOML5  # noqa: E402
from test_links import LOADS, TREE  # noqa: E402


def env(tmp_path, name="ground_return", extra="", toml=None):
    if toml is None:
        toml = (BOARDS / name / "cuprum.toml").read_text() + extra
    return load_env(copy_board(tmp_path, name, toml))[2]


def with_environment(name, line):
    return (BOARDS / name / "cuprum.toml").read_text().replace("[environment]\n", f"[environment]\n{line}\n")


def run(ctx):
    return run_check(ctx, "current.return")


def test_return_under_sensing(tmp_path):
    """rho L / (w t) I of the strip between the two ground pads, load by load, and all of it under the analog tracks."""
    exp = C.ground_return_expected()
    res = run(env(tmp_path))
    assert res.status == "warn", res.summary
    [row] = res.data["rows"]
    assert row["offset_mv"] == pytest.approx(exp["offset_mv"], rel=0.01) and sorted(row["pads"]) == ["R2.1", "R3.1"]
    assert row["amps"] == pytest.approx(exp["amps"]) and row["under_amps"] == pytest.approx(exp["amps"], rel=1e-6)
    assert row["limit_mv"] == 10
    by = {r["what"]: r for r in row["by"]}
    assert by["load motor"]["mv"] == pytest.approx(exp["motor_mv"], rel=0.01)
    assert by["load fan"]["mv"] == pytest.approx(exp["fan_mv"], rel=0.01)
    assert by["load motor"]["under_amps"] == pytest.approx(8) and by["load fan"]["under_amps"] == pytest.approx(2)
    warning = next(f for f in res.findings if f.severity == "warning")
    assert "13.3 mV" in warning.message and "load motor 11.8 mV" in warning.message
    assert res.data["parts"] == ["R2", "R3"] and set(res.data["nets"]) == {"/ADC_IN", "/VREF"}
    assert "DC only" in res.summary and res.overlays


def test_healthy_twin(tmp_path):
    """The same loads, with the grounds of the sensing parts on a spur from one point of the strip."""
    res = run(env(tmp_path, "ground_return_ok"))
    assert res.status == "pass", res.summary
    [row] = res.data["rows"]
    assert row["offset_mv"] == pytest.approx(0, abs=1e-3) and row["under_amps"] == pytest.approx(0, abs=1e-3)
    assert not [f for f in res.findings if f.severity != "info"]


def test_limit_and_kind_are_settings(tmp_path):
    res = run(env(tmp_path, toml=with_environment("ground_return", "return_offset_mv = 20")))
    assert res.status == "pass" and res.data["rows"][0]["limit_mv"] == 20
    extra = '\n[nets."/ADC_IN"]\nkind = "signal"\n[nets."/VREF"]\nkind = "signal"\n'
    res = run(env(tmp_path / "off", extra=extra))
    assert res.status == "info" and "no sensing area" in res.summary


def test_hand_cases_add_to_the_tree(tmp_path):
    """A case written by hand on the ground net, away from any sensing pad, adds its current."""
    extra = ('\n[[currents]]\nname = "extra"\nnet = "GND"\n'
             'injections = [ { pad = "J4.1", amps = 2 }, { pad = "J2.1", amps = -2 } ]\n')
    res = run(env(tmp_path, extra=extra))
    [row] = res.data["rows"]
    exp = C.ground_return_expected()
    assert row["amps"] == pytest.approx(12)
    assert row["offset_mv"] == pytest.approx(exp["offset_mv"] + exp["motor_mv"] * 2 / 8, rel=0.01)
    assert {r["what"] for r in row["by"]} == {"case 'extra'", "load motor", "load fan"}


def test_without_ground_currents(tmp_path):
    res = run(env(tmp_path, toml='schema = 1\n\n[[currents]]\nname = "in"\nnet = "+12V"\n'
                                 'injections = [ { pad = "J1.1", amps = 1 }, { pad = "J3.1", amps = -1 } ]\n'))
    assert res.status == "info" and "no current returns on a ground net" in res.summary


CASES = [("ground_return", {"J2.1": -10, "J4.1": 8, "J6.1": 2}), ("Load", {"J1.3": -14.5, "R5.2": 7.25, "R41.2": 7.25}),
         ("Load", {"J1.3": -3, "U3.3": 1, "J10.2": 2}), ("Load", {"J2.1": -1, "U1.4": 1})]


@pytest.mark.parametrize("name,pads", CASES)
def test_current_through_is_conserved(tmp_path, name, pads):
    """An area that holds all the copper gets all the current, on one layer or two with vias; a part of it never more."""
    ctx = env(tmp_path, name, toml='schema = 1\n')
    res = dc.solve(ctx.board, "GND", [dc.Injection(p, a, ctx.pads(p)) for p, a in pads.items()], ctx.stack)
    total = sum(a for a in pads.values() if a > 0)
    everything = np.ones((res.grid.ny, res.grid.nx), bool)
    assert current_through(res, everything) == pytest.approx(total, rel=1e-6)
    assert current_through(res, ~everything) == 0
    rng = np.random.default_rng(1)
    for _ in range(5):
        inside = everything.copy()
        i, j = rng.integers(res.grid.ny), rng.integers(res.grid.nx)
        inside[:i] = inside[:, :j] = False
        assert current_through(res, inside) <= total * (1 + 1e-6)


def test_load(tmp_path):
    """Load: the returns of its two MOSFETs cross the analog section; the offset is compared with the 145 mV of a shunt."""
    toml = TREE + "".join(f'\n[loads.{n}]\nsupply = ["{s}"]\nground = ["{g}"]\namps = {a}\n' for n, s, g, a in LOADS)
    ctx = env(tmp_path, "Load", toml=toml)
    res = run(ctx)
    assert res.status == "warn"
    [row] = res.data["rows"]
    assert row["limit_mv"] == pytest.approx(1.45) and row["offset_mv"] > row["limit_mv"]
    assert 0 < row["under_amps"] <= row["amps"]
    assert sum(r["mv"] for r in row["by"]) == pytest.approx(row["offset_mv"], abs=0.1)
    nets, refs = sensing(ctx)
    assert {"/V_sense", "/REF25", "/I_AVG"} <= set(nets) and {"U3", "R19"} <= set(refs)
    assert not {"R5", "R41", "Q1", "Q2", "J9"} & set(refs)


def test_load_hand_case(tmp_path):
    res = run(env(tmp_path, "Load", toml=TOML5))
    [row] = res.data["rows"]
    assert res.status == "warn" and [r["what"] for r in row["by"]] == ["case 'GND return'"]
