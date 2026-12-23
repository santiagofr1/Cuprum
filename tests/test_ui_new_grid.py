"""Headless browser check of the spreadsheet tables of Setup (#91): keyboard, ranges, copy and paste as tab-separated
text, per cell errors, sort, filter, and the Loads and Heatsinks tables, on Load."""
import threading
import tomllib

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import SHOTS, copy_into  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402

SEED = """\
[nets."+12V"]
v_max = 12
proposed = ["v_max"]

[loads.fan]
supply = ["J1.2"]
ground = ["J1.3"]
amps = 1
"""


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = copy_into(home, "Load")
    (folder / "cuprum.toml").write_text(SEED, encoding="utf-8")
    srv = make_server(Session.open(find_project(folder)), 9040)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1500, "height": 900})
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        context.request.get(login(base))
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" else None)
        page.goto(base + "/new")
        page.wait_for_selector("#add-source")
        yield page, folder / "cuprum.toml"
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def tab(page, name):
    page.get_by_role("tab", name=name, exact=True).click()


def cell(page, row, column):
    return page.locator(f'td[data-ref="{row}"][data-col="{column}"]')


def control(page, row, column):
    return cell(page, row, column).locator(".field input, .field select")


def source(page, row, column):
    return cell(page, row, column).locator("[data-source]").get_attribute("data-source")


def focused(page):
    """(row, column) of the cell that has the focus, and whether its control does."""
    return page.evaluate("""() => { const a = document.activeElement, td = a.closest('[data-cell]');
        return td ? [td.dataset.ref, td.dataset.col, a !== td] : null; }""")


def rows(page):
    return page.locator("table.grid tbody tr.pick td.name button.rowname").all_inner_texts()


def pick_cell(page, row, column):
    """Make a cell active without its control."""
    cell(page, row, column).evaluate("e => e.focus()")


def copy(page):
    page.evaluate("navigator.clipboard.writeText('')")
    page.keyboard.press("Control+c")
    return page.evaluate("navigator.clipboard.readText()")


def paste(page, text):
    page.evaluate("t => navigator.clipboard.writeText(t)", text)
    page.keyboard.press("Control+v")


def test_roles_and_one_tab_stop(app):
    page = app[0]
    tab(page, "Nets")
    grid = page.get_by_role("grid", name="Nets")
    assert grid.get_by_role("gridcell").count() == 3 * len(rows(page))
    assert grid.locator("tbody [tabindex='0']").count() == 1
    assert grid.locator("tbody td input:not([tabindex='-1']), tbody td button:not([tabindex='-1'])").count() == 0


def test_filter_and_sort(app):
    page = app[0]
    tab(page, "Nets")
    before = rows(page)
    page.get_by_label("Filter column Net").fill("+")
    assert rows(page) == ["+12V", "+3.3V", "+5V", "+5VA"]
    head = page.get_by_role("columnheader", name="V max")
    head.get_by_role("button").click()
    assert rows(page) == ["+3.3V", "+5V", "+5VA", "+12V"] and head.first.get_attribute("aria-sort") == "ascending"
    head.get_by_role("button").click()
    descending = rows(page)
    assert descending[0] == "+12V"
    # editing a sorted value does not move its row
    control(page, "+5V", "v_max").fill("100")
    assert rows(page) == descending
    control(page, "+5V", "v_max").press("Escape")
    assert source(page, "+5V", "v_max") == "inferred"
    head.get_by_role("button").click()
    assert head.get_attribute("aria-sort") == "none"
    page.get_by_label("Filter column Net").fill("")
    assert rows(page) == before


def test_keyboard_editing(app):
    page = app[0]
    tab(page, "Nets")
    page.get_by_label("Filter column Net").fill("+")
    pick_cell(page, "+12V", "name")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    assert focused(page) == ["+12V", "v_max", False]
    page.keyboard.press("ArrowDown")
    page.keyboard.type("4.5")  # typing replaces
    assert focused(page) == ["+3.3V", "v_max", True]
    page.keyboard.press("Enter")
    assert focused(page) == ["+5V", "v_max", False] and control(page, "+3.3V", "v_max").input_value() == "4.5"
    assert source(page, "+3.3V", "v_max") == "declared"
    page.keyboard.press("F2")
    page.keyboard.type("5")  # F2 keeps the text, the caret at its end
    assert control(page, "+5V", "v_max").input_value() == "55"
    page.keyboard.press("Escape")  # and Escape undoes, back to what was inferred
    assert focused(page) == ["+5V", "v_max", False]
    assert control(page, "+5V", "v_max").input_value() == "5" and source(page, "+5V", "v_max") == "inferred"
    page.keyboard.press("Tab")
    assert focused(page) == ["+5VA", "name", False]
    page.keyboard.press("Shift+Tab")
    assert focused(page) == ["+5V", "v_max", False]
    page.keyboard.press("Home")
    assert focused(page) == ["+5V", "name", False]
    page.keyboard.press("Enter")  # the name selects the net on the board
    assert page.evaluate("window.cuprum.viewer.netName.get(window.cuprum.viewer.selectedNet)") == "+5V"
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Enter")  # into the choice
    assert focused(page) == ["+5V", "kind", True]
    page.keyboard.press("Escape")
    page.keyboard.press(" ")  # Space reaches the chip, Escape comes back
    assert page.evaluate("document.activeElement.dataset.source") == "inferred"
    page.keyboard.press("Escape")
    assert focused(page) == ["+5V", "kind", False]
    # Ctrl+Enter confirms the selection, Delete empties it
    assert source(page, "+12V", "v_max") == "proposed"
    pick_cell(page, "+12V", "v_max")
    page.keyboard.press("Control+Enter")
    assert source(page, "+12V", "v_max") == "declared"
    pick_cell(page, "+3.3V", "v_max")
    page.keyboard.press("Delete")
    assert source(page, "+3.3V", "v_max") == "inferred"


def test_ranges_and_copy(app):
    page = app[0]
    tab(page, "Nets")
    page.get_by_label("Filter column Net").fill("+")
    pick_cell(page, "+12V", "name")
    for key in ("Shift+ArrowDown", "Shift+ArrowRight", "Shift+ArrowRight"):
        page.keyboard.press(key)
    assert page.locator("td[aria-selected='true']").count() == 6
    assert copy(page) == "+12V\tpower\t12\n+3.3V\tpower\t3.3"
    page.keyboard.press("Escape")
    assert page.locator("td[aria-selected='true']").count() == 1
    # dragging the mouse
    start, end = cell(page, "+12V", "kind").bounding_box(), cell(page, "+5V", "v_max").bounding_box()
    page.mouse.move(start["x"] + 2, start["y"] + 2)
    page.mouse.down()
    page.mouse.move(end["x"] + 2, end["y"] + 2, steps=8)
    page.mouse.up()
    assert page.locator("td[aria-selected='true']").count() == 6
    assert copy(page) == "power\t12\npower\t3.3\npower\t5"


def test_paste_keeps_the_good_cells_and_the_errors(app):
    page, toml = app
    tab(page, "Nets")
    page.get_by_label("Filter column Net").fill("+")
    pick_cell(page, "+12V", "kind")
    paste(page, "analog\t13\r\nPower\t3,6\r\nmains\t6\r\n")  # as a spreadsheet writes it
    status = page.locator(".grid-status").inner_text()
    assert "Pasted 4 cells" in status and "2 not applied" in status
    assert "'3,6': use '.' as the decimal separator (not applied)" in cell(page, "+3.3V", "v_max").inner_text()
    assert control(page, "+3.3V", "v_max").input_value() == "3,6"  # the cell keeps what was refused
    assert "is not one of" in cell(page, "+5V", "kind").inner_text()
    assert control(page, "+12V", "kind").input_value() == "analog"
    assert control(page, "+5V", "v_max").input_value() == "6"
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / "grid_paste_errors.png"))
    # the error is still there after going to another tab
    tab(page, "Parts")
    tab(page, "Nets")
    page.get_by_label("Filter column Net").fill("+")
    assert control(page, "+3.3V", "v_max").input_value() == "3,6"
    # a value below the limit of the schema is refused while typed, without leaving a part of it behind
    control(page, "+5VA", "v_max").fill("7")
    control(page, "+5VA", "v_max").fill("-1")
    assert "below the minimum, 0" in cell(page, "+5VA", "v_max").inner_text()
    control(page, "+3.3V", "v_max").fill("3.6")
    assert not cell(page, "+3.3V", "v_max").locator(".cell-err").count()
    # one value fills the selection
    control(page, "+5VA", "v_max").fill("9")
    pick_cell(page, "+5V", "v_max")
    page.keyboard.press("Shift+ArrowDown")
    paste(page, "8")
    assert [control(page, n, "v_max").input_value() for n in ("+5V", "+5VA")] == ["8", "8"]
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    nets = tomllib.loads(toml.read_text(encoding="utf-8"))["nets"]
    assert nets["+12V"] == {"kind": "analog", "v_max": 13}
    assert nets["+3.3V"] == {"kind": "power", "v_max": 3.6}
    assert nets["+5V"] == {"v_max": 8}


def test_parts_loads_and_heatsinks(app):
    page, toml = app
    tab(page, "Parts")
    pick_cell(page, "D1", "power_w")
    paste(page, "0.5\tTRUE\n1.5\tno")
    assert control(page, "D1", "power_w").input_value() == "0.5" and control(page, "D1", "heatsink").is_checked()
    assert page.locator("tr.hs-detail[data-hs=D1]").is_visible()
    assert not control(page, "D10", "heatsink").is_checked()
    pick_cell(page, "D1", "heatsink")
    page.keyboard.press(" ")
    assert not control(page, "D1", "heatsink").is_checked()
    page.keyboard.press("Enter")
    assert control(page, "D1", "heatsink").is_checked()
    pick_cell(page, "Q1", "name")  # the buttons of the name cell, by keyboard
    page.keyboard.press(" ")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Enter")
    assert page.locator("tr.soa-detail:visible").count() == 1

    tab(page, "Loads")
    assert rows_of(page, "loads") == ["fan"]
    pick_cell(page, "fan", "supply")
    paste(page, "J9.9")
    assert "there is no pad J9.9" in cell(page, "fan", "supply").inner_text()
    pick_cell(page, "fan", "amps")
    paste(page, "idle=0,5")
    assert "decimal separator" in cell(page, "fan", "amps").inner_text()
    paste(page, "main=0.5\t10\t5")
    control(page, "fan", "supply").fill("J1.2 Q1.2")

    tab(page, "Heatsinks")
    pick_cell(page, "D1", "theta_sa")
    paste(page, "2.5")
    assert cell(page, "D1", "parts").inner_text() == "D1"
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    data = tomllib.loads(toml.read_text(encoding="utf-8"))
    assert data["parts"]["D1"] == {"power_w": 0.5, "heatsink": True}
    assert data["parts"]["D10"] == {"power_w": 1.5, "heatsink": False}
    assert data["loads"]["fan"] == {"supply": ["J1.2", "Q1.2"], "ground": ["J1.3"], "amps": {"main": 0.5},
                                    "v_min": 10, "tolerance_pct": 5}
    assert data["heatsinks"] == {"D1": {"theta_sa": 2.5}}


def rows_of(page, name):
    return [t.strip() for t in page.locator(f"table.{name} tbody tr.pick td.name").all_inner_texts()]


def test_screens(app):
    page = app[0]
    SHOTS.mkdir(parents=True, exist_ok=True)
    for width in (1500, 800):
        page.set_viewport_size({"width": width, "height": 900})
        for name in ("Nets", "Parts", "Loads", "Heatsinks"):
            tab(page, name)
            wide = page.evaluate("""() => [document.documentElement, document.querySelector('.body'),
                document.querySelector('#tab-body')].map(e => e.scrollWidth - e.clientWidth)""")
            assert max(wide) <= 0, (width, name, wide)
            page.screenshot(path=str(SHOTS / f"grid_{name.lower()}_{width}.png"))
    assert not page.errors, page.errors
