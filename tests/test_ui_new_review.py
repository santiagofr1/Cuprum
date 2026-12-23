"""Headless browser check of the Review step and the Run controls of the new interface (#76), on Load: a quick run
for the Run controls and a full one for the maps."""
import threading
import tomllib

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import SHOTS, TOML5, copy_load  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402

GROUPS = ".review-list #groups button"
FINDINGS = "#findings .finding"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder, TOML5)
    srv = make_server(Session.open(find_project(folder)), 9060)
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
        page.goto(base + "/new")
        page.wait_for_function("window.cuprum && window.cuprum.viewer.board", timeout=90000)
        page.wait_for_selector("#checks-btn:has-text('of')")
        SHOTS.mkdir(parents=True, exist_ok=True)
        yield page, folder, base
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def stored(folder):
    return tomllib.loads((folder / "cuprum.toml").read_text(encoding="utf-8"))


def step(page, name):
    page.locator(".work > nav button", has_text=name).click()


def group(page, name):
    page.locator(f"{GROUPS}[data-group='{name}']").click()


def ids(page):
    return page.locator(FINDINGS).evaluate_all("l => l.map(n => n.dataset.id)")


def current(page):
    return page.locator(f"{FINDINGS}[aria-current]").evaluate_all("l => l.map(n => n.dataset.id)")


def test_the_selection_of_checks_is_saved(app):
    page, folder, _ = app
    page.click("#checks-btn")
    total = page.locator("#check-picker .check input:not([disabled])").count()
    assert page.locator("#run-estimate").inner_text() == f"{total} of {total} checks, time unknown"
    assert page.locator("#check-picker [data-box='history.changes']").is_disabled()
    page.locator("#check-picker [data-box='circuit.spice']").uncheck()
    page.wait_for_function("document.querySelector('#run-estimate').textContent.startsWith('%d of')" % (total - 1))
    assert page.locator("#check-picker [data-box='group:Circuit']").evaluate("b => b.indeterminate")
    page.wait_for_timeout(300)
    assert "circuit.spice" not in stored(folder)["run"]["checks"]
    assert stored(folder)["currents"]
    page.screenshot(path=str(SHOTS / "review_checks.png"))
    page.click("#run-no-boxes")
    page.wait_for_function("document.querySelector('#run-btn').disabled")
    page.click("#run-all-boxes")
    page.wait_for_function("!document.querySelector('#run-btn').disabled")
    page.keyboard.press("Escape")
    assert page.locator("#check-picker").count() == 0


def test_run_with_progress_and_cancel(app):
    page, folder, _ = app
    step(page, "Review")
    assert "No results yet" in page.inner_text("#board-state")
    page.click("#run-btn")
    page.wait_for_selector("#run-progress")
    assert page.locator("#run-btn").is_disabled()
    page.click("#cancel-btn")
    page.wait_for_selector("#run-msg:has-text('Run cancelled')", timeout=120000)
    assert page.locator("#report-open").count() == 0 and not (folder / "cuprum-results" / "latest").exists()
    page.click("button[data-mode='quick']")
    assert page.inner_text("#run-btn") == "Run quick"
    page.click("#run-btn")
    page.wait_for_selector("#run-progress")
    page.wait_for_selector("#report-open", timeout=300000)
    page.wait_for_selector("#board-state:has-text('Quick run')")
    assert "up to date" in page.inner_text("#board-state")
    assert page.inner_text("#run-btn").startswith("Run quick · ")
    assert page.get_attribute("#report-save", "href") == "/api/report?download=1"
    with page.expect_download() as got:
        page.click("#report-save")
    assert got.value.suggested_filename == "Load-cuprum-report.html"
    # the quick run has no maps: the rest is looked at on a full one
    quick = page.inner_text("#counts")
    page.click("button[data-mode='full']")
    page.click("#run-btn")
    page.wait_for_selector("#run-progress")
    page.wait_for_selector("#board-state:has-text('Full run')", timeout=300000)
    assert page.inner_text("#counts") != quick


def test_groups_and_findings(app):
    page, _, _ = app
    assert page.locator(GROUPS).count() >= 6
    for label in page.locator(f"{GROUPS} .label").all_inner_texts():
        assert label in ("Pass", "Skipped", "Not run") or label.split()[1] in ("fail", "warn", "info"), label
    assert page.locator("#counts .badge").count() == 6
    group(page, "Current")
    assert page.inner_text("#group-summary").startswith("Current: ")
    numbers = [int(n) for n in page.locator(f"{FINDINGS} .num").all_inner_texts()]
    assert numbers and numbers == list(range(1, len(numbers) + 1))
    assert page.locator("#viewer [data-marker]").count() > 0
    shapes = page.locator("#viewer [data-marker] > :first-child").evaluate_all("l => [...new Set(l.map(n => n.tagName))]")
    assert shapes and set(shapes) <= {"rect", "path", "circle"}
    page.locator("[data-filter='warning']").uncheck()
    page.locator("[data-filter='info']").uncheck()
    assert page.locator(f"{FINDINGS}:not(.sev-error)").count() == 0
    page.locator("[data-filter='warning']").check()
    page.locator("[data-filter='info']").check()
    assert len(ids(page)) == len(numbers)
    # a group where nothing ran says why
    group(page, "Circuit")
    assert "Skipped: " in page.inner_text("#group-view")
    group(page, "Thermal")
    page.locator("#thermal-parts td button").first.click()
    assert page.locator("#viewer .fp-hl-rect").count() == 1


def test_keyboard_and_selection_shared_with_the_board(app):
    page, _, _ = app
    group(page, "Current")
    page.locator("#viewer").focus() if page.locator("#viewer[tabindex]").count() else page.evaluate("document.activeElement.blur()")
    order = ids(page)
    page.keyboard.press("j")
    assert current(page) == order[:1]
    assert page.locator("#finding-inspector").get_attribute("data-id") == order[0]
    page.keyboard.press("j")
    assert current(page) == order[1:2]
    page.keyboard.press("k")
    assert current(page) == order[:1]
    page.click("#next-finding")
    assert current(page) == order[1:2]
    page.click("#prev-finding")
    before = page.evaluate("window.cuprum.viewer.view.s")
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Enter")
    assert page.evaluate("window.cuprum.viewer.view.s") > before
    assert "Inputs used" in page.inner_text("#finding-inspector")
    page.keyboard.press("a")
    assert page.evaluate("document.activeElement.id") == "accept-reason"
    page.keyboard.type("j1")                                    # typed, not taken as keys
    assert page.input_value("#accept-reason") == "j1" and current(page) == order[:1]
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Escape")
    assert current(page) == [] and page.locator("#finding-inspector").count() == 0
    page.keyboard.press("2")
    second = page.locator(GROUPS).nth(1).get_attribute("data-group")
    assert page.locator("#group-view").get_attribute("data-group") == second
    group(page, "Current")
    page.evaluate("window.cuprum.viewer.fit()")
    marker = page.locator("#viewer [data-marker]").last          # the one on top
    ident = marker.get_attribute("data-marker")
    marker.click()
    assert current(page) == [ident] and page.locator("#finding-inspector").get_attribute("data-id") == ident


def test_map_and_legend(app):
    page, _, _ = app
    group(page, "Current")
    assert page.input_value("#map-select").startswith("density:")
    assert page.locator("#viewer [data-overlay='results'] image").count() == 1
    assert "I allowed" in page.inner_text("#colorbar") and page.locator("#colorbar .grad").count() == 1
    page.fill("#map-opacity", "50")
    assert page.locator("#viewer [data-overlay='results']").evaluate("g => g.style.opacity") == "0.5"
    page.evaluate("window.cuprum.viewer.fit()")
    page.locator(FINDINGS).first.click()
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "review_current.png"))
    page.select_option("#map-select", value="")
    assert page.locator("#viewer [data-overlay='results']").count() == 0 and page.inner_text("#colorbar") == ""
    group(page, "Voltage")
    assert page.locator("#viewer [data-overlay='results'] image").count() == 1
    step(page, "Setup")                                          # nothing of the review stays on the board
    assert page.locator("#viewer [data-overlay='results'], #viewer [data-marker]").count() == 0
    step(page, "Review")
    assert page.locator("#group-view").get_attribute("data-group") == "Voltage"
    assert page.locator("#viewer [data-overlay='results'] image").count() == 1


def test_accept_writes_the_reason_to_the_toml(app):
    page, folder, _ = app
    group(page, "Current")
    found = page.locator(f"{FINDINGS}.sev-error, {FINDINGS}.sev-warning").first
    ident = found.get_attribute("data-id")
    found.click()
    assert page.locator("#accept-btn").is_disabled()
    page.fill("#accept-reason", "measured on the bench")
    page.click("#accept-btn")
    page.wait_for_selector("#accepted-reason")
    assert "measured on the bench" in page.inner_text("#accepted-reason")
    assert stored(folder)["accept"] == [{"id": ident, "reason": "measured on the bench"}]
    assert "accepted" in page.locator(f"{FINDINGS}[data-id='{ident}']").inner_text()
    page.screenshot(path=str(SHOTS / "review_accepted.png"))
    page.locator("[data-filter='accepted']").uncheck()
    assert ident not in ids(page)
    page.locator("[data-filter='accepted']").check()


def test_unsaved_settings_are_asked_about_before_a_run(app):
    page, _, _ = app
    step(page, "Setup")
    page.get_by_role("tab", name="Environment").click()
    box = page.locator("#tab-body input[type=number]").first
    box.fill("31")
    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    page.click("#run-btn")
    assert asked and "unsaved" in asked[0] and page.locator("#run-progress").count() == 0
    page.once("dialog", lambda d: d.accept())
    page.click("#run-btn")
    page.wait_for_selector("#run-progress")
    page.wait_for_selector("#report-open", timeout=300000)
    assert page.locator("#dirty.clean").count() == 1
    step(page, "Review")


def test_run_on_save_and_reattaching(app):
    page, folder, base = app
    page.check("#watch-box")
    page.wait_for_timeout(500)
    before = page.inner_text("#board-state")
    board = folder / "Load.kicad_pcb"
    board.write_text(board.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    page.wait_for_selector("#run-progress", timeout=30000)
    page.reload()                                                # a run is going: the page takes it up again
    page.wait_for_selector("#run-progress", timeout=30000)
    assert page.is_checked("#watch-box")
    page.wait_for_selector("#report-open", timeout=300000)
    assert "up to date" in page.inner_text("#board-state"), before
    page.uncheck("#watch-box")


def test_narrow_window_has_no_horizontal_scroll(app):
    page, _, _ = app
    step(page, "Review")
    group(page, "Current")
    page.set_viewport_size({"width": 800, "height": 900})
    wide = "() => [document.documentElement, document.querySelector('.body')].map(e => e.scrollWidth - e.clientWidth)"
    assert max(page.evaluate(wide)) <= 0
    page.screenshot(path=str(SHOTS / "review_narrow.png"), full_page=True)
    page.click("#checks-btn")
    assert max(page.evaluate(wide)) <= 0
    box = page.locator("#check-picker").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 800
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 1600, "height": 950})


def test_no_console_errors(app):
    assert not app[0].errors, app[0].errors
