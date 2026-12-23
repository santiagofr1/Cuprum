"""Phase 6 in the browser: new checks in Review, the hot loop overlay, new/fixed tags and the HTML report."""
import threading

import pytest

from phase5_common import SHOTS, copy_load, TOML5
from server_common import login
from ui_new_common import group, ready, run  # noqa: E402

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum.project import find_project
    from cuprum.api.http import make_server
    from cuprum.session import Session
    folder = tmp_path_factory.mktemp("ui6") / "Load"
    copy_load(folder)
    (folder / "cuprum.toml").write_text(TOML5)
    store = Session.open(find_project(folder))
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
    pg.goto(login(app[0]))
    ready(pg)
    return pg


def note(page, check_id):
    """The line under the title of a check, in the view of its group."""
    return page.locator(f"#group-view .check[data-check='{check_id}'] .small").first.inner_text()


def test_run_shows_new_checks_and_hot_loop(page, app):
    group(page, "History")
    run(page)
    page.click("#checks-btn")
    for cid in ("switching.hotloop", "switching.proximity", "emc.returnpath", "emc.decoupling", "emc.kicad_happy", "assembly.fiducials",
                "assembly.testpoints", "assembly.courtyards", "assembly.polarity", "circuit.spice", "circuit.sims", "history.changes"):
        assert page.locator(f"#check-picker .check[data-check='{cid}']").count() == 1, cid
    page.keyboard.press("Escape")
    assert page.locator("#report-open").count() == 1 and page.locator("#report-save").count() == 1
    assert "no earlier run" in note(page, "history.changes")
    group(page, "Switching")
    opt = next(o for o in page.locator("#map-select option").all_inner_texts() if o.startswith("Hot loop"))
    page.select_option("#map-select", label=opt)
    assert page.locator("#viewer [data-overlay='results'] polyline").count() == 1
    assert page.locator("#colorbar").inner_text() == ""
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "cuprum_f6_results.png"))
    assert not page.errors, page.errors


def test_second_run_marks_new_and_fixed(page, app):
    _url, folder, store = app
    st = store.state
    smd = next(n.name for n in st.inferred.nets.values() if n.kind.value == "signal" and not n.name.startswith("unconnected") and
               all(p["drill"] == 0 and p["ref"][0] in "RCUQD" for p in st.facts["pads"] if p["net"] == n.name) and
               any(p["net"] == n.name for p in st.facts["pads"]))
    (folder / "cuprum.toml").write_text(TOML5 + f'\n[nets."+5VA"]\nkind = "signal"\n\n[nets."{smd}"]\nkind = "power"\n')
    page.wait_for_timeout(1200)
    group(page, "History")
    run(page)
    summary = note(page, "history.changes")
    assert " new problems, " in summary and not summary.startswith("0 new")      # the SMD-only net is a new power net
    group(page, "Assembly")
    assert page.locator("#findings .tag.new").count() >= 1
    group(page, "History")
    page.locator("#group-view details.fixed-list summary").click()
    assert "+5VA has no test point" in page.locator("#group-view details.fixed-list").inner_text()
    assert not page.errors, page.errors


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
    assert rep.locator(".check-block, .nr-row").count() >= 20 and rep.locator("#r-board svg:has(g.pads)").count() == 1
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
    assert dl.value.suggested_filename == "Load-cuprum-report.html"
