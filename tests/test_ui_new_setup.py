"""Headless browser check of the Setup forms of the new interface (frontend/src/components/settings), and that they write
the same cuprum.toml as the forms of the classic one (#74)."""
import json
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
[environment]
ambient_c = 30
proposed = ["ambient_c"]

[nets."+12V"]
v_max = 12
v_min = -1
proposed = ["v_max", "v_min"]
"""


def serve(folder, port):
    srv = make_server(Session.open(find_project(folder)), port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = pw.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture(scope="module")
def projects(tmp_path_factory):
    """A tmp HOME with a copy of Load (under new/) and one of kelvin."""
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folders = {}
    for key, name in (("new", "Load"), ("kelvin", "kelvin")):
        (home / key).mkdir()
        folders[key] = copy_into(home / key, name)
        (folders[key] / "cuprum.toml").unlink(missing_ok=True)
    (folders["new"] / "cuprum.toml").write_text(SEED, encoding="utf-8")
    yield folders
    mp.undo()


def open_page(browser, base, path):
    context = browser.new_context(viewport={"width": 1500, "height": 900})
    context.request.get(login(base))
    pg = context.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    # the refused saves of these tests (400, 409) are logged by the browser itself
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error"
          and not ("Failed to load resource" in m.text and ("400" in m.text or "409" in m.text)) else None)
    pg.goto(base + path)
    return pg


@pytest.fixture(scope="module")
def app(browser, projects):
    srv, base = serve(projects["new"], 9010)
    pg = open_page(browser, base, "/")
    pg.wait_for_selector("#add-source")
    pg.get_by_role("tab", name="Environment").click()
    pg.wait_for_selector("#tab-body .row")
    yield pg, projects["new"] / "cuprum.toml", base
    pg.context.close()
    srv.shutdown()
    srv.server_close()


def tab(page, name):
    page.get_by_role("tab", name=name).click()


def field(page, path):
    return page.locator(f'[data-path=\'{path}\']').locator("input:not([type=checkbox]), select, input[type=checkbox]").first


def source(page, path):
    return page.locator(f'[data-path=\'{path}\'] [data-source]').first.get_attribute("data-source")


def save(page):
    page.click("#save")
    page.wait_for_selector("#form-status.ok")


def saved(toml):
    return tomllib.loads(toml.read_text(encoding="utf-8"))


def click_pad(page, pad_id, mm=14):
    p = page.evaluate("(id) => window.cuprum.viewer.board.pads.find(p => p.id === id)", pad_id)
    page.evaluate("([x, y, mm]) => window.cuprum.viewer.zoomTo(x, y, mm)", [p["x"], p["y"], mm])
    box = page.locator(f'#viewer .pads path[data-id="{pad_id}"]').bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def test_tabs_are_an_aria_tablist(app):
    page = app[0]
    assert page.get_by_role("tab").all_inner_texts() == ["Power tree", "Environment", "Nets", "Parts", "Loads", "Heatsinks", "Currents", "Stackup", "Isolation", "Checks", "Mechanics"]
    page.get_by_role("tab", name="Environment").focus()
    page.keyboard.press("ArrowRight")
    assert page.get_by_role("tab", name="Nets").get_attribute("aria-selected") == "true"
    assert page.evaluate("document.activeElement.textContent") == "Nets"
    page.keyboard.press("End")
    assert page.get_by_role("tab", name="Mechanics").get_attribute("aria-selected") == "true"
    page.keyboard.press("ArrowRight")  # around to the first
    assert page.get_by_role("tab", name="Power tree").get_attribute("aria-selected") == "true"
    page.keyboard.press("ArrowRight")
    assert page.get_by_role("tab", name="Environment").get_attribute("aria-selected") == "true"
    assert page.locator("#dirty.clean").count() == 1 and page.locator("#save").is_disabled()
    assert page.locator("#missing-count").inner_text().endswith("missing")


def test_proposed_value_chip_and_confirm(app):
    page, toml, _ = app
    path = "environment.ambient_c"
    assert source(page, path) == "proposed"
    chip = page.locator(f"[data-path='{path}'] [data-source]")
    tip = page.locator(f"[data-path='{path}'] [role=tooltip]")
    assert not tip.is_visible()
    chip.focus()
    assert tip.is_visible() and "proposed" in tip.inner_text()
    chip.blur()
    chip.hover()
    assert tip.is_visible()
    page.locator(f"[data-path='{path}']").get_by_role("button", name="Confirm").click()
    assert source(page, path) == "declared" and page.locator("#dirty.dirty").count() == 1
    save(page)
    assert saved(toml)["environment"] == {"ambient_c": 30}


def test_environment_is_edited_and_saved(app):
    page, toml, _ = app
    assert field(page, "environment.air_speed_ms").is_disabled()
    field(page, "environment.airflow").select_option("forced")
    field(page, "environment.air_speed_ms").fill("2.5")
    assert "forced: h" in page.inner_text("#convection-model")
    field(page, "environment.copper_um.F.Cu").fill("105")
    field(page, "environment.assembly").select_option(label="Assembled, conformal coating")
    field(page, "corners.current_factor").fill("")
    field(page, "corners.current_factor").press_sequentially("1.25")  # half typed numbers are not overwritten
    page.keyboard.press("Control+s")
    page.wait_for_selector("#form-status.ok")
    assert page.inner_text("#form-status") == f"Saved to {toml.resolve()}"
    data = saved(toml)
    assert data["environment"] == {"ambient_c": 30, "airflow": "forced", "air_speed_ms": 2.5, "copper_um": {"F.Cu": 105},
                                   "assembly": "assembled_coated"}
    assert data["corners"] == {"current_factor": 1.25}


def test_validation_error_at_its_field(app):
    page = app[0]
    field(page, "corners.current_factor").fill("0.5")
    page.click("#save")
    page.wait_for_selector("#form-status.err")
    assert "corners.current_factor" in page.inner_text("#form-status")
    assert page.locator("[data-path='corners.current_factor'] .field-err").count() == 1
    field(page, "corners.current_factor").fill("1.25")
    assert page.locator("#dirty.clean").count() == 1


def test_nets_search_select_and_save(app):
    page, toml, _ = app
    tab(page, "Nets")
    n = page.locator("tr.pick").count()
    page.get_by_label("power and analog only").uncheck()
    assert page.locator("tr.pick").count() > n
    page.get_by_label("power and analog only").check()
    page.locator("input.filter").fill("v_load")
    assert page.locator("tr.pick").count() == 1
    page.locator("tr.pick td.name button").click()
    assert page.evaluate("window.cuprum.viewer.netName.get(window.cuprum.viewer.selectedNet)") == "/V_Load"
    assert page.locator('[data-field="net"]').inner_text() == "/V_Load"  # the inspector follows
    field(page, 'nets."/V_Load".v_max').fill("60")
    page.locator("input.filter").fill("+12v")
    assert "v_min -1" in page.inner_text(".hidden-mark")
    page.click("#confirm-all")
    assert page.locator(".hidden-mark").count() == 0
    save(page)
    nets = saved(toml)["nets"]
    assert nets["/V_Load"] == {"v_max": 60}
    assert nets["+12V"] == {"kind": "power", "v_max": 12, "v_min": -1}


def test_parts_heatsink_soa_and_temperatures(app):
    page, toml, _ = app
    rows = [{"kind": "sink", "ref": "Q2", "sink": "main", "scenario": "main", "t_junction": 81.25, "t_case": 70,
             "t_sink": 60, "t_max": 150, "missing": []}]
    run = {"checks": [{"id": "thermal.map", "data": {"scenarios": {"main": {"parts": {"Q1": {"t_board": 52.04}}}}}},
                      {"id": "thermal.junction", "data": {"rows": rows}}]}
    page.route("**/api/results", lambda r: r.fulfill(json=[{"id": "x"}]))
    page.route("**/api/results/latest", lambda r: r.fulfill(json=run))
    tab(page, "Parts")
    page.wait_for_function("document.querySelector('td.temp[data-ref=Q1]').textContent === '52.0'")
    assert page.inner_text("td.temp[data-ref=Q2]") == "Tj 81.3"
    page.unroute("**/api/results")
    page.unroute("**/api/results/latest")
    page.locator("tr[data-ref=Q1] td.name button.rowname").click()
    assert page.locator("#viewer .fp-hl-rect").count() == 1
    field(page, "parts.Q1.power_w").fill("3")
    assert field(page, "parts.Q1.heatsink").is_checked()  # inferred: off and on declares it
    field(page, "parts.Q1.heatsink").uncheck()
    field(page, "parts.Q1.heatsink").check()
    detail = page.locator("tr.hs-detail[data-hs=Q1]")
    assert detail.is_visible()  # data is missing
    field(page, "parts.Q1.theta_jc").fill("0.5")
    field(page, "parts.Q1.theta_cs").fill("0.4")
    page.locator("[data-path='parts.Q1.sink'] input").fill("main")
    field(page, "heatsinks.main.theta_sa").fill("1.2")
    field(page, "parts.Q2.heatsink").uncheck()
    field(page, "parts.Q2.heatsink").check()
    page.locator("tr.hs-detail[data-hs=Q2] button[data-sink=main]").click()
    assert "shared by Q1, Q2" in detail.inner_text()
    page.locator("tr[data-ref=Q1] .soa-toggle").click()
    soa = page.locator("tr.soa-detail:visible")
    soa.locator(".soa-add").click()
    soa.locator("input").nth(0).fill("10")
    soa.locator("input").nth(1).fill("6")
    save(page)
    data = saved(toml)
    assert data["parts"]["Q1"] == {"power_w": 3, "heatsink": True, "theta_jc": 0.5, "theta_cs": 0.4, "sink": "main",
                                   "soa": [[10, 6]]}
    assert data["parts"]["Q2"] == {"heatsink": True, "sink": "main"}
    assert data["heatsinks"] == {"main": {"theta_sa": 1.2}}
    page.evaluate("window.cuprum.viewer.fit()")


def test_current_case_by_picking_pads(app):
    page, toml, _ = app
    tab(page, "Currents")
    page.click("#case-new")
    page.click("#case-create")
    assert "Enter a name" in page.inner_text(".panel-box")
    page.fill("#case-name", "Full load")
    page.fill("#case-search", "V_Load")
    page.press("#case-search", "Enter")
    assert page.inner_text("#case-net-chosen") == "Net: /V_Load"
    page.click("#case-create")
    rows = page.locator("table.inj tr")
    assert rows.locator("button.rowname").all_inner_texts() == ["J1.2", "Q1.2", "Q2.2"]
    assert rows.locator("button.dir").all_inner_texts() == ["in", "out", "out"]
    assert rows.locator("[data-source=inferred]").count() == 3
    # start from no points and pick them on the board
    for _ in range(3):
        rows.first.locator("button.x").click()
    page.click("#pick-pads")
    click_pad(page, "J1.3")
    assert "not" in page.inner_text("#pick-msg")
    for pad in ("J1.2", "Q1.2", "Q2.2"):
        click_pad(page, pad)
    assert rows.locator("button.rowname").all_inner_texts() == ["J1.2", "Q1.2", "Q2.2"]
    page.keyboard.press("Escape")
    assert page.locator("#pick-pads.on").count() == 0
    page.fill("#case-total", "14.5")
    assert [rows.nth(k).locator("input").input_value() for k in range(3)] == ["14.5", "7.25", "7.25"]
    page.locator("#other-pads summary").click()
    page.locator('#other-pads input[data-add="R35.1"]').click()
    assert rows.count() == 4 and rows.nth(1).locator("input").input_value() == "4.833333"
    rows.nth(3).locator("button.x").click()
    assert page.locator(".sum.ok").count() == 1
    assert page.locator("#viewer circle.mark[stroke='#3fb950']").count() == 1
    assert page.locator("#viewer circle.mark[stroke='#f0883e']").count() == 2
    page.click("#pick-free")
    click_pad(page, "J1.2")
    assert rows.count() == 4 and rows.nth(3).inner_text().startswith("(")
    rows.nth(3).locator("button.x").click()
    page.keyboard.press("Escape")
    page.fill("#scenario", "stall")
    field(page, "currents[0].fault_amps").fill("30")
    rows.nth(2).locator("input").fill("1")
    assert page.locator(".sum.bad").count() == 1
    page.click("#save")
    page.wait_for_selector("#form-status.err")
    assert "do not sum to 0" in page.inner_text("#form-status")
    assert page.locator(".field-err").count() >= 1
    rows.nth(2).locator("input").fill("7.25")
    save(page)
    case = saved(toml)["currents"][0]
    assert (case["name"], case["net"], case["scenario"], case["fault_amps"]) == ("Full load", "/V_Load", "stall", 30)
    assert {i["pad"]: i["amps"] for i in case["injections"]} == {"J1.2": 14.5, "Q1.2": -7.25, "Q2.2": -7.25}
    page.click(".del-case")
    assert page.locator(".case-item").count() == 0 and page.locator("#viewer circle.mark").count() == 0
    save(page)
    assert not saved(toml).get("currents")


def test_reload_keeps_unsaved_changes_and_conflict(app):
    page, toml, _ = app
    tab(page, "Environment")
    field(page, "environment.ambient_c").fill("45")
    page.click("#reload")
    page.wait_for_function("!document.querySelector('#reload').disabled")
    assert field(page, "environment.ambient_c").input_value() == "45"
    toml.write_text(toml.read_text(encoding="utf-8").replace("ambient_c = 30", "ambient_c = 33"), encoding="utf-8")
    page.click("#save")
    page.wait_for_selector("#conflict-msg")
    page.click("#conflict-reload")
    page.wait_for_selector("#conflict-msg", state="detached")
    assert field(page, "environment.ambient_c").input_value() == "33"
    assert page.locator("#dirty.clean").count() == 1


def test_leaving_with_unsaved_changes_asks(app):
    page = app[0]
    field(page, "environment.ambient_c").fill("46")
    assert page.evaluate("!window.dispatchEvent(new Event('beforeunload', {cancelable: true}))")
    page.click("#open-project")
    page.fill("#pk-search", "kelvin")
    page.wait_for_selector("#pk-results .row")
    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    page.locator("#pk-results .row").first.click()
    page.wait_for_timeout(300)
    assert asked and "unsaved" in asked[0]
    page.keyboard.press("Escape")
    page.wait_for_selector("#picker", state="hidden")
    assert field(page, "environment.ambient_c").input_value() == "46"
    field(page, "environment.ambient_c").fill("33")
    assert not page.evaluate("!window.dispatchEvent(new Event('beforeunload', {cancelable: true}))")


def test_another_project_starts_again(app):
    page = app[0]
    for name in ("Parts", "Currents"):
        tab(page, name)
        for project in ("kelvin", "new/Load"):
            page.click("#open-project")
            page.fill("#pk-search", project.split("/")[-1])
            page.wait_for_selector("#pk-results .row")
            page.locator("#pk-results .row", has_text=project.split("/")[0]).first.click()
            page.wait_for_selector("#picker", state="hidden")
            # a new project opens on the first tab, with its own values
            page.wait_for_selector("#add-source")
            assert page.get_by_role("tab", name="Power tree").get_attribute("aria-selected") == "true"
            tab(page, "Environment")
            page.wait_for_selector("#tab-body [data-path='environment.ambient_c']")
            assert page.locator("#dirty.clean").count() == 1
            tab(page, name)
    assert not page.errors, page.errors


def test_screens_and_narrow_window(app):
    page = app[0]
    SHOTS.mkdir(parents=True, exist_ok=True)
    for width, height in ((1500, 900), (800, 900)):
        page.set_viewport_size({"width": width, "height": height})
        for name in ("Environment", "Nets", "Parts", "Loads", "Heatsinks", "Currents"):
            tab(page, name)
            if name == "Currents" and not page.locator(".case-item").count():
                page.click("#case-new")
                page.fill("#case-name", "shot")
                page.locator("select.wide").select_option("/V_Load")
                page.locator("select.wide option[value='/V_Load']").click()
                page.click("#case-create")
            page.evaluate("window.cuprum.viewer.fit()")
            wide = page.evaluate("""() => [document.documentElement, document.querySelector('.body'),
                document.querySelector('#tab-body')].map(e => e.scrollWidth - e.clientWidth)""")
            assert max(wide) <= 0, (width, name, wide)
            page.screenshot(path=str(SHOTS / f"setup_{name.lower()}_{width}.png"))
    page.set_viewport_size({"width": 1500, "height": 900})
    page.click(".del-case")
    assert not page.errors, page.errors


def test_resistance_tool(browser, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    srv, base = serve(copy_into(tmp_path, "strip"), 9020)
    page = open_page(browser, base, "/")
    try:
        page.wait_for_selector("#res-open")
        page.click("#res-open")
        for pad in ("J1.1", "J2.1"):
            box = page.locator(f'#viewer .pads path[data-id="{pad}"]').bounding_box()
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_selector("#res-value")
        value, unit = page.inner_text("#res-value").split()
        assert float(value) == pytest.approx(2.457, rel=0.01) and unit == "mΩ"
        assert page.locator('#viewer [data-overlay^="resistance"] image').count() == 1
        assert page.locator('#viewer [data-mark^="res-"]').count() == 2
        page.select_option("#res-map", "potential")
        page.screenshot(path=str(SHOTS / "setup_resistance.png"))
        page.click("#reload")
        page.wait_for_selector(".res-panel", state="detached")
        assert page.locator('#viewer [data-overlay^="resistance"]').count() == 0
        assert not page.errors, page.errors
    finally:
        page.context.close()
        srv.shutdown()
        srv.server_close()


# ---- a whole session of edits writes this file ----
def many_edits(page, show):
    """Work on every tab; `show` opens one."""
    def confirm_all():
        page.click("#confirm-all")

    show("Environment")
    field(page, "environment.ambient_c").fill("40")
    field(page, "environment.airflow").select_option("forced")
    field(page, "environment.air_speed_ms").fill("2")
    field(page, "environment.copper_um.B.Cu").fill("35")
    field(page, "corners.ambient_max_c").fill("60")
    confirm_all()
    show("Nets")
    field(page, 'nets."/V_Load".v_max').fill("60")
    field(page, 'nets."/SP1".kind').select_option("power")
    confirm_all()
    show("Parts")
    field(page, "parts.Q1.power_w").fill("3")
    field(page, "parts.D10.t_max_c").fill("125")
    field(page, "parts.Q1.heatsink").check()
    field(page, "parts.Q1.theta_jc").fill("0.5")
    page.locator("[data-path='parts.Q1.sink'] input").fill("main")
    field(page, "heatsinks.main.theta_sa").fill("1.2")
    page.locator("tr[data-ref=Q1] .soa-toggle").click()
    page.locator(".soa-add:visible").click()
    page.locator(".soa-row input:visible").nth(0).fill("10")
    page.locator(".soa-row input:visible").nth(1).fill("6")
    confirm_all()
    show("Currents")
    page.click("#case-new")
    page.fill("#case-name", "Full load")
    page.locator("select.wide").select_option("/V_Load")
    page.locator("select.wide option[value='/V_Load']").click()
    page.click("#case-create")
    page.fill("#case-total", "14.5")
    page.fill("#scenario", "full")
    confirm_all()
    save(page)


def test_edits_in_every_tab_write_the_file(app):
    page, toml, _ = app
    toml.write_text(SEED, encoding="utf-8")
    tab(page, "Environment")
    page.click("#reload")
    page.wait_for_function("document.querySelector('[data-path=\"environment.ambient_c\"] input').value === '30'")
    many_edits(page, lambda name: tab(page, name))
    data = saved(toml)
    assert data["environment"] == {"ambient_c": 40, "airflow": "forced", "air_speed_ms": 2, "copper_rise_c": 10,
                                   "fab": "generic", "assembly": "bare", "copper_um": {"B.Cu": 35, "F.Cu": 35},
                                   "plane_edge_mm": 0.5, "stitch_mm": 3, "stub_mm": 3, "pair_mismatch_mm": 1,
                                   "pair_uncoupled_mm": 5, "sense_area_mm": 2, "return_offset_mv": 10,
                                   "return_offset_pct": 1, "convection_factor": 1, "emissivity": 0.9}
    assert data["corners"] == {"copper_tolerance_pct": 0, "ambient_max_c": 60, "current_factor": 1, "resistivity_factor": 1}
    nets = data["nets"]                                    # "Confirm all visible" wrote down what was proposed
    assert len(nets) == 22 and nets["/V_Load"] == {"kind": "power", "v_max": 60} and nets["/SP1"] == {"kind": "power"}
    assert nets["+12V"] == {"v_max": 12, "v_min": -1, "kind": "power"}
    assert data["currents"] == [{"name": "Full load", "net": "/V_Load", "fault_amps": 0, "scenario": "full", "injections": [
        {"pad": "J1.2", "amps": 14.5}, {"pad": "Q1.2", "amps": -7.25}, {"pad": "Q2.2", "amps": -7.25}]}]
    plain = {"heatsink": False, "theta_jb": 0, "t_max_c": 125}
    assert data["parts"].pop("Q1") == {"power_w": 3, "heatsink": True, "theta_jb": 0, "theta_jc": 0.5, "sink": "main",
                                       "t_max_c": 125, "soa": [[10, 6]]}
    assert data["parts"].pop("Q2") == dict(plain, heatsink=True)
    assert sorted(data["parts"]) == ["D1", "D10", "D4", "D9", "L1", "R35", "R41", "R5", "U16", "U5"]
    assert all(part == plain for part in data["parts"].values())
    assert data["heatsinks"] == {"main": {"theta_sa": 1.2}}
    assert not page.errors, page.errors


def test_filters_of_a_check(app):
    page, toml, _ = app
    toml.write_text(SEED, encoding="utf-8")
    tab(page, "Environment")
    page.click("#reload")
    page.wait_for_function("document.querySelector('[data-path=\"environment.ambient_c\"] input').value === '30'")
    tab(page, "Checks")
    page.locator("#filter-check").select_option("assembly.courtyards")
    page.click("#filter-add")
    page.get_by_label("Include assembly.courtyards").fill("ref:U*\nref:NOPE")
    save(page)
    assert saved(toml)["filters"] == {"assembly.courtyards": {"include": ["ref:U*", "ref:NOPE"]}}
    coverage = page.locator('[data-coverage="assembly.courtyards"]')
    page.wait_for_selector('.field-err:has-text("Matches nothing: ref:NOPE")')
    assert coverage.inner_text().startswith("covers ") and " parts" in coverage.inner_text()
    page.get_by_label("Include assembly.courtyards").fill("kind:power")
    page.click("#save")
    page.wait_for_selector("#form-status.err")
    assert page.locator("[data-filter] .field-err").count()
    page.get_by_role("button", name="Remove assembly.courtyards").click()
    save(page)
    assert "filters" not in saved(toml)
