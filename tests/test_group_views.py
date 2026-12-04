"""#10: one view per group of checks in the Run tab and its summary in the report, driven with real clicks (headless browser)."""
import json
import shutil
import threading

import pytest

from phase5_common import BOARDS, SHOTS, TOML5, need_boards

sync_api = pytest.importorskip("playwright.sync_api")

# Q1 has all the data of its heatsink and ends 4 K under its 125 °C limit; Q2 sits on one without any
CHECKS = ["thermal.map", "thermal.junction", "current.density", "current.capacity", "voltage.drop", "switching.hotloop", "assembly.fiducials"]
TOML = TOML5.replace("[parts.Q1]\nheatsink = true\n",
                     '[parts.Q1]\nheatsink = true\npower_w = 65\ntheta_jc = 0.5\ntheta_cs = 0.5\nsink = "main"\n') \
    + f"\n[heatsinks.main]\ntheta_sa = 0.4\n\n[run]\nchecks = {json.dumps(CHECKS)}\n"
VIEWS = ["overview", "Integrity", "Current", "Voltage", "Thermal", "Parts", "Switching", "EMC", "Assembly", "Circuit", "History"]
ORDER = {"error": 0, "warning": 1, "info": 2}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum.project import find_project
    from cuprum.runner import latest, run_all
    from cuprum.server import BoardStore, make_server
    folder = tmp_path_factory.mktemp("groups") / "Potencia"
    shutil.copytree(BOARDS / "Potencia", folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    (folder / "cuprum.toml").write_text(TOML)
    store = BoardStore(find_project(folder))
    store.load()
    results = run_all(store.state.project, store.state.run_input())
    store.state.results = latest(store.state.project)
    srv = make_server(store, 8940)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", folder, json.loads(json.dumps(results, default=float))
    srv.shutdown()
    srv.server_close()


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


def run_tab(page, base):
    page.goto(base)
    page.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=90000)
    tab(page, "Run")
    page.wait_for_selector("#counts")


def tab(page, name):
    page.locator("#tabs button", has_text=name).click()


def nav(page, view):
    page.locator(f"#view-nav button[data-view='{view}']").click()
    assert pressed(page) == [view]


def pressed(page):
    return page.locator("#view-nav button[aria-pressed='true']").evaluate_all("l => l.map(b => b.dataset.view)")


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
    return page.evaluate("""() => { const b = document.querySelector('#tab-body'), edge = b.getBoundingClientRect().right;
        return document.querySelector('#side').getBoundingClientRect().width === 440 && b.scrollWidth <= b.clientWidth &&
            [...b.querySelectorAll('*')].filter((n) => !n.closest('pre, select')).every((n) => n.getBoundingClientRect().right <= edge); }""")


def shot(page, name):
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / name))


@need_boards
def test_navigation_and_overview(page, app):
    base, _folder, results = app
    run_tab(page, base)
    buttons = page.locator("#view-nav button")
    assert buttons.evaluate_all("l => l.map(b => b.dataset.view)") == VIEWS and pressed(page) == ["overview"]
    for group in VIEWS[1:]:
        b = page.locator(f"#view-nav button[data-view='{group}']")
        status = expected_status(rows_of(results, group))
        assert b.get_attribute("data-status") == status and b.locator(f".dot.st-{status}").count() == 1, group
    assert page.locator("#view-nav button[data-view='overview']").get_attribute("data-status") == expected_status(results["checks"])
    ring = page.locator("#view-nav button[data-view='EMC'] .dot")                      # nothing of it ran: grey, dashed
    assert ring.evaluate("n => getComputedStyle(n).outlineStyle") == "dashed"
    # the overview: data, run bar, counts and check list; no group summaries, findings or map here
    for sel in ("#missing", "#run-btn", "#counts", "#run-estimate", "#check-rows .check-row"):
        assert page.locator(sel).count() >= 1, sel
    assert page.locator("#findings, #map-select, #thermal-parts, #group-view, .group-sum").count() == 0 and maps(page) == (0, 0)
    assert "Most urgent" not in page.inner_text("#tab-body") and fits(page)
    page.evaluate("window.cuprum.viewer.fit()")
    shot(page, "cuprum_groups_overview.png")
    nav(page, "Thermal")
    assert page.locator("#group-view[data-group='Thermal']").count() == 1
    assert page.locator("#run-btn").is_enabled() and page.locator("#check-rows, #counts, #missing, #run-estimate").count() == 0


@need_boards
def test_group_summary_and_findings(page, app):
    base, _folder, results = app
    run_tab(page, base)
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
    checks = page.locator("#group-view .group-check")
    assert checks.evaluate_all("l => l.map(n => [n.dataset.check, n.dataset.status])") == [[r["id"], r["status"]] for r in rows]
    assert "Not run: Not selected" in page.inner_text(".group-check[data-check='thermal.vias']")
    assert page.locator(".group-check[data-check='thermal.map'] .dot").count() == 1
    # findings of this group only, grouped by check, errors first
    titles = page.locator("#findings .fgroup-title").all_inner_texts()
    assert len(titles) == sum(bool(r["findings"]) for r in rows) and all(t.startswith("Thermal · ") for t in titles)
    for i in range(len(titles)):
        group = page.locator("#findings .fgroup").nth(i)
        sev = group.locator(".finding").evaluate_all("l => l.map(n => n.className.split('sev-')[1])")
        assert [ORDER[s] for s in sev] == sorted(ORDER[s] for s in sev)
    page.locator("#findings .finding", has_text="power unknown").first.click()
    assert page.locator("#viewer circle.mark").count() == 1
    junction = page.locator("#findings .fgroup", has_text="Thermal · Junction")
    if junction.locator("button.link").count():                                       # past 12, the rest on request
        junction.locator("button.link").click()
    assert junction.locator(".finding").count() == len(next(r for r in rows if r["id"] == "thermal.junction")["findings"])
    assert pressed(page) == ["Thermal"] and maps(page) == (1, 0)
    # a group where nothing ran says why
    nav(page, "EMC")
    assert page.inner_text("#group-summary") == f"EMC: {len(rows_of(results, 'EMC'))} checks not run."
    assert all("Not run: Not selected" in t for t in page.locator("#group-view .group-check").all_inner_texts())
    assert page.inner_text("#findings").endswith("No findings.") and page.locator("#map-select, #thermal-parts").count() == 0


@need_boards
def test_each_group_brings_its_map(page, app):
    base = app[0]
    run_tab(page, base)
    nav(page, "Thermal")
    assert chosen(page) == "temperature:full load:F.Cu" and maps(page) == (1, 0) and "°C" in page.inner_text("#colorbar")
    options = page.locator("#map-select option").all_inner_texts()
    assert options[0] == "No map" and all(o.startswith("Coupled heat map") for o in options[1:])
    page.fill("#map-opacity", "50")
    assert page.evaluate("window.cuprum.viewer.gOverlay.style.opacity") == "0.5"
    page.evaluate("window.cuprum.viewer.fit()")
    shot(page, "cuprum_groups_thermal.png")
    nav(page, "Current")
    assert chosen(page).startswith("density:") and chosen(page).endswith(":F.Cu") and maps(page) == (1, 0)
    assert all(o.startswith("Current density") for o in page.locator("#map-select option").all_inner_texts()[1:])
    assert page.locator("#thermal-parts").count() == 0 and page.locator("#colorbar .cb-grad").count() == 1
    page.evaluate("window.cuprum.viewer.fit()")
    shot(page, "cuprum_groups_current.png")
    nav(page, "Voltage")
    assert chosen(page).startswith("potential:") and maps(page) == (1, 0) and "mV" in page.inner_text("#colorbar")
    nav(page, "Switching")
    assert chosen(page).startswith("hotloop:") and maps(page) == (0, 1) and page.inner_text("#colorbar") == ""
    assert page.evaluate("window.cuprum.viewer.gOverlay.style.opacity") == "1"
    for view in ("Assembly", "overview"):                                              # nothing stale stays
        nav(page, "Thermal")
        assert maps(page) == (1, 0)
        nav(page, view)
        assert maps(page) == (0, 0), view


@need_boards
def test_view_and_map_across_tabs(page, app, tmp_path, monkeypatch):
    base = app[0]
    run_tab(page, base)
    nav(page, "Thermal")
    other = page.locator("#map-select option").all_inner_texts()[2]
    page.select_option("#map-select", label=other)
    value = chosen(page)
    for name in ("Environment", "Nets", "Currents", "Parts"):
        tab(page, name)
        assert maps(page) == (0, 0), name
        tab(page, "Run")
        page.wait_for_selector("#group-view")
        assert pressed(page) == ["Thermal"] and chosen(page) == value and maps(page) == (1, 0)
    page.select_option("#map-select", label="No map")
    tab(page, "Parts")
    tab(page, "Run")
    page.wait_for_selector("#group-view")
    assert chosen(page) == "" and maps(page) == (0, 0)
    nav(page, "Current")
    nav(page, "Thermal")                                                               # entering again: the default map
    assert chosen(page) == "temperature:full load:F.Cu" and maps(page) == (1, 0)
    # leaving the tab before the panel is built: the late answer draws nothing
    held = []
    tab(page, "Parts")
    page.route("**/api/checks", lambda r: held.append(r))
    tab(page, "Run")
    page.wait_for_timeout(200)
    tab(page, "Environment")
    for r in held:
        r.continue_()
    page.unroute("**/api/checks")
    page.wait_for_timeout(500)
    assert held and maps(page) == (0, 0) and page.locator("#view-nav").count() == 0
    tab(page, "Run")
    page.wait_for_selector("#group-view")
    # another project starts at its overview, without the map
    monkeypatch.setenv("HOME", str(tmp_path))                                          # the list of recents of this test
    page.evaluate("""async () => { const r = await fetch('/api/open', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: document.querySelector('#project-name').title }) });
        await window.cuprum.picker.onOpened(await r.json()); }""")
    assert maps(page) == (0, 0)
    tab(page, "Run")
    page.wait_for_selector("#counts")
    assert pressed(page) == ["overview"] and maps(page) == (0, 0)


@need_boards
def test_thermal_parts_table(page, app):
    base, _folder, results = app
    run_tab(page, base)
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
    page.locator("#thermal-parts tr[data-ref='Q1']").click()
    outline = lambda: page.locator("#viewer .fp-hl-rect").evaluate_all("l => l.map(n => n.dataset.ref)")
    assert outline() == ["Q1"] and page.locator("#thermal-parts tr.sel").get_attribute("data-ref") == "Q1"
    inside = """() => { const box = document.querySelector('#viewer svg').getBoundingClientRect(),
        r = document.querySelector('#viewer .fp-hl-rect').getBoundingClientRect();
        return r.left >= box.left && r.right <= box.right && r.top >= box.top && r.bottom <= box.bottom && r.height > box.height / 4; }"""
    assert page.evaluate(inside)
    page.locator("#thermal-parts tr[data-ref='D10']").click()
    assert outline() == ["D10"] and page.locator("#thermal-parts tr.sel").count() == 1 and page.evaluate(inside)
    assert maps(page) == (1, 0)
    page.locator("#thermal-parts").scroll_into_view_if_needed()
    shot(page, "cuprum_groups_thermal_parts.png")


@need_boards
def test_nothing_overflows_the_panel(page, app):
    run_tab(page, app[0])
    for view in VIEWS:
        nav(page, view)
        assert fits(page), view


@need_boards
def test_run_from_a_group_view(page, app):
    run_tab(page, app[0])
    nav(page, "Thermal")
    page.click("#run-btn")
    page.wait_for_selector("#check-rows .spin", timeout=20000)
    assert pressed(page) == ["overview"] and maps(page) == (0, 0) and page.locator("#run-btn").is_disabled()
    assert page.locator("#view-nav button[data-view='Thermal']").is_disabled() and page.locator("#group-view").count() == 0
    tab(page, "Parts")                                                                 # the run goes on while another tab is open
    tab(page, "Run")
    page.wait_for_selector("#group-view[data-group='Thermal']", timeout=300000)
    assert pressed(page) == ["Thermal"] and maps(page) == (1, 0) and page.locator("#run-btn").is_enabled()


@need_boards
def test_report_groups(page, app):
    base, _folder, _results = app
    run_tab(page, base)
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
    page.locator("#thermal-parts tr[data-ref='Q1']").click()
    assert page.locator("#r-board .fp-hl-rect").evaluate_all("l => l.map(n => n.dataset.ref)") == ["Q1"]
    shot(page, "cuprum_groups_report_thermal.png")
    block("Thermal").locator(":scope > summary").click()
    assert not page.locator("#thermal-parts").is_visible() and page.locator("#r-board [data-overlay='results']").count() == 0
    block("Thermal").locator(":scope > summary").click()
    assert page.locator("#thermal-parts").is_visible() and page.locator("#r-board [data-overlay='results']").count() == 0
    page.set_viewport_size({"width": 440, "height": 900})
    page.click("#r-expand")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.evaluate("[...document.querySelectorAll('#r-main *')].every(n => n.closest('pre') || n.getBoundingClientRect().right <= innerWidth + 1)")
