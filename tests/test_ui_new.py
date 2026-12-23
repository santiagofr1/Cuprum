"""Headless browser check of the new interface at /new (frontend/, built into cuprum/web/dist); needs
`pip install -r requirements-dev.txt` and Chrome or Playwright's Chromium."""
import json
import threading
import urllib.request
import zipfile

import pytest

sync_api = pytest.importorskip("playwright.sync_api")


from phase5_common import copy_into  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    """A server with no project loaded; HOME is a tmp folder holding copies of kelvin and Load."""
    home = tmp_path_factory.mktemp("home")
    for name in ("kelvin", "Load"):
        copy_into(home, name)
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    store = Session()
    srv = make_server(store, 8990)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    for name in ("kelvin", "Load"):  # seed the recent list, then forget the loaded project
        req = urllib.request.Request(base + "/api/open", json.dumps({"path": str(home / name)}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req).read()
    store.state = None
    yield base, home
    srv.shutdown()
    srv.server_close()
    mp.undo()


@pytest.fixture(scope="module")
def page(app):
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1500, "height": 900}, accept_downloads=True)
        context.request.get(login(app[0]))  # leaves the cookie
        pg = context.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.errors = errors
        pg.goto(app[0] + "/new")
        yield pg
        browser.close()


def view(page):
    return page.evaluate("({...window.cuprum.viewer.view, flipped: window.cuprum.viewer.flipped})")


def centre(page, selector):
    box = page.locator(selector).bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def open_layers(page):
    button = page.get_by_role("button", name="Layers")
    if button.get_attribute("aria-expanded") == "false":
        button.click()


def test_picker_opens_load(page, app):
    page.wait_for_selector("#picker:not([hidden])")
    assert page.title() == "Cuprum"
    page.wait_for_selector("#pk-recent .row")
    page.wait_for_selector("#pk-browse .tag")
    assert page.locator("#pk-recent .row").count() == 2
    assert page.locator("#pk-browse .tag").count() == 2
    page.fill("#pk-search", "a")  # Load and nothing else needs the keyboard
    page.fill("#pk-search", "load")
    page.wait_for_selector("#pk-results .row")
    page.press("#pk-search", "ArrowDown")
    page.press("#pk-search", "Enter")
    page.wait_for_selector("#picker", state="hidden", timeout=60000)
    page.wait_for_function("window.cuprum && window.cuprum.viewer.board")
    assert page.title() == "Cuprum · Load"
    assert str(app[1] / "Load" / "Load.kicad_pro") == page.get_attribute("#project-name", "title")
    assert "pads" in page.inner_text("#status")


def test_board_is_drawn(page):
    assert page.locator("#viewer .pads path[data-id]").count() == page.evaluate(
        "window.cuprum.viewer.board.pads.filter(p => p.d).length")
    assert page.locator("#viewer .footprints path").count() > 0
    assert page.locator("#viewer g.cu path").count() > 0
    assert page.locator("#version").inner_text().startswith("v")


def test_layer_toggle_hides_copper(page):
    open_layers(page)
    layer = page.locator('#viewer g.cu[data-layer="F.Cu"]')
    box = page.locator(".layer-panel label", has_text="F.Cu").locator("input")
    box.uncheck()
    assert layer.evaluate("g => g.style.display") == "none"
    box.check()
    assert layer.evaluate("g => g.style.display") == ""


def test_clicking_a_pad_selects_its_net_and_escape_clears(page):
    pad = page.evaluate("window.cuprum.viewer.board.pads.find(p => p.id === 'J1.2')")
    page.evaluate("([x, y]) => window.cuprum.viewer.zoomTo(x, y, 14)", [pad["x"], pad["y"]])
    page.mouse.click(*centre(page, '#viewer .pads path[data-id="J1.2"]'))
    assert page.evaluate("window.cuprum.viewer.netName.get(window.cuprum.viewer.selectedNet)") == "/V_Load"
    assert page.locator("#viewer .hl path").count() > 0
    assert page.locator('[data-field="pad"]').inner_text() == "J1.2"
    assert page.locator('[data-field="net"]').inner_text() == "/V_Load"
    assert page.locator('[data-field="layers"]').inner_text() == ", ".join(pad["layers"])
    on_net = page.evaluate("(n) => window.cuprum.viewer.board.pads.filter(p => p.net === n).length", pad["net"])
    assert page.locator('[data-field="count"]').inner_text() == str(on_net)
    page.keyboard.press("Escape")
    assert page.evaluate("window.cuprum.viewer.selectedNet") is None
    assert page.locator("#viewer .hl path").count() == 0
    assert page.locator('[data-field="net"]').count() == 0
    assert "Nothing selected" in page.locator("aside").inner_text()


def test_wheel_zooms_drag_pans_and_flip(page):
    page.get_by_role("button", name="Fit").click()
    v0 = view(page)
    cx, cy = centre(page, "#viewer svg")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 80, cy + 40, steps=5)
    page.mouse.up()
    v1 = view(page)
    assert v1["cx"] < v0["cx"] and v1["cy"] < v0["cy"] and v1["s"] == v0["s"]
    page.mouse.wheel(0, -300)
    page.wait_for_function("(s) => window.cuprum.viewer.view.s > s", arg=v1["s"])
    open_layers(page)
    flip = page.locator(".layer-panel label", has_text="View from below").locator("input")
    flip.check()
    assert view(page)["flipped"] is True
    flip.uncheck()
    assert view(page)["flipped"] is False


def test_reload_keeps_the_view(page):
    before = view(page)
    page.click("#reload")
    page.wait_for_function("!document.querySelector('#reload').disabled")
    assert view(page) == before


def test_steps_say_where_they_are(page):
    page.locator("nav button", has_text="Compare").click()
    text = page.locator("section.step").inner_text()
    assert "Compare" in text and "classic interface" in text
    assert page.locator("section.step a").get_attribute("href") == "/"


def test_bug_report_downloads_a_zip(page, tmp_path):
    page.click("#bug-report")
    assert page.locator("#bug-board").is_enabled() and not page.locator("#bug-board").is_checked()
    with page.expect_download() as got:
        page.click("#bug-download")
    path = tmp_path / got.value.suggested_filename
    got.value.save_as(path)
    assert path.suffix == ".zip" and zipfile.is_zipfile(path)
    page.wait_for_selector("#bug-dialog", state="hidden")


def test_narrow_window_has_no_horizontal_scroll(page):
    page.set_viewport_size({"width": 390, "height": 800})
    for picker in (False, True):
        if picker:
            page.click("#open-project")
            page.wait_for_selector("#pk-browse .row")
        wide = page.evaluate("""() => [document.documentElement, document.querySelector('.body'), document.querySelector('#picker')]
            .map(e => e.scrollWidth - e.clientWidth)""")
        assert max(wide) <= 0, (picker, wide)
        assert page.locator("#viewer").bounding_box()["height"] >= 320
    page.keyboard.press("Escape")
    page.wait_for_selector("#picker", state="hidden")
    page.set_viewport_size({"width": 1500, "height": 900})


def test_no_console_errors(page):
    assert not page.errors, page.errors
