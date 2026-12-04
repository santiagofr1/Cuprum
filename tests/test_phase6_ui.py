"""Phase 6 in the browser: new checks in the Run tab, the hot loop overlay, new/fixed tags and the HTML report."""
import shutil
import threading

import pytest

from phase5_common import BOARDS, SHOTS, TOML5, need_boards

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum.project import find_project
    from cuprum.server import BoardStore, make_server
    folder = tmp_path_factory.mktemp("ui6") / "Potencia"
    shutil.copytree(BOARDS / "Potencia", folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    (folder / "cuprum.toml").write_text(TOML5)
    store = BoardStore(find_project(folder))
    store.load()
    srv = make_server(store, 8886)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", folder, store
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def browser_ctx(app):
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1500, "height": 900}, accept_downloads=True)
        yield ctx
        browser.close()


@pytest.fixture(scope="module")
def page(app, browser_ctx):
    pg = browser_ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    pg.errors = errors
    pg.goto(app[0])
    pg.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=90000)
    return pg


def run(page):
    page.locator("#tabs button", has_text="Run").click()
    page.click("#view-nav button[data-view='overview']")
    page.wait_for_selector("#run-btn:not([disabled])")
    page.click("#run-btn")
    page.wait_for_selector("#counts", timeout=300000)


@need_boards
def test_run_shows_new_checks_and_hot_loop(page, app):
    run(page)
    for cid in ("switching.hotloop", "switching.proximity", "emc.returnpath", "emc.decoupling", "emc.kicad_happy", "assembly.fiducials",
                "assembly.testpoints", "assembly.courtyards", "assembly.polarity", "circuit.spice", "circuit.sims", "history.changes"):
        assert page.locator(f".check-row[data-check='{cid}']").count() == 1, cid
    assert page.locator("#report-open").count() == 1 and page.locator("#report-save").count() == 1
    assert "no earlier run" in page.locator(".check-row[data-check='history.changes'] .check-sum").inner_text()
    page.click("#view-nav button[data-view='Switching']")
    opt = next(o for o in page.locator("#map-select option").all_inner_texts() if o.startswith("Hot loop"))
    page.select_option("#map-select", label=opt)
    assert page.locator("#viewer [data-overlay='results'] polyline").count() == 1
    assert page.locator("#colorbar").inner_text() == ""
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "cuprum_f6_results.png"))
    assert not page.errors, page.errors


@need_boards
def test_second_run_marks_new_and_fixed(page, app):
    _url, folder, store = app
    st = store.state
    smd = next(n.name for n in st.inferred.nets.values() if n.kind.value == "signal" and not n.name.startswith("unconnected") and
               all(p["drill"] == 0 and p["ref"][0] in "RCUQD" for p in st.facts["pads"] if p["net"] == n.name) and
               any(p["net"] == n.name for p in st.facts["pads"]))
    (folder / "cuprum.toml").write_text(TOML5 + f'\n[nets."+5VA"]\nkind = "signal"\n\n[nets."{smd}"]\nkind = "power"\n')
    page.wait_for_timeout(1200)
    run(page)
    summary = page.locator(".check-row[data-check='history.changes'] .check-sum").inner_text()
    assert " new problems, " in summary and not summary.startswith("0 new")      # the SMD-only net is a new power net
    page.click("#view-nav button[data-view='Assembly']")
    assert page.locator("#findings .newtag").count() >= 1
    page.click("#view-nav button[data-view='History']")
    page.locator("#findings details.fixed-list summary").click()
    assert "+5VA has no test point" in page.locator("#findings details.fixed-list").inner_text()
    assert not page.errors, page.errors


@need_boards
def test_report_page(page, app, browser_ctx):
    base = app[0]
    with browser_ctx.expect_page() as popup:
        page.click("#report-open")
    rep = popup.value
    requests, errors = [], []
    rep.on("request", lambda r: requests.append(r.url))
    rep.on("pageerror", lambda e: errors.append(str(e)))
    rep.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    rep.set_viewport_size({"width": 1500, "height": 950})
    rep.reload()
    rep.wait_for_selector("#report .check-block", timeout=60000)
    assert rep.url == f"{base}/api/report"
    assert rep.locator(".check-block, .nr-row").count() >= 20 and rep.locator("#r-board svg").count() == 1
    assert rep.locator("table.inputs").count() >= 4 and rep.locator(".check-block[open]").count() == 0
    rep.wait_for_timeout(300)
    rep.screenshot(path=str(SHOTS / "cuprum_report_opened.png"))
    assert rep.locator("#r-head .tag").count() >= 2                    # inputs by source
    # click-to-zoom and the map selector of the report
    rep.locator("#check-emc\\.returnpath > summary").click()
    rep.locator("#check-emc\\.returnpath .finding").first.click()
    assert rep.locator("#r-board circle.mark").count() == 1
    rep.locator("#check-emc\\.returnpath > summary").click()
    rep.locator("#check-switching\\.hotloop > summary").click()
    assert rep.locator("#r-board [data-overlay='results'] polyline").count() == 1
    rep.select_option("#check-switching\\.hotloop .map-select", index=0)
    assert rep.locator("#r-board [data-overlay='results']").count() == 0
    rep.select_option("#check-switching\\.hotloop .map-select", index=1)
    assert rep.locator("#r-board [data-overlay='results'] polyline").count() == 1
    rep.locator("#check-switching\\.hotloop").evaluate("n => n.scrollIntoView({ block: 'center' })")
    rep.wait_for_timeout(300)
    rep.screenshot(path=str(SHOTS / "cuprum_report_map.png"))
    rep.screenshot(path=str(SHOTS / "cuprum_f6_report_full.png"), full_page=True)
    rep.emulate_media(media="print")
    assert not rep.locator("#r-board").is_visible() and rep.locator("figure.static").first.is_visible()
    rep.emulate_media(media="screen")
    assert [u for u in requests if not u.startswith(base) and not u.startswith("data:")] == []
    assert not errors, errors
    rep.close()
    with page.expect_download() as dl:
        page.click("#report-save")
    assert dl.value.suggested_filename == "Potencia-cuprum-report.html"
