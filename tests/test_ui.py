"""Headless browser check of the viewer and the form (needs `pip install -r requirements-dev.txt` and Google Chrome)."""
import json
import threading
import urllib.request
import tomllib

import pytest

sync_api = pytest.importorskip("playwright.sync_api")


from phase5_common import SHOTS, copy_into  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login



@pytest.fixture(scope="module")
def app(tmp_path_factory):
    """A server with no project loaded; HOME is a tmp folder holding copies of kelvin and Load."""
    home = tmp_path_factory.mktemp("home")
    for name in ("kelvin", "Load"):
        copy_into(home, name)
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    store = Session()
    srv = make_server(store, 8860)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    for name in ("kelvin", "Load"):  # seed the recent list, then forget the loaded project
        req = urllib.request.Request(base + "/api/open", json.dumps({"path": str(home / name)}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req).read()
    store.state = None
    yield base, home / "Load", home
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
        pg = browser.new_page(viewport={"width": 1500, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        pg.errors = errors
        pg.goto(login(app[0]))
        yield pg
        browser.close()


def wait_board(page, name):
    try:
        page.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config")
    except sync_api.TimeoutError:
        raise AssertionError(f"board did not load: {page.errors} {page.inner_text('#pk-error')!r}")
    assert page.evaluate("window.cuprum.viewer.board.project") == name


def board_pad(page, pad_id):
    return page.evaluate("(id) => window.cuprum.viewer.board.pads.find(p => p.id === id)", pad_id)


def click_pad(page, pad_id, mm=14):
    p = board_pad(page, pad_id)
    page.evaluate("([x, y, mm]) => window.cuprum.viewer.zoomTo(x, y, mm)", [p["x"], p["y"], mm])
    box = page.locator(f'#viewer .pads path[data-id="{pad_id}"]').bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def view(page):
    return page.evaluate("({...window.cuprum.viewer.view, flipped: window.cuprum.viewer.flipped})")


def tab(page, name):
    page.locator("#tabs button", has_text=name).click()


def test_picker_flow(page, app):
    page.wait_for_selector("#picker:not([hidden])")
    assert page.title() == "Cuprum"
    page.wait_for_selector("#pk-recent .pk-row")
    page.wait_for_selector("#pk-browse .pk-tag")
    assert page.locator("#pk-recent .pk-row").count() == 2
    assert page.locator("#pk-browse .pk-row .pk-tag").count() == 2  # kelvin and Load hold a project
    page.fill("#pk-search", "kelvin")
    page.wait_for_selector("#pk-results .pk-row")
    assert page.locator("#pk-results .pk-row").count() == 1
    page.screenshot(path=str(SHOTS / "cuprum_f4_picker.png"))
    page.press("#pk-search", "Enter")
    page.wait_for_selector("#picker", state="hidden", timeout=60000)
    wait_board(page, "kelvin")
    assert page.title() == "Cuprum · kelvin"
    assert str(app[2] / "kelvin" / "kelvin.kicad_pro") == page.get_attribute("#project-name", "title")
    page.click("#open-project")
    page.wait_for_selector("#picker:not([hidden])")
    assert page.locator("#pk-close").is_visible()
    page.locator('#pk-recent .pk-row[data-pro$="Load.kicad_pro"]').click()
    page.wait_for_selector("#picker", state="hidden", timeout=60000)
    wait_board(page, "Load")
    assert page.title() == "Cuprum · Load"
    assert page.locator("#tabs button").all_inner_texts() == ["Environment", "Nets", "Currents", "Parts", "Run"]
    assert not page.errors, page.errors


def test_viewer_interactions(page):
    page.evaluate("window.cuprum.viewer.fit()")
    v0 = view(page)
    c = page.locator("#viewer svg").bounding_box()
    cx, cy = c["x"] + c["width"] / 2, c["y"] + c["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 80, cy + 40, steps=5)
    page.mouse.up()
    v1 = view(page)
    assert v1["cx"] < v0["cx"] and v1["cy"] < v0["cy"] and v1["s"] == v0["s"]
    page.mouse.move(cx, cy)
    page.mouse.wheel(0, -300)
    page.wait_for_timeout(100)
    assert view(page)["s"] > v1["s"]
    page.locator(".layer-panel label", has_text="View from below").locator("input").check()
    assert view(page)["flipped"] is True
    page.locator(".layer-panel label", has_text="View from below").locator("input").uncheck()
    assert view(page)["flipped"] is False
    click_pad(page, "J1.2")
    net = page.evaluate("window.cuprum.viewer.selectedNet")
    assert page.evaluate("(n) => window.cuprum.viewer.netName.get(n)", net) == "/V_Load"
    assert page.locator("#viewer .hl path").count() > 0 and page.locator("#viewer .pad-hi").count() >= 3
    page.keyboard.press("Escape")
    assert page.evaluate("window.cuprum.viewer.selectedNet") is None
    assert page.locator("#viewer .hl path").count() == 0


def test_redes_and_componentes(page):
    tab(page, "Nets")
    rows = page.locator("#tab-body tr.pick")
    n_filtered = rows.count()
    page.locator("#tab-body label.inline input").uncheck()
    assert page.locator("#tab-body tr.pick").count() > n_filtered
    page.locator("#tab-body label.inline input").check()
    page.locator("#tab-body input.filter").fill("v_load")
    assert page.locator("#tab-body tr.pick").count() == 1
    page.locator("#tab-body tr.pick").click()
    assert page.evaluate("window.cuprum.viewer.netName.get(window.cuprum.viewer.selectedNet)") == "/V_Load"
    page.locator("#tab-body input.filter").fill("")
    assert page.locator("#tab-body .ring.src-inferred").count() > 5
    page.locator("#tab-body tr[data-net='+12V'] .ring").first.hover()
    assert page.locator(".why-tip").is_visible()
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "cuprum_f2_nets.png"))
    tab(page, "Nets")
    page.screenshot(path=str(SHOTS / "cuprum_f4_nets.png"))
    tab(page, "Parts")
    assert page.locator("#tab-body tr[data-ref='R5']").count() == 1
    page.locator("#tab-body tr[data-ref='R5'] td").first.click()
    assert page.locator("#viewer .fp-hl-rect").count() == 1
    page.screenshot(path=str(SHOTS / "cuprum_f2_componentes.png"))
    page.keyboard.press("Escape")
    assert page.locator("#viewer .fp-hl-rect").count() == 0
    tab(page, "Environment")
    assert page.locator("#tab-body input[type=number]").nth(1).is_disabled()
    page.locator("#tab-body select").first.select_option("forced")
    assert page.locator("#tab-body input[type=number]").nth(1).is_enabled()
    page.screenshot(path=str(SHOTS / "cuprum_f2_entorno.png"))
    page.locator("#tab-body select").first.select_option("natural")


def test_current_case_and_save(page, app):
    tab(page, "Currents")
    page.click("#case-new")
    page.fill("#tab-body input[type=text]", "Full load")
    page.fill("#tab-body input[type=search]", "V_Load")
    page.locator("#tab-body select.wide").select_option("/V_Load")
    page.click("#case-create")
    assert page.locator(".case-item.sel").count() == 1
    # the pads of the net come proposed, marked as inferred
    rows = page.locator("table.inj tr")
    assert rows.locator("td.name").all_inner_texts() == ["J1.2", "Q1.2", "Q2.2"]
    assert rows.locator("button.dir").all_inner_texts() == ["in", "out", "out"]
    assert rows.locator(".ring.src-inferred").count() == 3
    page.click("#pick-pads")
    # a pad of another net is refused with a message
    click_pad(page, "J1.3")
    assert "not" in page.inner_text("#pick-msg")
    # clicking a pad of the case takes it out, clicking again puts it back
    click_pad(page, "Q2.2")
    assert rows.count() == 2
    click_pad(page, "Q2.2")
    assert rows.count() == 3 and rows.locator(".ring.src-inferred").count() == 2
    # one total, split among the exits
    page.fill("#case-total", "14.5")
    assert [rows.nth(k).locator("input").input_value() for k in range(3)] == ["14.5", "7.25", "7.25"]
    # an unchecked pad of the net can be added from the list, and takes its share
    page.locator("#other-pads summary").click()
    page.locator('#other-pads input[data-add="R35.1"]').click()
    assert rows.count() == 4 and rows.nth(1).locator("input").input_value() == "4.833333"
    assert page.locator(".sum.ok").count() == 1
    rows.nth(3).locator("button.x").click()
    page.click("#confirm-all")
    assert rows.locator(".ring.src-inferred").count() == 0
    if not page.locator("#pick-pads.on").count():
        page.click("#pick-pads")
    assert page.locator(".sum.ok").count() == 1 and page.inner_text(".sum").startswith("Sum: 0")
    assert page.locator("#viewer circle.mark").count() == 3
    assert page.locator("#viewer circle.mark[stroke='#3fb950']").count() == 1
    assert page.locator("#viewer circle.mark[stroke='#f0883e']").count() == 2
    # an unbalanced case turns red
    rows.nth(2).locator("input").fill("7")
    assert page.locator(".sum.bad").count() == 1
    rows.nth(2).locator("input").fill("7.25")
    # free point on copper of the same net
    page.click("#pick-free")
    p = board_pad(page, "J1.2")
    page.evaluate("([x, y, mm]) => window.cuprum.viewer.zoomTo(x, y, mm)", [p["x"], p["y"], 14])
    box = page.locator('#viewer .pads path[data-id="J1.2"]').bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    assert page.locator("table.inj tr").count() == 4
    assert page.locator("table.inj tr").nth(3).inner_text().startswith("(")
    assert page.inner_text(".sum").startswith("Sum: 0")
    page.keyboard.press("Escape")
    page.locator("table.inj tr").nth(3).locator("button.x").click()
    page.click("#pick-pads") if page.locator("#pick-pads.on").count() else None
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "cuprum_f2_corrientes.png"))
    # an invalid draft is rejected by the server and shown on the field
    page.locator("table.inj tr").nth(2).locator("input").fill("1")
    page.click("#save")
    page.wait_for_selector("#form-status.err")
    assert "do not sum to 0" in page.inner_text("#form-status")
    assert page.locator(".field-err").count() >= 1
    page.locator("table.inj tr").nth(2).locator("input").fill("7.25")
    assert page.locator("#dirty.dirty").count() == 1
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    assert page.locator("#dirty.clean").count() == 1
    assert page.inner_text("#form-status") == f"Saved to {(app[1] / 'cuprum.toml').resolve()}"
    assert page.eval_on_selector("#form-status", "e => e.scrollWidth <= e.clientWidth")        # long paths wrap
    data = tomllib.loads((app[1] / "cuprum.toml").read_text())
    case = data["currents"][0]
    assert case["name"] == "Full load" and case["net"] == "/V_Load"
    amps = {i["pad"]: i["amps"] for i in case["injections"]}
    assert amps == {"J1.2": 14.5, "Q1.2": -7.25, "Q2.2": -7.25}
    assert not page.errors, page.errors


def test_confirm_all_visible(page, app):
    tab(page, "Nets")
    page.locator("#tab-body input.filter").fill("+12v")
    assert page.locator("#tab-body tr.pick").count() == 1
    page.click("#confirm-all")
    assert page.locator("#tab-body tr.pick .ring.src-declared").count() == 2
    page.click("#save")
    page.wait_for_selector("#form-status.ok")
    data = tomllib.loads((app[1] / "cuprum.toml").read_text())
    assert data["nets"]["+12V"] == {"kind": "power", "v_max": 12}
    assert "+5V" not in data["nets"]
    assert not page.errors, page.errors


def test_run_tab(page, app):
    tab(page, "Run")
    page.wait_for_selector("#missing")
    page.click("#run-btn")
    page.wait_for_selector("#check-rows .spin", timeout=10000)
    assert page.locator("#run-btn").is_disabled()
    page.wait_for_selector("#counts", timeout=180000)
    assert page.locator("#run-btn").is_enabled()
    assert page.locator(".check-row").count() >= 8
    assert page.locator(".check-row[data-status='running']").count() == 0
    assert (app[1] / "cuprum-results" / "latest").exists()
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "cuprum_f3_resultados.png"))
    page.screenshot(path=str(SHOTS / "cuprum_f4_run.png"))
    page.click("#view-nav button[data-view='Current']")
    finding = page.locator(".finding", has_text="allowed current").first
    if finding.count() == 0:
        finding = page.locator(".finding").first
    before = view(page)["s"]
    finding.click()
    assert view(page)["s"] > before * 2
    assert page.locator("#viewer circle.mark").count() >= 1
    options = page.locator("#map-select option").all_inner_texts()
    dens = next(o for o in options if o.startswith("Current density") and "B.Cu" in o)
    page.select_option("#map-select", label=dens)
    assert page.locator("#viewer [data-overlay='results'] image").count() == 1
    assert page.locator("#colorbar .cb-grad").count() == 1
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "cuprum_f3_densidad.png"))
    page.click("#view-nav button[data-view='Voltage']")
    pot = next(o for o in page.locator("#map-select option").all_inner_texts() if o.startswith("DC drop") and "B.Cu" in o)
    page.select_option("#map-select", label=pot)
    page.fill("#map-opacity", "60")
    page.screenshot(path=str(SHOTS / "cuprum_f3_potencial.png"))
    page.select_option("#map-select", label="No map")
    assert page.locator("#viewer [data-overlay='results']").count() == 0
    assert not page.errors, page.errors
