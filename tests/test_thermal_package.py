"""The JEDEC two-resistor model of a part (#53): junction to board through theta_jb, to the air through theta_jc and its case."""
import numpy as np
import pytest

from boards_common import BOARDS, copy_board, load_env, run_check
from cuprum import calibrate
from cuprum.checks import thermal_data as td
from cuprum.geometry import Grid
from cuprum.model.settings import MeasurementSettings
from cuprum.solvers import thermal as th
from cuprum.solvers.thermal_board import covered_by

N, H, P = 10, 1.0, 0.05                 # 10 x 10 mm of full copper under a weak film: isothermal within 1 %
SIDE = 4                                # mm of the package
BOARD, CASE = 100e-6, SIDE ** 2 * 1e-6  # m2 of one face, and of the case


def model(theta_jc, theta_jb=20.0, area=CASE, power=P):
    cells = np.zeros((N, N), bool)
    cells[3:7, 3:7] = True
    ones = np.ones((N, N))
    package = th.Package("U1", power, theta_jb, theta_jc, [cells, np.zeros((N, N), bool)], area)
    covered = {"top": np.where(cells, 1.0, 0.0)} if area else {}
    return th.Model(1.0, ones.astype(bool), [70e-6] * 2, [ones, ones], [1.5], 0.8e-3, [0 * ones, 0 * ones], 25.0,
                    packages=[package], covered=covered)


def solve(m):
    return th.solve(m, radiation=False, h_fixed=H)


@pytest.mark.parametrize("theta_jc", [0.0, 15.0, 500.0])
def test_against_the_two_resistor_circuit_worked_out_by_hand(theta_jc):
    sol = solve(model(theta_jc))
    g_board, g_jb = H * (2 * BOARD - CASE), 1 / 20.0          # the case hides that much of the top face
    g_case = 1 / (theta_jc + 1 / (H * CASE))
    # nodes junction and board: [g_jb + g_case, -g_jb; -g_jb, g_jb + g_board] x = [P, 0]
    junction, board = np.linalg.solve([[g_jb + g_case, -g_jb], [-g_jb, g_jb + g_board]], [P, 0])
    part = sol.packages[0]
    assert part["t_junction"] - 25 == pytest.approx(junction, rel=0.01)
    assert part["to_air_w"] == pytest.approx(g_case * junction, rel=0.01)
    assert part["t_case"] - 25 == pytest.approx(junction - theta_jc * g_case * junction, rel=0.01)
    assert part["to_board_w"] + part["to_air_w"] == pytest.approx(P, rel=1e-6)
    assert sol.q_case_w == pytest.approx(part["to_air_w"]) and sol.q_out == pytest.approx(P, rel=1e-6)
    assert sol.balance_err < 1e-6


def test_without_a_known_case_area_all_the_heat_goes_through_theta_jb():
    m = model(15.0, area=0.0)
    sol = solve(m)
    part = sol.packages[0]
    under = sol.T[0][m.packages[0].cells[0]].mean()
    assert part["to_air_w"] == 0 and part["to_board_w"] == pytest.approx(P)
    assert part["t_junction"] == pytest.approx(under + P * 20.0)


def test_natural_convection_and_radiation_from_the_case_balance():
    m = model(25.0, power=0.3)
    sol = th.solve(m)
    part = sol.packages[0]
    conv, rad, _ = th.face_h(m, part["t_case"] - 25, "top")
    assert part["to_air_w"] == pytest.approx(CASE * float(conv + rad) * (part["t_case"] - 25), rel=1e-4)
    assert part["t_junction"] - part["t_case"] == pytest.approx(25.0 * part["to_air_w"], rel=1e-4)
    assert sol.q_out == pytest.approx(0.3, rel=1e-4)
    # a lower theta_jc moves heat from the board to the air and cools the junction
    better = th.solve(model(1.0, power=0.3)).packages[0]
    assert better["to_air_w"] > part["to_air_w"] and better["t_junction"] < part["t_junction"]


def test_covered_fraction_of_the_cells():
    g = Grid(1.0, (0, 0, 10, 10))
    f = covered_by((2.0, 3.0, 6.5, 5.0), g)
    assert f.sum() == pytest.approx(4.5 * 2.0) and f.max() == pytest.approx(1.0)


def test_a_part_with_both_resistances_on_a_board(tmp_path):
    toml = (BOARDS / "tree" / "cuprum.toml").read_text() + "\n[parts.U1]\ntheta_jb = 10\ntheta_jc = 30\n\n[parts.U2]\ntheta_jb = 8\n"
    ctx = load_env(copy_board(tmp_path, "tree", toml))[2]
    res = td.outcome(ctx, "main").result
    u1, u2 = res.parts["U1"], res.parts["U2"]
    assert u1["to_board_w"] + u1["to_air_w"] == pytest.approx(u1["power_w"], rel=1e-4) and u1["to_air_w"] > 0
    assert u1["t_junction"] > u1["t_case"] > res.ambient and "t_junction" not in u2
    b = res.balance()
    assert b["out"]["part_cases"] == pytest.approx(u1["to_air_w"]) and b["error"] < 1e-3 and abs(b["unplaced"]) < 1e-9
    assert calibrate.predict(res, ctx.board, MeasurementSettings(temp_c=50, ref="U1"))[0] == u1["t_case"]
    found = run_check(ctx, "thermal.junction")
    row = next(r for r in found.data["rows"] if r["ref"] == "U1")
    assert row["t_junction"] == pytest.approx(u1["t_junction"]) and row["to_air_w"] == pytest.approx(u1["to_air_w"])
    assert any("two-resistor" in f.message for f in found.findings)
