"""Headless browser check of the Stackup tab (#94) and of a run with a what-if of it (#44), on Load."""
import threading

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import SHOTS, TOML5, copy_load  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402

pytestmark = pytest.mark.slow

CHECKS = ["voltage.drop", "thermal.map"]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder, TOML5)
    session = Session.open(find_project(folder))
    session.set_selection(CHECKS)
    session.run().wait(600)
    srv = make_server(session, 9170)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 950})
        context.request.get(login(base))
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.on("console", lambda m: page.errors.append(m.text) if m.type in ("error", "warning") else None)
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.goto(base + "/new")
        page.wait_for_function("window.cuprum && window.cuprum.viewer.board", timeout=90000)
        yield page, session, base
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def height(page, layer):
    return float(page.locator(f"#cross-section rect[data-layer='{layer}']").get_attribute("height"))


def test_the_cross_section_shows_each_layer_and_where_it_comes_from(app):
    page, _, _ = app
    page.get_by_role("tab", name="Stackup").click()
    page.wait_for_selector("#cross-section rect")
    assert page.locator("#cross-section rect").count() == 3
    assert page.locator("#use-board-stackup").is_checked()
    assert page.locator("#stackup-table input").count() == 0
    copper = page.locator("#stackup-table tr[data-layer='F.Cu']")
    assert "70 µm" in copper.inner_text() and copper.locator("[data-source='declared']").count() == 1
    core = page.locator("#stackup-table tr[data-layer='dielectric 1']")
    assert "1.6 mm" in core.inner_text() and core.locator("[data-source='missing']").count() == 4
    assert height(page, "dielectric 1") / height(page, "F.Cu") == pytest.approx(1.6 / (0.07 * 5), rel=0.01)
    page.screenshot(path=str(SHOTS / "stackup.png"))


def test_a_what_if_is_saved_apart_and_run_apart(app):
    page, session, _ = app
    real = session.results().id
    page.locator("#use-board-stackup").uncheck()
    before = height(page, "F.Cu")
    for name in ("F.Cu", "B.Cu"):
        page.locator(f"#stackup-table tr[data-layer='{name}'] input").fill("35")
    assert height(page, "F.Cu") < before
    page.locator("#save").click()
    page.wait_for_selector("#form-status.ok")
    text = (session.project.dir / "cuprum.toml").read_text()
    assert 'copper_um = { "F.Cu" = 70, "B.Cu" = 70 }' in text                   # what was declared, as it was
    assert text.split("[what_if]")[1].strip() == 'copper_um = { "F.Cu" = 35, "B.Cu" = 35 }'
    page.screenshot(path=str(SHOTS / "stackup_what_if.png"))
    page.locator("#run-what-if").click()
    page.wait_for_selector(".mapbar .what-if", timeout=600000)
    assert "F.Cu copper: 70 µm → 35 µm" in page.locator(".mapbar .what-if").inner_text()
    assert "What-if" in page.locator("#board-state").inner_text()
    assert page.locator("#accept-reason").count() == 0
    what_if = session.history()[0]
    assert what_if["what_if"] and session.results().id == real
    assert what_if["id"] in page.locator("#report-open").get_attribute("href")
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(SHOTS / "review_what_if.png"))


def test_the_report_says_it_is_a_what_if(app):
    page, _, base = app
    report = page.context.new_page()
    report.errors = []
    report.on("pageerror", lambda e: report.errors.append(str(e)))
    report.goto(base + page.locator("#report-open").get_attribute("href"))
    assert "not of the board as it is" in report.locator(".what-if-banner").inner_text()
    assert report.title().startswith("What-if")
    report.screenshot(path=str(SHOTS / "report_what_if.png"))
    report.goto(base + "/api/report")
    assert report.locator(".what-if-banner").count() == 0
    assert not report.errors, report.errors
    report.close()


def test_the_board_run_and_the_comparison(app):
    page, _, _ = app
    page.locator("#show-real").click()
    page.wait_for_selector("#show-what-if")
    assert page.locator(".mapbar .what-if").count() == 0
    page.locator("#show-what-if").click()
    page.wait_for_selector("#compare-real")
    page.locator("#compare-real").click()
    page.wait_for_selector(".comparebar .what-if")
    assert "Now is a what-if run" in page.locator(".comparebar .what-if").inner_text()
    assert "what-if" in page.locator("#run-after option:checked").inner_text()
    assert "what-if" not in page.locator("#run-before option:checked").inner_text()
    assert page.locator("#split-btn").get_attribute("aria-pressed") == "true"
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(SHOTS / "compare_what_if.png"))


def test_the_board_stackup_again(app):
    page, session, _ = app
    page.locator(".work > nav button", has_text="Setup").click()
    page.get_by_role("tab", name="Stackup").click()
    page.locator("#use-board-stackup").check()
    assert page.locator("#stackup-table input").count() == 0 and page.locator("#run-what-if").is_disabled()
    page.locator("#save").click()
    page.wait_for_selector("#form-status.ok")
    assert "[what_if]" not in (session.project.dir / "cuprum.toml").read_text()


def test_no_console_errors(app):
    assert not app[0].errors, app[0].errors
