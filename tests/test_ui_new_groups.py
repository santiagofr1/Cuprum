"""#10: one view per group of checks in the Run tab and its summary in the report, driven with real clicks (headless browser)."""
import shutil
import json
import threading

import pytest

from phase5_common import SHOTS, copy_load, TOML5
from server_common import login
from ui_new_common import group as nav_to, ready, run, step, tab  # noqa: E402

sync_api = pytest.importorskip("playwright.sync_api")

# Q1 has all the data of its heatsink and ends 4 K under its 125 °C limit; Q2 sits on one without any
CHECKS = ["thermal.map", "thermal.junction", "current.density", "current.capacity", "voltage.drop", "switching.hotloop", "assembly.fiducials"]
TOML = TOML5.replace("[parts.Q1]\nheatsink = true\n",
                     '[parts.Q1]\nheatsink = true\npower_w = 65\ntheta_jc = 0.5\ntheta_cs = 0.5\nsink = "main"\n') \
    + f"\n[heatsinks.main]\ntheta_sa = 0.4\n\n[run]\nchecks = {json.dumps(CHECKS)}\n"
VIEWS = ["Integrity", "Current", "Voltage", "Thermal", "Parts", "Switching", "EMC", "Assembly", "Mechanics", "Circuit", "History"]
ORDER = {"error": 0, "warning": 1, "info": 2}
GROUPS = ".review-list #groups button"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum.project import find_project
    from cuprum.results import latest
    from cuprum.runner import run_all
    from cuprum.api.http import make_server
    from cuprum.session import Session
    home = tmp_path_factory.mktemp("groups")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder)
    (folder / "cuprum.toml").write_text(TOML)
    store = Session.open(find_project(folder))
    results = run_all(store.state.project, store.state.run_input())
    store.state.results = latest(store.state.project)
    srv = make_server(store, 8940)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", folder, json.loads(json.dumps(results, default=float))
    srv.shutdown()
    srv.server_close()
    mp.undo()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = pw.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1500, "height": 900})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    yield pg
    ctx.close()
    assert not errors, errors


def review(page, base):
    page.goto(login(base))
    ready(page)
    step(page, "Review")
    page.wait_for_selector("#counts")


def nav(page, view):
    nav_to(page, view)
    assert pressed(page) == [view]


def pressed(page):
    return page.locator(f"{GROUPS}[aria-pressed='true']").evaluate_all("l => l.map(b => b.dataset.group)")


def maps(page):
    """(images, vector shapes) of the result map on the board."""
    on = "#viewer [data-overlay='results']"
    return page.locator(f"{on} image").count(), page.locator(f"{on} polyline").count()


def chosen(page):
    return page.input_value("#map-select")


def rows_of(results, group):
    return [r for r in results["checks"] if r["group"] == group]


def expected_status(rows):
    return next((s for s in ("fail", "warn", "pass", "info") if any(r["status"] == s for r in rows)), "notrun")


def table(page, root="#thermal-parts"):
    return page.locator(f"{root} tbody tr").evaluate_all(
        "l => l.map(tr => [tr.dataset.ref, tr.dataset.status, ...[...tr.cells].slice(1).map(td => td.textContent)])")


def fits(page):
    """Nothing wider than the column of the lists, and nothing of the page scrolls sideways."""
    return page.evaluate("""() => { const b = document.querySelector('.review-list'), edge = b.getBoundingClientRect().right;
        return b.scrollWidth <= b.clientWidth && document.documentElement.scrollWidth <= innerWidth &&
            [...b.querySelectorAll('*')].filter((n) => !n.closest('pre, select, .sr, fieldset legend'))
              .every((n) => n.getBoundingClientRect().right <= edge + 1); }""")


def shot(page, name):
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / name))


def test_navigation_and_overview(page, app):
    base, _folder, results = app
    review(page, base)
    buttons = page.locator(GROUPS)
    assert buttons.evaluate_all("l => l.map(b => b.dataset.group)") == VIEWS and pressed(page) == ["Integrity"]
    for group in VIEWS:
        b = page.locator(f"{GROUPS}[data-group='{group}']")
        status = expected_status(rows_of(results, group))
        assert b.get_attribute("data-status") == status and b.locator(f".st-ring.{status}").count() == 1, group
    ring = page.locator(f"{GROUPS}[data-group='EMC'] .st-ring circle")             # nothing of it ran: dashed
    assert ring.evaluate("n => getComputedStyle(n).strokeDasharray") != "none"
    # the counts, the run controls and, asked for, the data and the estimate
    for sel in ("#run-btn", "#counts", "#group-view"):
        assert page.locator(sel).count() == 1, sel
    page.click("#checks-btn")
    for sel in ("#missing", "#run-estimate", "#check-picker .check"):
        assert page.locator(sel).count() >= 1, sel
    page.keyboard.press("Escape")
    assert fits(page)
    page.evaluate("window.cuprum.viewer.fit()")
    shot(page, "cuprum_groups_overview.png")
    nav(page, "Thermal")
    assert page.locator("#group-view[data-group='Thermal']").count() == 1 and page.locator("#run-btn").is_enabled()


def test_group_summary_and_findings(page, app):
    base, _folder, results = app
    review(page, base)
    nav(page, "Thermal")
    rows = rows_of(results, "Thermal")
    count = lambda s: sum(r["status"] == s for r in rows)
    text = page.inner_text("#group-summary")
    assert text.startswith("Thermal: ") and "1 not run" in text and count("notrun") == 1
    words = {"fail": "failed", "warn": "with warnings", "pass": "passed"}
    for status, word in words.items():
        if count(status):
            assert f"{count(status)} {word}" in text or f"{count(status)} check {word}" in text or f"{count(status)} checks {word}" in text
    findings = [f for r in rows for f in r["findings"]]
    urgent = next((f for f in findings if f["severity"] == "error"), None) or next(f for f in findings if f["severity"] == "warning")
    assert f"Most urgent: {urgent['message'].rstrip('.')}." in text
    checks = page.locator("#group-view .check")
    assert checks.evaluate_all("l => l.map(n => [n.dataset.check, n.dataset.status])") == [[r["id"], r["status"]] for r in rows]
    assert "Not run: Not selected" in page.inner_text(".check[data-check='thermal.vias']")
    assert page.locator(".check[data-check='thermal.map'] .st-ring").count() == 1
    # findings of this group only, all of them, those of one check together and errors first
    listed = page.locator("#findings .finding")
    assert listed.count() == len(findings)
    ids = listed.evaluate_all("l => l.map(n => n.dataset.id)")
    owner = {f["id"]: r["id"] for r in rows for f in r["findings"]}
    order = [owner[i] for i in ids]
    assert sorted(ids) == sorted(owner) and order == sorted(order, key=list(dict.fromkeys(order)).index)
    sev = listed.evaluate_all("l => l.map(n => n.className.split('sev-')[1].split(' ')[0])")
    for cid in set(order):
        mine = [ORDER[s] for s, o in zip(sev, order) if o == cid]
        assert mine == sorted(mine), cid
    page.locator("#findings .finding", has_text="power unknown").first.click()
    assert page.locator("#viewer .fp-hl-rect, #viewer circle.mark:not([data-marker] *)").count() >= 1
    assert pressed(page) == ["Thermal"] and maps(page) == (1, 0)
    # a group where nothing ran says why
    nav(page, "EMC")
    assert page.inner_text("#group-summary") == f"EMC: {len(rows_of(results, 'EMC'))} checks not run."
    assert all("Not run: Not selected" in t for t in page.locator("#group-view .check").all_inner_texts())
    assert page.inner_text("#no-findings").startswith("No findings.") and page.locator("#thermal-parts").count() == 0
    assert page.locator("#map-select").is_disabled() and maps(page) == (0, 0)


def test_each_group_brings_its_map(page, app):
    base = app[0]
    review(page, base)
    nav(page, "Thermal")
    assert chosen(page) == "temperature:full load:F.Cu" and maps(page) == (1, 0) and "°C" in page.inner_text("#colorbar")
    options = page.locator("#map-select option").all_inner_texts()
    assert options[0] == "No map" and all(o.startswith("Coupled heat map") for o in options[1:])
    page.fill("#map-opacity", "50")
    assert page.locator("#viewer [data-overlay='results']").evaluate("g => g.style.opacity") == "0.5"
    page.evaluate("window.cuprum.viewer.fit()")
    shot(page, "cuprum_groups_thermal.png")
    nav(page, "Current")
    assert chosen(page).startswith("density:") and chosen(page).endswith(":F.Cu") and maps(page) == (1, 0)
    assert all(o.startswith("Current density") for o in page.locator("#map-select option").all_inner_texts()[1:])
    assert page.locator("#thermal-parts").count() == 0 and page.locator("#colorbar .grad").count() == 1
    page.evaluate("window.cuprum.viewer.fit()")
    shot(page, "cuprum_groups_current.png")
    nav(page, "Voltage")
    assert chosen(page).startswith("potential:") and maps(page) == (1, 0) and "mV" in page.inner_text("#colorbar")
    nav(page, "Switching")
    assert chosen(page).startswith("hotloop:") and maps(page) == (0, 1) and page.inner_text("#colorbar") == ""
    assert page.locator("#viewer [data-overlay='results']").evaluate("g => g.style.opacity") == "1"
    nav(page, "Assembly")                                                              # nothing stale stays
    assert maps(page) == (0, 0)
    nav(page, "Thermal")
    assert maps(page) == (1, 0)
    step(page, "Setup")
    assert maps(page) == (0, 0)


def test_view_and_map_across_steps(page, app):
    base = app[0]
    review(page, base)
    nav(page, "Thermal")
    other = page.locator("#map-select option").all_inner_texts()[2]
    page.select_option("#map-select", label=other)
    value = chosen(page)
    for name in ("Environment", "Nets", "Currents", "Parts"):
        tab(page, name)
        assert maps(page) == (0, 0), name
        step(page, "Review")
        page.wait_for_selector("#group-view")
        assert pressed(page) == ["Thermal"] and chosen(page) == value and maps(page) == (1, 0)
    page.select_option("#map-select", label="No map")
    step(page, "Compare")
    step(page, "Review")
    page.wait_for_selector("#group-view")
    assert chosen(page) == "" and maps(page) == (0, 0)
    nav(page, "Current")
    nav(page, "Thermal")                                                               # entering again: the default map
    assert chosen(page) == "temperature:full load:F.Cu" and maps(page) == (1, 0)
    # another project starts in Setup, without the map, and Review at its first group
    page.click("#open-project")
    page.fill("#pk-search", "Load")
    page.wait_for_selector("#pk-results .row")
    page.locator("#pk-results .row").first.click()
    page.wait_for_selector("#picker", state="hidden", timeout=60000)
    assert maps(page) == (0, 0) and page.locator("#add-source, #power-tree-graph, .setup").count() >= 1
    step(page, "Review")
    page.wait_for_selector("#counts")
    assert pressed(page) == ["Integrity"]


def test_thermal_parts_table(page, app):
    base, _folder, results = app
    review(page, base)
    nav(page, "Thermal")
    data = next(r for r in results["checks"] if r["id"] == "thermal.junction")["data"]["rows"]
    got = table(page)
    assert sorted(r[0] for r in got) == sorted(r["ref"] for r in data)
    by = {r[0]: r[1:] for r in got}
    assert by["Q1"] == ["warn", "121.0", "125.0", "4.0", "heatsink junction"]
    assert by["Q2"][:2] == ["warn", "not computed"] and by["Q2"][3:] == ["-", "heatsink junction"] and got[-1][0] == "Q2"
    assert "missing power of Q2" in page.locator("#thermal-parts tr[data-ref='Q2']").get_attribute("title")
    assert by["D10"][-1] == "junction" and by["R5"][-1] == "board only"
    margins = [float(r[4]) for r in got if r[4] != "-"]
    assert margins == sorted(margins)
    for _ref, status, temp, limit, margin, _kind in (r for r in got if r[4] != "-"):
        assert float(margin) == pytest.approx(float(limit) - float(temp), abs=0.11)
        assert status == ("fail" if float(margin) < 0 else "warn" if float(margin) < 10 else "pass")
    page.locator("#thermal-parts tr[data-ref='Q1'] button").click()
    outline = lambda: page.locator("#viewer .fp-hl-rect").evaluate_all("l => l.map(n => n.dataset.ref)")
    assert outline() == ["Q1"] and page.locator("#thermal-parts tr.sel").get_attribute("data-ref") == "Q1"
    inside = """() => { const box = document.querySelector('#viewer svg').getBoundingClientRect(),
        r = document.querySelector('#viewer .fp-hl-rect').getBoundingClientRect();
        return r.left >= box.left && r.right <= box.right && r.top >= box.top && r.bottom <= box.bottom && r.height > box.height / 4; }"""
    assert page.evaluate(inside)
    page.locator("#thermal-parts tr[data-ref='D10'] button").click()
    assert outline() == ["D10"] and page.locator("#thermal-parts tr.sel").count() == 1 and page.evaluate(inside)
    assert maps(page) == (1, 0)
    page.locator("#thermal-parts").scroll_into_view_if_needed()
    shot(page, "cuprum_groups_thermal_parts.png")


def test_nothing_overflows_the_panel(page, app):
    review(page, app[0])
    for view in VIEWS:
        nav(page, view)
        assert fits(page), view


def test_run_from_a_group_view(page, app):
    review(page, app[0])
    nav(page, "Thermal")
    shutil.rmtree(app[1] / "cuprum-results" / ".cache")                                # a run with something to do
    page.click("#run-btn")
    page.wait_for_selector("#run-progress", timeout=20000)
    assert page.locator("#run-btn").is_disabled() and pressed(page) == ["Thermal"]
    page.wait_for_selector("#group-view .check[data-status='running'], #group-view .check[data-status='queued']", timeout=20000)
    tab(page, "Parts")                                                                 # the run goes on in another step
    step(page, "Review")
    page.wait_for_selector("#run-progress", state="detached", timeout=300000)
    assert pressed(page) == ["Thermal"] and maps(page) == (1, 0) and page.locator("#run-btn").is_enabled()


def test_report_groups(page, app):
    base, _folder, _results = app
    review(page, base)
    texts = {}
    for group in ("Current", "Assembly", "Thermal"):
        nav(page, group)
        texts[group] = page.inner_text("#group-summary")
    in_app = table(page)
    page.goto(base + "/api/report")
    page.wait_for_selector("#report .group-block")
    block = lambda g: page.locator(".group-block", has=page.locator(":scope > summary .gname", has_text=g))
    for group, text in texts.items():
        assert block(group).locator(".group-sum").inner_text() == text and block(group).locator(".group-sum").is_visible()
    assert page.locator("#thermal-parts").count() == 1 and block("Thermal").locator("#thermal-parts").count() == 1
    assert table(page) == in_app
    assert page.locator("#r-board [data-overlay='results']").count() == 0              # a group loads no map
    page.locator("#thermal-parts tr[data-ref='Q1'] button").click()
    assert page.locator("#r-board .fp-hl-rect").evaluate_all("l => l.map(n => n.dataset.ref)") == ["Q1"]
    shot(page, "cuprum_groups_report_thermal.png")
    block("Thermal").locator(":scope > summary").click()
    assert not page.locator("#thermal-parts").is_visible() and page.locator("#r-board [data-overlay='results']").count() == 0
    block("Thermal").locator(":scope > summary").click()
    assert page.locator("#thermal-parts").is_visible() and page.locator("#r-board [data-overlay='results']").count() == 0
    page.set_viewport_size({"width": 440, "height": 900})
    page.click("#r-expand")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.evaluate("[...document.querySelectorAll('#r-main *')].every(n => n.closest('pre') || n.parentElement.closest('svg') || n.getBoundingClientRect().right <= innerWidth + 1)")
