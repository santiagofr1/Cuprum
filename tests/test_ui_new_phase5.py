"""Phase 5 in the browser: scenario field, SOA editor, temperature map, board temperatures in the Parts tab."""
import threading
import tomllib

import pytest

from phase5_common import SHOTS, copy_load, TOML5
from server_common import login
from ui_new_common import group, ready, run, tab  # noqa: E402

# ---------------------------------------------------------------- the form (headless browser)
sync_api = pytest.importorskip("playwright.sync_api")



@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum.project import find_project
    from cuprum.api.http import make_server
    from cuprum.session import Session
    folder = tmp_path_factory.mktemp("ui5") / "Load"
    copy_load(folder)
    (folder / "cuprum.toml").write_text(TOML5)
    store = Session.open(find_project(folder))
    srv = make_server(store, 8885)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", folder
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def page(app):
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        pg = browser.new_page(viewport={"width": 1500, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        pg.errors = errors
        pg.goto(login(app[0]))
        ready(pg)
        yield pg
        browser.close()


def test_form_scenario_and_soa(page, app):
    tab(page, "Currents")
    page.locator(".case-item", has_text="GND return").click()
    assert page.input_value("#scenario") == "full load"
    assert "happen at the same time" in page.inner_text(".case-detail")
    opts = page.locator("button.chip[data-scenario]").evaluate_all("els => els.map(e => e.dataset.scenario)")
    assert "full load" in opts and "main" in opts
    page.fill("#scenario", "return only")
    assert page.locator("#dirty.dirty").count() == 1
    page.screenshot(path=str(SHOTS / "cuprum_f5_currents.png"))
    tab(page, "Parts")
    assert page.locator("#tab-body tr[data-ref='Q1'] button.soa-toggle").count() == 1
    assert page.locator("#tab-body tr[data-ref='R5'] button.soa-toggle").count() == 0
    page.locator("#tab-body tr[data-ref='Q1'] button.soa-toggle").click()
    page.locator(".soa-add:visible").click()
    row = page.locator("tr.soa-detail:visible .soa-row").last
    row.locator("input").nth(0).fill("10")
    row.locator("input").nth(1).fill("6")
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    data = tomllib.loads((app[1] / "cuprum.toml").read_text())
    assert data["parts"]["Q1"]["soa"] == [[10, 6]]
    assert [c.get("scenario", "main") for c in data["currents"]] == ["full load"] * 3 + ["return only"]
    page.locator("#tab-body tr[data-ref='Q1'] button.soa-toggle").click()
    page.locator("#tab-body tr[data-ref='Q1'] td.name button.rowname").click()
    # put the scenario back so the run below solves one scenario
    tab(page, "Currents")
    page.locator(".case-item", has_text="GND return").click()
    page.fill("#scenario", "full load")
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    assert tomllib.loads((app[1] / "cuprum.toml").read_text())["currents"][3]["scenario"] == "full load"
    assert not page.errors, page.errors


def test_run_and_temperature_map(page, app):
    group(page, "Thermal")
    run(page)
    page.click("#checks-btn")
    assert page.locator("#check-picker .check").count() >= 18
    for cid in ("thermal.map", "parts.resistors"):
        assert page.locator(f"#check-picker .check[data-check='{cid}']").count() == 1
    page.keyboard.press("Escape")
    options = page.locator("#map-select option").all_inner_texts()
    temp = next(o for o in options if o.startswith("Coupled heat map") and "F.Cu" in o)
    page.select_option("#map-select", label=temp)
    assert page.locator("#viewer [data-overlay='results'] image").count() == 1
    assert "°C" in page.inner_text("#colorbar")
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "cuprum_f5_thermal.png"))
    page.locator("#findings .finding", has_text="power unknown").first.click()
    assert page.locator("#viewer .fp-hl-rect, #viewer circle.mark:not([data-marker] *)").count() >= 1
    tab(page, "Parts")
    page.wait_for_function("document.querySelector('td.temp[data-ref=\"R5\"]').textContent.length > 0")
    t = float(page.inner_text("td.temp[data-ref='R5']"))
    assert 30 < t < 100
    page.locator("#tab-body tr[data-ref='Q1'] button.soa-toggle").click()
    page.locator("#tab-body tr[data-ref='R5'] td.name button.rowname").click()
    page.screenshot(path=str(SHOTS / "cuprum_f5_parts.png"))
    tab(page, "Environment")
    page.wait_for_function("document.querySelector('#convection-last').textContent.includes('W/m²K')")
    assert "natural" in page.inner_text("#convection-model")
    page.locator("[data-path='environment.airflow'] select").select_option("forced")
    page.locator("[data-path='environment.air_speed_ms'] input").fill("2")
    assert "forced" in page.inner_text("#convection-model")
    assert not page.errors, page.errors
