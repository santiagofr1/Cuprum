"""Energy balance of the thermal solve (#54): the pure model, the finding, and the table in the page and the report."""
import json
import threading

import numpy as np
import pytest

from boards_common import saved
from cuprum.checks import Finding
from cuprum.checks.thermal import _balance_findings
from cuprum.solvers import thermal as th
from cuprum.solvers.thermal_board import ThermalResult
from mini_board import write_mini
from server_common import login


def result(layers=2, n=30, qc=0.002, radiation=False, h_fixed=10.0, **kw):
    """A ThermalResult around a uniform plate: every cell gets qc W on every layer."""
    inside = np.ones((n, n), bool)
    m = th.Model(1.0, inside, [35e-6] * layers, [np.ones((n, n)) for _ in range(layers)], [1.6] * (layers - 1), 1.6e-3 / layers,
                 [np.full((n, n), qc) for _ in range(layers)], 25.0)
    sol = th.solve(m, radiation=radiation, h_fixed=h_fixed)
    res = ThermalResult("main", 25.0, 1.0, 0.0, 0.0, [f"L{i}" for i in range(layers)], {}, sol, inside)
    res.heat_parts_w = qc * n * n * layers
    for k, v in kw.items():
        setattr(res, k, v)
    return res, sol


def test_uniform_plate_out_equals_in_and_faces_are_symmetric():
    res, sol = result()
    b = res.balance()
    assert b["in"]["parts"] == pytest.approx(0.002 * 900 * 2) and b["in"]["copper"] == 0
    assert b["in_total"] == pytest.approx(b["out_total"], rel=1e-6) and b["error"] < 1e-6
    assert b["solver_in"] == pytest.approx(b["in_total"]) and abs(b["unplaced"]) < 1e-9
    out = b["out"]
    assert out["top_convection"] == pytest.approx(out["bottom_convection"], rel=1e-6)       # same h, same rise (fixed h, symmetric)
    assert out["top_radiation"] == 0 and out["bottom_radiation"] == 0                       # radiation off
    assert sum(out.values()) == pytest.approx(b["out_total"], rel=1e-9)


def test_radiation_is_split_from_convection():
    res, sol = result(radiation=True, h_fixed=None)
    out = res.balance()["out"]
    assert out["top_radiation"] > 0 and out["bottom_radiation"] > 0
    assert out["top_convection"] > out["bottom_convection"]                                   # natural convection: top is double
    assert sum(out.values()) == pytest.approx(sol.q_out, rel=1e-9)
    h = sol.h
    assert out["top_radiation"] / (out["top_convection"] + out["top_radiation"]) == pytest.approx(h["rad_top"] / (h["conv_top"] + h["rad_top"]))


def test_one_layer_shares_the_nodes_between_both_faces():
    res, sol = result(layers=1)
    b = res.balance()
    assert b["in_total"] == pytest.approx(b["out_total"], rel=1e-6)
    assert b["out"]["top_convection"] == pytest.approx(b["out"]["bottom_convection"], rel=1e-6)
    assert sum(b["out"].values()) == pytest.approx(sol.q_out, rel=1e-9)


def test_unplaced_heat_shows_up():
    res, _ = result()
    res.heat_parts_w += 0.5                                  # a source that was counted but never put on a node
    b = res.balance()
    assert b["unplaced"] == pytest.approx(0.5) and b["error"] > 0.01


def test_copper_and_not_included_terms():
    res, _ = result(loss1_w=0.3, loss2_w=0.4, lost_w=0.05, via_loss_w=0.02, parts_not_applied={"U1": 0.7}, heatsinks=["Q1"], second_pass=True)
    b = res.balance()
    assert b["in"]["copper"] == pytest.approx(0.35)
    assert b["not_included"] == {"via_barrels": 0.02, "outside_outline": 0.05, "parts_not_applied": {"U1": 0.7}, "heatsinks": ["Q1"]}
    res.second_pass = False
    assert res.balance()["in"]["copper"] == pytest.approx(0.3)
    assert res.summary()["balance"]["in_total"] == pytest.approx(res.balance()["in_total"])


def balance(**kw):
    b = {"in": {"parts": 2.05, "copper": 0.36}, "in_total": 2.41, "solver_in": 2.41, "unplaced": 0.0,
         "out": {"top_convection": 1.0, "top_radiation": 0.31, "bottom_convection": 0.8, "bottom_radiation": 0.3}, "out_total": 2.41,
         "error": 0.0002, "not_included": {"via_barrels": 0.0, "outside_outline": 0.0, "parts_not_applied": {}, "heatsinks": []}}
    b.update(kw)
    return b


def test_finding_text_and_severities():
    findings = []
    status = _balance_findings(findings, "", balance(), "pass")
    assert [f.severity for f in findings] == ["info"] and status == "pass"
    assert findings[0].message == "Energy balance: 2.41 W in (parts 2.05, copper 0.36), 2.41 W out (top 1.31, bottom 1.1), error 0.02 %"
    findings = []
    assert _balance_findings(findings, "[x] ", balance(error=0.0123), "pass") == "warn"
    assert [f.severity for f in findings] == ["warning"] and findings[0].message.startswith("[x] Energy balance:") and "error 1.2 %" in findings[0].message
    findings = []
    ni = {"via_barrels": 0.05, "outside_outline": 0.0, "parts_not_applied": {"U1": 0.3}, "heatsinks": []}
    _balance_findings(findings, "", balance(not_included=ni), "pass")
    assert [f.severity for f in findings] == ["info", "warning"]
    assert "parts without a pad inside the outline" in findings[1].message and "0.3 W" in findings[1].message
    findings = []
    ni = {"via_barrels": 0.05, "outside_outline": 0.0, "parts_not_applied": {}, "heatsinks": ["Q1"]}      # 2 %: below the 5 %
    _balance_findings(findings, "", balance(not_included=ni), "pass")
    assert [f.severity for f in findings] == ["info"]


# ---------------------------------------------------------------- the page and the report
@pytest.fixture
def served(tmp_path, monkeypatch):
    from cuprum.project import find_project
    from cuprum.api.http import make_server
    from cuprum.session import Session
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = tmp_path / "Mini"
    write_mini(folder)
    (folder / "cuprum.toml").write_text('[parts.R1]\npower_w = 1.5\n\n[run]\nchecks = ["thermal.map"]\n')
    store = Session.open(find_project(folder))
    srv = make_server(store, 8899)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield store, f"http://127.0.0.1:{srv.server_address[1]}", folder
    srv.shutdown()
    srv.server_close()


def test_balance_in_the_run_tab_and_the_report(served):
    sync_api = pytest.importorskip("playwright.sync_api")
    store, base, folder = served
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(login(base))
        page.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=60000)
        page.locator("#tabs button", has_text="Run").click()
        page.click("#run-btn")
        page.wait_for_selector("#report-open", timeout=120000)
        data = saved(folder)
        thermal = next(r for r in data["checks"] if r["id"] == "thermal.map")
        b = thermal["data"]["scenarios"]["main"]["balance"]
        assert b["in"]["parts"] == pytest.approx(1.5) and b["error"] < 0.01 and abs(b["unplaced"]) < 1e-6
        messages = [f["message"] for f in thermal["findings"]]
        assert any(m.startswith("Energy balance: 1.5 W in (parts 1.5, copper 0)") for m in messages), messages
        page.locator("#view-nav button", has_text="Thermal").click()
        page.wait_for_selector("#energy-balance")
        text = page.inner_text("#energy-balance")
        for word in ("In", "Out", "Parts", "Copper", "Top, convection", "Bottom, radiation", "Error", "Not included", "Via barrels"):
            assert word in text
        assert page.locator("#energy-balance table").evaluate("t => t.getBoundingClientRect().width") <= 440
        assert page.locator("#energy-balance").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        report = browser.new_page(viewport={"width": 1200, "height": 900})
        report.on("pageerror", lambda e: errors.append(str(e)))
        report.goto(login(base))                        # a new page shares no cookie
        report.goto(base + "/api/report")
        report.wait_for_selector("#energy-balance")
        assert "Top, convection" in report.inner_text("#energy-balance")
        assert errors == []
        browser.close()
