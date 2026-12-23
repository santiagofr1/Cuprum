"""Headless browser check of the current arrows and the via table (#43), the CSV downloads and the thumbnails of the
report (#59), on Load: one run of the current, drop and temperature checks."""
import csv
import io
import threading

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import SHOTS, TOML5, copy_load  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402

pytestmark = pytest.mark.slow

CHECKS = ["current.density", "current.vias", "voltage.drop", "thermal.junction"]
IMAGE = "#viewer [data-overlay='results'] image"
ARROWS = "#viewer [data-overlay='arrows'] path.arrows"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder, TOML5)
    session = Session.open(find_project(folder))
    session.run(selection=CHECKS).wait(600)
    srv = make_server(session, 9160)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 950}, accept_downloads=True)
        context.request.get(login(base))
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.on("console", lambda m: page.errors.append(m.text) if m.type in ("error", "warning") else None)
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.goto(base + "/new")
        page.wait_for_function("window.cuprum && window.cuprum.viewer.board", timeout=90000)
        page.locator(".work > nav button", has_text="Review").click()
        page.locator(".review-list #groups button[data-group='Current']").click()
        page.wait_for_selector(IMAGE, state="attached")
        yield page, session, base
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def test_arrows_over_the_density_map(app):
    page, _, _ = app
    button = page.locator("#arrows-btn")
    assert button.is_enabled() and page.locator(ARROWS).count() == 0
    button.click()
    page.wait_for_selector(ARROWS, state="attached")
    assert button.get_attribute("aria-pressed") == "true"
    assert page.locator(ARROWS).last.get_attribute("d").count("M") > 20
    order = page.evaluate("() => [...document.querySelectorAll('#viewer [data-overlay]')].map(g => g.dataset.overlay)")
    assert order == ["results", "arrows"]
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(SHOTS / "arrows.png"))
    page.evaluate("""() => { const v = window.cuprum.viewer;
        const p = v.board.pads.find(p => p.id === 'J1.2'); v.zoomTo(p.x, p.y, 25); }""")
    page.screenshot(path=str(SHOTS / "arrows_zoom.png"))
    page.locator(".review-list #groups button[data-group='Voltage']").click()
    page.wait_for_selector(ARROWS, state="detached")
    assert button.is_disabled() and "current density" in button.get_attribute("title")
    page.locator(".review-list #groups button[data-group='Current']").click()
    page.wait_for_selector(ARROWS, state="attached")
    page.locator(".work > nav button", has_text="Setup").click()
    assert page.locator(ARROWS).count() == 0
    page.locator(".work > nav button", has_text="Review").click()
    page.wait_for_selector(ARROWS, state="attached")


def test_the_via_table_locates_on_the_board(app):
    page, _, _ = app
    rows = page.locator("#via-table tbody tr")
    assert rows.count() > 0
    amps = [float(t) for t in rows.locator("td:nth-child(2)").all_inner_texts()]
    assert amps == sorted(amps, reverse=True)
    before = page.locator("#viewer svg").first.get_attribute("viewBox")
    rows.first.locator("button").click()
    assert page.locator("#viewer .marks [data-mark='finding']").count() == 1
    assert page.locator("#viewer svg").first.get_attribute("viewBox") != before
    page.locator("#via-table").scroll_into_view_if_needed()
    page.screenshot(path=str(SHOTS / "vias.png"))


def test_the_tables_are_downloaded_as_csv(app):
    page, _, _ = app
    for name, column in (("findings", "severity"), ("vias", "allowed_amps"), ("drops", "drop_mv"), ("temperatures", "t_max_c")):
        with page.expect_download() as got:
            page.locator(f"#exports a[data-table='{name}']").click()
        assert got.value.suggested_filename.endswith(f"-{name}.csv")
        with open(got.value.path(), encoding="utf-8") as f:
            rows = list(csv.DictReader(io.StringIO(f.read())))
        assert rows and column in rows[0], name


def test_the_report_has_a_thumbnail_for_each_placed_finding(app):
    page, session, base = app
    report = page.context.new_page()
    report.errors = []
    report.on("pageerror", lambda e: report.errors.append(str(e)))
    report.goto(base + "/api/report")
    placed = [f for f in session.results().findings()["findings"]
              if isinstance(f["where"].get("x"), (int, float)) and isinstance(f["where"].get("y"), (int, float))]
    figures = report.locator("figure.thumb")
    assert placed and figures.count() == len(placed)
    report.click("#r-expand")
    first = figures.first
    first.scroll_into_view_if_needed()
    first.locator("svg use").wait_for(state="attached")
    assert first.locator("svg circle.thumb-mark").count() == 1
    assert "mm" in first.locator("figcaption").inner_text() and "x " in first.locator("figcaption").inner_text()
    report.screenshot(path=str(SHOTS / "report_thumbs.png"))
    report.evaluate("window.dispatchEvent(new Event('beforeprint'))")
    assert report.locator("figure.thumb svg circle.thumb-mark").count() == len(placed)
    assert not report.errors, report.errors
    report.close()


def test_no_console_errors(app):
    assert not app[0].errors, app[0].errors
