"""The voltage budget of each load (#41): on the `budget` board against rho L / (w t), and what it refuses to evaluate."""
import json
import sys

import pytest
from boards_common import BOARDS, copy_board, load_env, run_check

from cuprum import config

sys.path.insert(0, str(BOARDS))
from boardgen.cases import budget_dims, budget_expected  # noqa: E402

TOML = (BOARDS / "budget" / "cuprum.toml").read_text()
LOCAL = TOML.replace('sense = ["J5.1"]\n', "").replace('sense_ground = ["J8.1"]\n', "")
assert LOCAL != TOML


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return copy_board(tmp_path_factory.mktemp("budget"), "budget")


def evaluate(folder, text):
    (folder / "cuprum.toml").write_text(text)
    ctx = load_env(folder)[2]
    res = run_check(ctx, "voltage.budget")
    return res, {(r["load"], r["scenario"]): r for r in res.data.get("rows", [])}, ctx


def only(folder, text):
    res, rows, _ctx = evaluate(folder, text)
    return res, rows["far", "main"]


def test_drops_from_the_dimensions(folder):
    exp = budget_expected()
    res, row = only(folder, LOCAL)
    for key in ("supply_mv", "return_mv"):
        assert row[key] == pytest.approx(exp[key], rel=0.02)
    assert row["links_mv"] == pytest.approx(exp["links_mv"]) and row["accuracy_mv"] == pytest.approx(exp["accuracy_mv"])
    assert row["effective_v"] == pytest.approx(exp["effective_v"], abs=1e-3)
    assert row["margin_mv"] == pytest.approx((exp["effective_v"] - exp["limit_v"]) * 1000, abs=1)
    assert not row["sensed"] and row["status"] == res.status == "fail"
    finding = res.findings[0]
    assert finding.severity == "error" and "Load far" in finding.message and finding.where["refs"] == ["J4"]
    used = {(p["what"], p["source"]) for p in finding.provenance}
    assert {("accuracy of U1 ±1 %", "declared"), ("tolerance of load far ±2 %", "declared"),
            ("currents of case 'tree /OUT'", "inferred")} <= used


def test_remote_sense(folder):
    exp = budget_expected()
    res, row = only(folder, TOML)
    assert row["supply_mv"] == pytest.approx(exp["sensed_supply_mv"], rel=0.02)
    assert row["return_mv"] == pytest.approx(exp["sensed_return_mv"], rel=0.02)
    assert row["links_mv"] == pytest.approx(0, abs=1e-9)                  # the link is before the sense point
    assert row["effective_v"] == pytest.approx(exp["sensed_v"], abs=1e-3)
    assert row["sensed"] and row["status"] == res.status == "pass"


def test_limits(folder):
    exp = budget_expected()
    _res, row = only(folder, LOCAL.replace("tolerance_pct = 2", "v_min = 4.8"))
    assert row["status"] == "pass" and row["margin_mv"] == pytest.approx((exp["effective_v"] - 4.8) * 1000, abs=1)
    _res, row = only(folder, LOCAL.replace("tolerance_pct = 2", "tolerance_pct = 10\nv_min = 4.95"))
    assert row["status"] == "fail" and row["limit_v"] == 4.95                             # the stricter of the two
    res, row = only(folder, LOCAL.replace("tolerance_pct = 2\n", ""))
    assert res.status == row["status"] == "info" and row["margin_mv"] is None and res.findings[0].severity == "info"
    res, row = only(folder, LOCAL.replace("accuracy_pct = 1\n", ""))
    assert row["accuracy_mv"] == 0 and ("accuracy of U1 ±0 %", "default") in {(p["what"], p["source"]) for p in res.findings[0].provenance}
    _res, row = only(folder, TOML.replace("accuracy_pct = 1", "accuracy_pct = 4"))       # too high without load
    assert row["status"] == "fail" and row["too_high"]


def test_a_sense_point_past_a_load_raises_its_voltage(folder):
    """A second load taps the strip before the sense point, which is at its far end: it sees more than nominal."""
    d, exp = budget_dims(), budget_expected()
    text = TOML.replace('sense = ["J5.1"]', 'sense = ["J4.1"]').replace('sense_ground = ["J8.1"]\n', "").replace(
        "accuracy_pct = 1", "accuracy_pct = 0") + '\n[loads.near]\nsupply = ["J5.1"]\nground = ["J7.1"]\namps = 0.001\ntolerance_pct = 0.05\n'
    _res, rows, _ctx = evaluate(folder, text)
    near = rows["near", "main"]
    past = exp["supply_mv"] * (d["l2"] - d["sense_mm"]) / (d["l1"] + d["l2"])
    assert near["supply_mv"] == pytest.approx(-past, rel=0.03)
    assert near["links_mv"] == pytest.approx(0, abs=1e-9)


def test_parallel_links_take_the_worst_path_and_grounds_must_be_joined():
    from cuprum.checks import budget
    pad = lambda net, ref: {"net": net, "pads": [ref]}
    links = [{"ref": "R1", "a": pad("A", "R1.1"), "b": pad("B", "R1.2"), "ohms": 0.01},
             {"ref": "R2", "a": pad("B", "R2.2"), "b": pad("A", "R2.1"), "ohms": 0.03}]
    at = budget._Scenario(None, {"links": links, "link_amps": {"main": {"R1": 2.0, "R2": -1.0}}, "known": {"main": []}}, "main")
    at.copper = lambda net, start, end, sign, worst: 0.0
    copper, linked, used = at.side(pad("A", "J1.1"), pad("B", "J2.1"), None, 1, "supply")
    assert linked == pytest.approx(0.03) and [l["ref"] for l in used] == ["R2"]
    with pytest.raises(budget._Unknown, match="does not reach"):
        at.side(pad("G1", "J1.2"), pad("G2", "J2.2"), None, -1, "return")


@pytest.mark.parametrize("old,new,reason", [
    ("ohms = 0.005\n", "", "resistance of link Q1 is unknown"),
    ('sense = ["J5.1"]', 'sense = ["J9.1"]', "sense pads"),
    ('volts = 5\n', "", "output voltage of U1 is unknown"),
    ('[links.Q1]\na = ["J2.1"]\nb = ["J3.1"]\nohms = 0.005\n', "", "nothing"),
])
def test_what_is_not_known_never_passes(folder, old, new, reason):
    res, row = only(folder, TOML.replace(old, new))
    assert row["status"] == "none" and res.status == "warn", row
    assert reason in row["reason"] and "not evaluated" in res.findings[0].message


def test_a_wrong_table_evaluates_no_load(folder):
    res, rows, _ctx = evaluate(folder, TOML.replace('sense = ["J5.1"]', 'sense = ["J5.7"]'))
    assert res.status == "warn" and rows["far", "main"]["status"] == "none"


def test_scenarios_and_corners(folder):
    from cuprum.runner import worst_context
    text = LOCAL.replace("amps = 5\n", "amps = { idle = 0, full = 5 }\n")
    res, rows, _ctx = evaluate(folder, text)
    assert list(rows) == [("far", "full")] and res.status == "fail"            # nothing flows in idle: not a row

    exp, d = budget_expected(), budget_dims()
    text = LOCAL + "\n[corners]\ncopper_tolerance_pct = 10\ncurrent_factor = 1.2\nresistivity_factor = 1.1\n"
    (folder / "cuprum.toml").write_text(text)
    _p, inp, ctx = load_env(folder)
    row = run_check(worst_context(ctx, inp), "voltage.budget").data["rows"][0]
    assert row["supply_mv"] == pytest.approx(exp["supply_mv"] * 1.2 * 1.1 / 0.9, rel=0.02)
    assert row["links_mv"] == pytest.approx(exp["links_mv"] * 1.2) and row["accuracy_mv"] == pytest.approx(d["volts"] * 10)


def test_new_keys_are_checked_and_kept(folder, tmp_path):
    pads = {"J1.1": "A", "J1.2": "G", "J2.1": "B"}
    ctx = config.Ctx(["A", "B", "G"], ["F.Cu"], pads.get, None, {"U1", "J1", "J2"})
    body = {"regulators": {"U1": {"accuracy_pct": -1, "sense": ["J1.1", "J2.1"], "sense_ground": ["J9.1"]}},
            "loads": {"x": {"supply": ["J1.1"], "ground": ["J1.2"], "amps": 1, "tolerance_pct": 80, "v_min": 0}}}
    _, errors = config.validate(body, ctx)
    assert sorted(e["path"] for e in errors) == ["loads.x.tolerance_pct", "loads.x.v_min", "regulators.U1.accuracy_pct",
                                                 "regulators.U1.sense", "regulators.U1.sense_ground"]
    path = tmp_path / "cuprum.toml"
    path.write_text(TOML)
    config.save_toml(path, config.load_toml(path))
    assert path.read_text() == TOML


def test_report_shows_the_table(folder):
    sync_api = pytest.importorskip("playwright.sync_api")
    from cuprum.project import find_project
    from cuprum.results import results_dir
    from cuprum.runner import run_all
    (folder / "cuprum.toml").write_text(TOML)
    _p, inp, _ctx = load_env(folder)
    project = find_project(folder)
    run_all(project, inp, selected=["voltage.budget"])
    path = next(results_dir(project).glob("*/report.html"))
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(path.as_uri())
        row = page.locator("#voltage-budget tr.main")
        assert row.get_attribute("data-status") == "pass" and "far" in row.inner_text()
        assert "after remote sense" in page.locator("#voltage-budget tr.note").inner_text()
        assert not errors
        browser.close()
