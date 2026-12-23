"""The resistance tool in a headless browser (#42)."""
import threading

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import SHOTS, copy_into  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    folder = copy_into(home, "strip")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    store = Session.open(find_project(folder))
    srv = make_server(store, 8940)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        pg = browser.new_page(viewport={"width": 1500, "height": 900})
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.goto(login(f"http://127.0.0.1:{srv.server_address[1]}"))
        pg.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config")
        yield pg
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def click_pad(page, pad_id):
    box = page.locator(f'#viewer .pads path[data-id="{pad_id}"]').bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def drawn(page):
    return page.locator('#viewer [data-overlay^="resistance"] image').count(), page.locator('#viewer [data-mark^="res-"]').count()


def test_two_clicks_measure_and_clear(page):
    page.click("#res-open")
    click_pad(page, "J1.1")
    assert page.input_value("#res-a") == "J1.1"
    click_pad(page, "J2.1")
    page.wait_for_selector("#res-value")
    value, unit = page.inner_text("#res-value").split()
    assert float(value) == pytest.approx(2.457, rel=0.01) and unit == "mΩ"       # rho L / (w t)
    assert "mV of drop at 1 A on /STRIP" in page.inner_text("#res-drop")
    assert drawn(page) == (1, 2)
    page.screenshot(path=str(SHOTS / "cuprum_resistance.png"))
    page.select_option("#res-map", "potential")
    assert drawn(page) == (1, 2)
    assert "mV" in page.inner_text(".res-panel .cb-ends")
    page.click("#res-clear")
    assert drawn(page) == (0, 0)
    assert page.input_value("#res-a") == page.input_value("#res-b") == ""


def test_clicks_on_copper_are_points(page):
    board = page.locator("#viewer .outline").bounding_box()
    for share in (0.3, 0.7):
        page.mouse.click(board["x"] + board["width"] * share, board["y"] + board["height"] / 2)
    page.wait_for_selector("#res-value")
    assert page.input_value("#res-a").endswith(",F.Cu") and page.input_value("#res-b").endswith(",F.Cu")
    page.click("#res-clear")


def test_typed_ends_errors_and_close(page):
    page.fill("#res-a", "J1.1")
    page.fill("#res-b", "J9.1")
    page.press("#res-b", "Enter")
    page.wait_for_selector("#res-error")
    assert "Unknown pad 'J9.1'" in page.inner_text("#res-error")
    page.fill("#res-b", "J2.1")
    page.click("#res-measure")
    page.wait_for_selector("#res-value")
    page.click("#reload")                               # the board is read again: the old result goes
    page.wait_for_selector(".res-panel", state="detached")
    assert drawn(page) == (0, 0)
    page.click("#res-open")
    page.click("#res-close")
    click_pad(page, "J1.1")                             # the tool is gone: a click selects the net again
    assert page.evaluate("window.cuprum.viewer.selectedNet") is not None
    assert not page.errors, page.errors
