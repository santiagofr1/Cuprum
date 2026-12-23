"""Headless browser check of the power tree editor of the new interface (#75)."""
import threading
import tomllib

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from boards_common import copy_board  # noqa: E402
from phase5_common import SHOTS  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = copy_board(home, "tree")
    toml = folder / "cuprum.toml"
    toml.write_text("schema = 1\n", encoding="utf-8")
    srv = make_server(Session.open(find_project(folder)), 9040)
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
        page.on("console", lambda m: page.errors.append(m.text) if m.type in ("error", "warning")
                and not ("Failed to load resource" in m.text and "400" in m.text) else None)
        page.goto(base + "/new")
        page.wait_for_selector("#add-source")
        SHOTS.mkdir(parents=True, exist_ok=True)
        yield page, toml
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def saved(toml):
    return tomllib.loads(toml.read_text(encoding="utf-8"))


def node(page, ident):
    return page.locator(f'[data-node="{ident}"]').first


def inspector(page):
    return page.locator("aside .tree-inspector")


def add(page, kind, name):
    page.click(f"#add-{kind}")
    page.fill("#tree-name", name)
    page.click("#tree-create")


def pick(page, key, *pads, end=True):
    box = inspector(page).locator(f'.tree-field[data-key="{key}"]')
    box.locator("button.pick").click()
    for pad in pads:
        p = page.evaluate("(id) => window.cuprum.viewer.board.pads.find(p => p.id === id)", pad)
        page.evaluate("([x, y]) => window.cuprum.viewer.zoomTo(x, y, 14)", [p["x"], p["y"]])
        at = page.locator(f'#viewer .pads path[data-id="{pad}"]').bounding_box()
        page.mouse.click(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
    if end:
        page.keyboard.press("Escape")


def chips(page, key):
    return inspector(page).locator(f'.tree-field[data-key="{key}"] [data-pad]').evaluate_all("e => e.map(x => x.dataset.pad)")


def value(page, key, name):
    return inspector(page).get_by_label(f"{key} {name}", exact=True)


def save(page):
    page.click("#save")
    page.wait_for_selector("#form-status.ok")


def test_empty_state_and_the_inferred_regulators(app):
    page, _ = app
    assert page.get_by_role("tab", name="Power tree").get_attribute("aria-selected") == "true"
    assert "Add a source" in page.inner_text("#tree-empty")
    node(page, "regulator:U1").wait_for()
    assert "inferred, not in the tree" in node(page, "regulator:U1").inner_text()


def test_build_a_tree_by_picking_pads(app):
    page, toml = app
    add(page, "source", "input")
    assert "volts: needed to compute the tree" in inspector(page).inner_text()
    assert page.locator("#missing-count").is_visible()
    pick(page, "supply", "J1.1")
    pick(page, "ground", "J1.2")
    assert chips(page, "supply") == ["J1.1"] and chips(page, "ground") == ["J1.2"]
    value(page, "volts", "input").fill("12")
    assert page.locator("#viewer [data-mark^='tree-']").count() == 2

    add(page, "load", "logic")
    box = inspector(page).locator('.tree-field[data-key="supply"]')
    box.locator("input[type=search]").fill("J2.1 · +5V")
    box.locator('[data-add="J2.1"]').click()
    pick(page, "supply", "J3.1", end=False)  # another net: refused
    assert chips(page, "supply") == ["J2.1"] and 'is on net "+3V3", not "+5V"' in box.inner_text()
    page.keyboard.press("Escape")
    pick(page, "ground", "J2.2")
    inspector(page).get_by_label("amps", exact=True).fill("0.5")

    add(page, "regulator", "U1")
    value(page, "efficiency", "U1").fill("0.9")
    # computed before saving
    page.wait_for_function("""() => /in 0\\.232 A · out 0\\.5 A/.test(
        document.querySelector('[data-node="regulator:U1"]').textContent)""")
    assert "0.232 A" in node(page, "source:input").inner_text()
    assert toml.read_text(encoding="utf-8") == "schema = 1\n"
    # the keyboard selects a block
    node(page, "load:logic").focus()
    page.keyboard.press("Enter")
    assert inspector(page).get_attribute("data-node") == "load:logic"
    page.screenshot(path=str(SHOTS / "tree_built.png"))
    save(page)
    data = saved(toml)
    assert data["sources"] == {"input": {"supply": ["J1.1"], "ground": ["J1.2"], "volts": 12}}
    assert data["loads"] == {"logic": {"supply": ["J2.1"], "ground": ["J2.2"], "amps": 0.5}}
    assert data["regulators"] == {"U1": {"type": "switching", "efficiency": 0.9}}


def test_remove_the_last_load(app):
    page, toml = app
    node(page, "load:logic").click()
    page.click("#tree-remove")
    assert page.locator('[data-node="load:logic"]').count() == 0 and page.locator("aside .tree-inspector").count() == 0
    save(page)
    assert "loads" not in saved(toml) and "sources" in saved(toml)


def test_confirm_a_proposed_value_and_see_errors(app):
    page, toml = app
    toml.write_text('schema = 1\n\n[sources.input]\nsupply = ["J1.1"]\nground = ["J1.2"]\nvolts = 12\nproposed = ["volts"]\n\n'
                    '[loads.logic.amps]\nidle = 0.1\nfull = 1.0\n\n[loads.logic]\nsupply = ["J2.1"]\nground = ["J2.2"]\n',
                    encoding="utf-8")
    page.click("#reload")
    page.wait_for_function("() => document.querySelector('[data-node=\"load:logic\"]')?.textContent.includes('full:')")
    assert node(page, "source:input").locator("[data-source]").get_attribute("data-source") == "proposed"
    node(page, "source:input").click()
    inspector(page).get_by_role("button", name="Confirm volts input").click()
    save(page)
    assert "proposed" not in saved(toml)["sources"]["input"]
    node(page, "load:logic").click()
    inspector(page).get_by_label("amps full").fill("-1")
    page.wait_for_selector("#tree-errors")
    assert "loads.logic.amps" in page.inner_text("#tree-errors")
    assert inspector(page).locator('[data-path="loads.logic.amps"] .field-err').count() == 1
    inspector(page).get_by_label("amps full").fill("1")
    page.wait_for_selector("#tree-errors", state="detached")
    page.screenshot(path=str(SHOTS / "tree_scenarios.png"))
    page.set_viewport_size({"width": 800, "height": 900})
    assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0
    page.screenshot(path=str(SHOTS / "tree_narrow.png"))
    page.set_viewport_size({"width": 1600, "height": 950})


def test_no_console_errors(app):
    assert not app[0].errors, app[0].errors
