"""Interface behaviour in the browser, driven with real mouse and keyboard input: layer panel, selection, currents form."""
import json
import shutil
import threading
import tomllib

import pytest

from phase5_common import BOARDS, SHOTS, TOML5, need_boards

sync_api = pytest.importorskip("playwright.sync_api")

PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="


def stored_results():
    """A stored run with one map of a single layer, so the Run tab and the report have something to draw."""
    maps = [{"id": "density:0:B.Cu", "title": "Current density", "kind": "image", "layer": "B.Cu", "case": "V_Load", "png_base64": PIXEL,
             "bbox": [100, 100, 120, 120], "colorbar": {"min": 0, "max": 1, "unit": "A", "label": "x", "stops": [[0, "#000"], [1, "#fff"]]}}]
    check = {"id": "current.density", "group": "Current", "title": "Current density", "needs": [], "status": "pass", "summary": "stored",
             "elapsed_s": 0, "findings": [], "overlays": maps, "data": {}}
    return {"id": "stored", "project": "Potencia", "started": "2026-01-01T00:00:00", "elapsed_s": 0, "counts": {"pass": 1}, "checks": [check]}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum.project import find_project
    from cuprum.server import BoardStore, make_server
    folder = tmp_path_factory.mktemp("interface") / "Potencia"
    shutil.copytree(BOARDS / "Potencia", folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    (folder / "cuprum-results").mkdir()
    (folder / "cuprum-results" / "latest.json").write_text(json.dumps(stored_results()))
    store = BoardStore(find_project(folder))
    store.load()
    srv = make_server(store, 8890)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", folder
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def browser(app):
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = pw.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture
def page(app, browser):
    """A fresh page on a freshly written cuprum.toml for every test."""
    (app[1] / "cuprum.toml").write_text(TOML5)
    ctx = browser.new_context(viewport={"width": 1500, "height": 900})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    pg.goto(app[0])
    ready(pg)
    yield pg
    ctx.close()
    assert not errors, errors


def ready(page):
    page.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=90000)


def tab(page, name):
    page.locator("#tabs button", has_text=name).click()


def js(page, expr, arg=None):
    return page.evaluate(expr, arg)


def mouse_click(page, locator, dx=None):
    box = locator.bounding_box()
    page.mouse.click(box["x"] + (box["width"] / 2 if dx is None else dx), box["y"] + box["height"] / 2)


def click_pad(page, pad_id, mm=14):
    p = js(page, "(id) => window.cuprum.viewer.board.pads.find(p => p.id === id)", pad_id)
    js(page, "([x, y, mm]) => window.cuprum.viewer.zoomTo(x, y, mm)", [p["x"], p["y"], mm])
    mouse_click(page, page.locator(f'#viewer .pads path[data-id="{pad_id}"]'))


def layer_box(page, label, root=""):
    return page.locator(f"{root} .layer-panel label", has_text=label).locator("input")


def shown(page, expr):
    return js(page, f"getComputedStyle({expr}).display !== 'none'")


# ---------------------------------------------------------------- layer panel (#9)
@need_boards
def test_layer_panel(page, app):
    v = "window.cuprum.viewer"
    for label, node in (("F.Cu", "gCopper['F.Cu']"), ("B.Cu", "gCopper['B.Cu']"), ("Pads", "gPads"), ("Vias", "gVias"), ("Parts", "gFoot"),
                        ("References", "refEls[0]"), ("Maps", "gOverlay")):
        mouse_click(page, layer_box(page, label))
        assert not layer_box(page, label).is_checked() and not shown(page, f"{v}.{node}"), label
        mouse_click(page, layer_box(page, label))
        assert shown(page, f"{v}.{node}"), label
    # references stay when the parts are hidden
    js(page, f"{v}.zoomTo(120, 100, 20)")
    mouse_click(page, layer_box(page, "Parts"))
    assert page.locator("#viewer .ref-text").first.evaluate("n => n.style.display !== 'none'") and shown(page, f"{v}.gRefs")
    mouse_click(page, layer_box(page, "Parts"))
    # the map of one layer hides with the layer, also when it is mounted while the layer is off
    mouse_click(page, layer_box(page, "B.Cu"))
    tab(page, "Run")
    page.click("#view-nav button[data-view='Current']")
    page.select_option("#map-select", index=1)
    stored = page.locator("#viewer [data-overlay='results']")
    assert stored.count() == 1 and stored.evaluate("n => n.style.display") == "none"
    js(page, f"{v}.setOverlay('free', '<circle cx=\"1\" cy=\"1\" r=\"1\"/>')")
    assert page.locator("#viewer [data-overlay='free']").evaluate("n => n.style.display") == ""
    mouse_click(page, layer_box(page, "B.Cu"))
    assert stored.evaluate("n => n.style.display") == ""
    # the report draws with the same viewer
    rep = page.context.new_page()
    errors = []
    rep.on("pageerror", lambda e: errors.append(str(e)))
    from cuprum import report
    from cuprum.board_json import board_to_json
    from cuprum.config import merged
    from cuprum.server import BoardStore
    from cuprum.project import find_project
    store = BoardStore(find_project(app[1]))
    store.load()
    st = store.state
    (app[1] / "cuprum-results" / "report.html").write_text(report.build("Potencia", stored_results(), board_to_json(st.project, st.board),
                                                                      merged(st.project, st.facts, st.netlist, st.inferred), commit="test"))
    rep.goto((app[1] / "cuprum-results" / "report.html").as_uri())
    rep.locator(".check-block > summary").click()
    rep.select_option(".map-select", index=1)
    mouse_click(rep, layer_box(rep, "B.Cu"))
    assert rep.locator("[data-overlay='results']").evaluate("n => n.style.display") == "none"
    assert not errors, errors
    rep.close()


@need_boards
def test_view_from_below(page):
    v = "window.cuprum.viewer"
    top = f"[...{v}.root.children].filter(n => n.dataset.layer).map(n => n.dataset.layer)"
    far = f"""(side) => {{ const pads = [...{v}.gPads.querySelectorAll('path')];
        const only = pads.filter(n => n.dataset.layers === side);
        const last = Math.max(...only.map(n => pads.indexOf(n))), near = pads.filter(n => !n.classList.contains('far'));
        return {{ only: only.length, far: pads.filter(n => n.classList.contains('far')).length,
                 marked: only.filter(n => n.classList.contains('far')).length,
                 below: !near.length || last < pads.indexOf(near[0]) }}; }}"""
    assert js(page, top)[-1] == "F.Cu"
    seen = js(page, far, "B.Cu")
    assert seen["far"] == seen["marked"] <= seen["only"]
    mouse_click(page, layer_box(page, "View from below"))
    assert js(page, top)[-1] == "B.Cu" and "scale(-1 1)" in js(page, f"{v}.root.getAttribute('transform')")
    seen = js(page, far, "F.Cu")
    assert 0 < seen["far"] == seen["marked"] and seen["below"]
    assert page.locator('#viewer .pads path[data-id="J1.2"]').evaluate("n => !n.classList.contains('far')")      # through hole
    holes = f"[...{v}.gPads.querySelectorAll('circle')].every(h => h.previousElementSibling.dataset.layers === h.dataset.layers)"
    assert js(page, holes)
    # pads still answer to the pointer, near or far
    click_pad(page, "J1.2")
    assert js(page, f"{v}.netName.get({v}.selectedNet)") == "/V_Load"
    pad = js(page, f"{v}.gPads.querySelector('path.far').dataset.id")
    js(page, f"{v}.setPicker((i) => {{ window.picked = i }})")
    js(page, f"{v}.visible.vias = false, {v}._applyVisibility()")
    click_pad(page, pad, 3)
    assert js(page, "window.picked.pad") == pad
    # a reload that resets the view also resets the order and the checkbox
    js(page, f"{v}.setBoard({v}.board)")
    assert js(page, top)[-1] == "F.Cu" and not layer_box(page, "View from below").is_checked()


# ---------------------------------------------------------------- selected net (#5)
@need_boards
def test_highlight_stays_under_parts(page):
    v = "window.cuprum.viewer"
    click_pad(page, "J1.3")
    assert js(page, f"{v}.netName.get({v}.selectedNet)") == "GND"
    order = js(page, f"[...{v}.root.children].map(n => n.dataset.layer ? 'cu' : n.getAttribute('class'))")
    assert order == ["outline-g", "cu", "cu", "hl", "vias", "pads", "footprints", "overlays", "refs", "marks"]
    mouse_click(page, layer_box(page, "View from below"))
    assert js(page, f"[...{v}.root.children].map(n => n.dataset.layer ? 'cu' : n.getAttribute('class'))") == order
    path = page.locator("#viewer .hl path").last
    style = path.evaluate("n => { const s = getComputedStyle(n); return [n.getAttribute('fill'), s.fillOpacity, s.strokeWidth, s.vectorEffect, s.stroke] }")
    assert style[0] in ("#c83434", "#4d7fc4") and style[1:4] == ["0.6", "1.5px", "non-scaling-stroke"]      # the layer's own colour
    assert style[4].startswith("rgb(")
    ringed = page.locator("#viewer .pads path.pad-hi").first.evaluate("n => { const s = getComputedStyle(n); return [s.stroke, s.strokeWidth] }")
    assert ringed == ["rgb(255, 255, 255)", "2px"]
    assert page.locator("#viewer .vias circle.via-hi").first.evaluate("n => getComputedStyle(n).stroke") == "rgb(255, 255, 255)"
    ref = page.locator("#viewer .refs .ref-text").first
    assert ref.evaluate("n => { const s = getComputedStyle(n); return [s.paintOrder, s.stroke, s.pointerEvents] }") == ["stroke", "rgb(17, 17, 17)", "none"]
    assert "scale(-1 1)" in ref.get_attribute("transform")


# ---------------------------------------------------------------- deselecting (#1)
@need_boards
def test_click_away_and_escape_deselect(page):
    v = "window.cuprum.viewer"
    sel = f"{v}.selectedNet"
    svg = page.locator("#viewer svg")

    def at(x, y):
        """Page position of the board point (x, y) mm."""
        box = svg.bounding_box()
        view = js(page, f"{v}.view")
        return box["x"] + box["width"] / 2 + (x - view["cx"]) * view["s"], box["y"] + box["height"] / 2 + (y - view["cy"]) * view["s"]

    click_pad(page, "J1.2")
    assert js(page, sel) is not None
    page.keyboard.press("Escape")                       # right after clicking a pad
    assert js(page, sel) is None and page.locator("#viewer .hl path, #viewer .pad-hi, #viewer .via-hi").count() == 0
    # a drag pans and keeps the selection; so does a right click
    click_pad(page, "J1.2")
    x, y = at(*js(page, f"[{v}.view.cx + 5, {v}.view.cy + 5]"))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 60, y + 30, steps=5)
    page.mouse.up()
    assert js(page, sel) is not None
    page.mouse.click(x, y, button="right")
    assert js(page, sel) is not None
    # outside the board
    js(page, f"{v}.fit()")
    box = svg.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] - 5)
    assert js(page, sel) is None
    # on copper next to the pads
    click_pad(page, "J1.2")
    point = js(page, f"""() => {{ const svg = {v}.svg, r = svg.getBoundingClientRect();
        for (let x = r.left + 200; x < r.right - 80; x += 17) for (let y = r.top + 60; y < r.bottom - 60; y += 17) {{
          const t = document.elementFromPoint(x, y);
          if (t && t.parentNode.dataset && t.parentNode.dataset.layer) return [x, y]; }} }}""")
    page.mouse.click(*point)
    assert js(page, sel) is None
    # Escape with the focus in a field of the side panel
    click_pad(page, "J1.2")
    tab(page, "Nets")
    mouse_click(page, page.locator("#tab-body input.filter"))
    page.keyboard.type("gnd")
    page.keyboard.press("Escape")
    assert js(page, sel) is None
    # while picking, clicks go to the picker and the net of the case stays
    tab(page, "Currents")
    mouse_click(page, page.locator(".case-item", has_text="V_Load").first)
    page.click("#pick-pads")
    js(page, f"{v}.fit()")
    box = svg.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] - 5)
    assert js(page, sel) is not None and "no pad" in page.inner_text("#pick-msg")


# ---------------------------------------------------------------- new case: choosing the net (#2)
@need_boards
def test_new_case_net_chooser(page):
    tab(page, "Currents")
    page.click("#case-new")
    search, options = page.locator("#tab-body input[type=search]"), page.locator("#tab-body select.wide option")
    selected = lambda: page.locator("#tab-body select.wide").evaluate("s => s.selectedIndex")
    chosen = lambda: page.inner_text("#case-net-chosen")
    assert selected() == -1 and chosen() == "No net chosen"
    mouse_click(page, search)
    search.press_sequentially("sp")
    total = options.count()
    assert total >= 2 and selected() == 0 and chosen() == "No net chosen"
    mouse_click(page, page.locator("#case-name"))
    page.keyboard.type("Chosen")
    page.click("#case-create")                                      # several matches and none chosen
    assert "choose a net" in page.inner_text("#tab-body .msg.err")
    second = options.nth(1).inner_text()
    mouse_click(page, options.nth(1))
    assert search.input_value() == second and chosen() == f"Net: {second}" and options.count() == total and selected() == 1
    mouse_click(page, search)
    page.keyboard.press("End")
    page.keyboard.press("Backspace")                                # typing again forgets the choice
    assert chosen() == "No net chosen"
    page.keyboard.press("Control+a")
    page.keyboard.type("sp")
    page.keyboard.press("ArrowDown")
    assert selected() == 1 and chosen() == "No net chosen"
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert search.input_value() == second and chosen() == f"Net: {second}"
    page.screenshot(path=str(SHOTS / "c_new_case_chosen.png"))
    mouse_click(page, page.locator("#case-name"))
    page.keyboard.press("Enter")                                    # Enter in the name creates the case
    assert page.locator(".case-item.sel .name").inner_text() == "Chosen"
    assert page.locator(".case-item.sel .muted").first.inner_text() == second
    # a double click creates the case at once, naming it after the net
    for expected in ("V_Load 2", "V_Load 3"):                       # "V_Load" already exists
        page.click("#case-new")
        mouse_click(page, search)
        search.press_sequentially("v_load")
        box = options.first.bounding_box()
        page.mouse.dblclick(box["x"] + 20, box["y"] + box["height"] / 2)
        assert page.locator(".case-item.sel .name").inner_text() == expected
    # a single match needs no click
    page.click("#case-new")
    mouse_click(page, page.locator("#case-name"))
    page.keyboard.type("Only one")
    mouse_click(page, search)
    search.press_sequentially("v_load")
    page.click("#case-create")
    assert page.locator(".case-item.sel .muted").first.inner_text() == "/V_Load"


# ---------------------------------------------------------------- scenario of a case (#3)
@need_boards
def test_scenario_typed_saved_and_reloaded(page, app):
    (app[1] / "cuprum.toml").write_text(TOML5.replace('scenario = "full load"\n', "", 1))         # V_Load runs in "main"
    page.reload()
    ready(page)
    tab(page, "Currents")
    case = page.locator(".case-item", has_text="V_Load").first
    mouse_click(page, case)
    field, chips = page.locator("#scenario"), page.locator("button.chip[data-scenario]")
    current = lambda: page.locator("button.chip.on").get_attribute("data-scenario")
    assert field.input_value() == "main" and current() == "main"
    assert sorted(chips.evaluate_all("els => els.map(e => e.dataset.scenario)")) == ["full load", "main"]
    mouse_click(page, field)                                        # a plain click replaces "main"
    page.keyboard.type("night run")
    assert field.input_value() == "night run" and page.locator("#dirty.dirty").count() == 1
    page.keyboard.press("Enter")
    assert case.locator(".scen").inner_text() == "night run" and current() == "night run"
    # a chip clicked while the field holds something new
    mouse_click(page, page.locator(".case-head strong"))
    mouse_click(page, field)
    page.keyboard.type("half")
    mouse_click(page, page.locator('button.chip[data-scenario="full load"]'))
    assert field.input_value() == "full load" == case.locator(".scen").inner_text() == current()
    # empty means main
    mouse_click(page, page.locator(".case-head strong"))
    mouse_click(page, field)
    page.keyboard.press("Backspace")
    assert field.input_value() == ""
    mouse_click(page, page.locator(".case-head strong"))
    assert field.input_value() == "main" and case.locator(".scen").count() == 0
    mouse_click(page, field)
    page.keyboard.type("full load")
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    saved = tomllib.loads((app[1] / "cuprum.toml").read_text())["currents"]
    assert saved[0]["scenario"] == "full load"
    mouse_click(page, field)
    page.keyboard.type("night run")
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    assert tomllib.loads((app[1] / "cuprum.toml").read_text())["currents"][0]["scenario"] == "night run"
    page.reload()
    ready(page)
    tab(page, "Currents")
    mouse_click(page, case)
    assert field.input_value() == "night run" and case.locator(".scen").inner_text() == "night run"


# ---------------------------------------------------------------- a case with every current at zero (#4)
@need_boards
def test_zero_sum_and_default_directions(page, app):
    tab(page, "Currents")
    page.click("#case-new")
    mouse_click(page, page.locator("#case-name"))
    page.keyboard.type("Zero")
    mouse_click(page, page.locator("#tab-body input[type=search]"))
    page.keyboard.type("v_load")
    page.keyboard.press("Enter")
    page.click("#case-create")
    total, case = page.locator(".sum"), page.locator(".case-item", has_text="Zero")
    rows = page.locator("table.inj tr")
    assert rows.count() == 3 and total.inner_text() == "Sum: 0 A · enter the amps of each point"     # proposed, no amps
    for _ in range(3):
        rows.first.locator("button.x").click()
    assert page.locator("#propose-pads").count() == 1
    assert total.inner_text() == "Sum: 0 A · add points with Pick pads" and total.get_attribute("class") == "sum warn"
    assert "empty" in case.get_attribute("class")
    page.click("#pick-pads")
    for pad in ("J1.2", "Q1.2", "Q2.2"):
        click_pad(page, pad)
    directions = lambda: rows.locator("button.dir").all_inner_texts()
    assert directions() == ["in", "out", "out"]
    assert total.inner_text() == "Sum: 0 A · enter the amps of each point" and total.get_attribute("class") == "sum warn"
    assert "warn" in case.get_attribute("class")
    assert case.locator(".dot").evaluate("n => getComputedStyle(n).backgroundColor") == "rgb(210, 153, 34)"
    js(page, "window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "d_all_zero.png"))
    page.click("#pick-pads")
    rows.nth(2).locator("button.dir").click()                       # chosen by hand while still at zero
    tab(page, "Nets")
    tab(page, "Currents")
    assert directions() == ["in", "out", "in"]
    mouse_click(page, rows.nth(0).locator("input"))
    page.keyboard.press("Control+a")
    page.keyboard.type("5")
    assert total.get_attribute("class") == "sum bad" and "bad" in case.get_attribute("class")
    mouse_click(page, rows.nth(1).locator("input"))
    page.keyboard.press("Control+a")
    page.keyboard.type("5")
    assert total.inner_text() == "Sum: 0 A" and total.get_attribute("class") == "sum ok"
    # clearing the amps keeps the direction, and it survives a save (a zero has no sign in the file)
    page.keyboard.press("Backspace")
    page.keyboard.type("5")
    assert directions() == ["in", "out", "in"]
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    assert directions() == ["in", "out", "in"]
    page.reload()
    ready(page)
    tab(page, "Currents")
    mouse_click(page, case)
    assert directions()[:2] == ["in", "out"]                        # loaded amps give the direction


# ---------------------------------------------------------------- reload in the Run tab (#18)
@need_boards
def test_reload_in_the_run_tab_keeps_its_panel(page):
    tab(page, "Run")
    page.wait_for_selector("#run-bar")
    with page.expect_response("**/api/config") as got:              # the form loads again, drawing the panel
        page.click("#reload")
    got.value.finished()
    page.wait_for_timeout(1000)
    assert page.locator("#view-nav").count() == 1 and page.locator("#check-rows .check-row").count() > 0
