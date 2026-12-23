"""The collapsible HTML report (#10, #78): the single-file build of the interface's components, opened from file:// and driven
with real mouse and keyboard input on a made-up run; the rebuild of a stale report; the PDF."""
import json
import sys
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from boards_common import put_run
from phase5_common import TOML5, copy_load

from cuprum import report

sync_api = pytest.importorskip("playwright.sync_api")

PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="
BOARD = {"bbox": [0, 0, 40, 30], "outline": "M0 0L40 0L40 30L0 30Z", "layers": [{"name": "F.Cu"}, {"name": "B.Cu"}], "copper": {},
         "pads": [], "vias": [], "footprints": [], "nets": []}
CONFIG = {"environment": {"ambient_c": {"value": 30, "source": "declared", "why": "cuprum.toml " + "long" * 40}},
          "stackup": [{"layer": "F.Cu", "copper_um": {"value": 35, "source": "default", "why": "assumed"}}],
          "nets": [], "regulators": [], "parts": [], "currents": []}


def heat(i, title):
    return {"id": i, "title": title, "kind": "image", "layer": "B.Cu", "case": "", "png_base64": PIXEL, "bbox": [5, 5, 20, 20],
            "colorbar": {"min": 0, "max": 1, "unit": "A", "label": title, "stops": [[0, "#000"], [1, "#fff"]]}}


def row(cid, group, status, summary="", findings=(), overlays=(), data=None):
    return {"id": cid, "group": group, "title": cid.split(".")[1], "needs": [], "status": status, "summary": summary, "elapsed_s": 0,
            "findings": [{"severity": s, "message": m, "where": {"x": 10, "y": 10}, "provenance": []} for s, m in findings],
            "overlays": list(overlays), "data": data or {}}


def results():
    many = [("warning", f"warning {i}") for i in range(20)] + [("error", f"error {i}") for i in range(5)]
    loop = {"id": "loop", "title": "Hot loop", "kind": "svg", "layer": "", "case": "U1", "points": [[1, 1], [9, 1], [9, 9]],
            "svg": '<polyline points="1,1 9,1 9,9" fill="none" stroke="#fa0"/>', "bbox": [1, 1, 9, 9]}
    checks = [row("integrity.drc", "Integrity", "fail", "25 problems", many),
              row("current.density", "Current", "pass", "fine", overlays=[heat("d1", "Density"), heat("d2", "Potential")]),
              row("thermal.map", "Thermal", "notrun", "Not selected"),
              row("switching.hotloop", "Switching", "warn", "one loop", [("warning", "loop is large")], [loop]),
              row("emc.nothing", "EMC", "info", "nothing to say"),
              row("circuit.spice", "Circuit", "skipped", "ngspice is not installed"),
              row("circuit.sims", "Circuit", "pass", "1 simulation", data={"sims": [{"name": "a.py", "status": "ok", "exit": 0, "output": "x" * 900}]})]
    counts = {s: sum(r["status"] == s for r in checks) for s in ("pass", "warn", "fail", "info", "skipped", "notrun")}
    return {"id": "made", "project": "Made", "started": "2026-01-01T00:00:00", "elapsed_s": 1, "counts": counts, "checks": checks}


@pytest.fixture(scope="module")
def url(tmp_path_factory):
    path = tmp_path_factory.mktemp("report") / "report.html"
    path.write_text(report.build("Made", results(), BOARD, CONFIG, commit="test"), encoding="utf-8")
    return path.as_uri()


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
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    asked = []
    pg.on("request", lambda r: asked.append(r.url))
    yield pg
    ctx.close()
    assert not errors, errors
    assert not [u for u in asked if not u.startswith(("file:", "data:", "about:"))], asked      # it loads nothing


def block(page, cid):
    return page.locator(f"[id='check-{cid}']")


def head(page, cid):
    return block(page, cid).locator(":scope > summary")


def is_open(locator):
    return locator.evaluate("n => n.open")


def open_ids(page):
    return page.evaluate("[...document.querySelectorAll('#r-main details[open]')].map(d => d.id || d.className)")


def selected(page):
    return page.evaluate("[...document.querySelectorAll('.map-select')].map(s => s.value).filter(Boolean)")


def overlays(page):
    return page.locator("#r-board [data-overlay='results']").count()


def settle(page):
    page.evaluate("new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)))")       # toggle events are queued


def in_view(locator):
    return locator.evaluate("n => { const r = n.getBoundingClientRect(); return r.top >= -1 && r.top < innerHeight }")


def test_opens_collapsed(page, url):
    page.goto(url)
    assert open_ids(page) == ["group-block"] * 5
    assert page.locator("#r-main h2").all_inner_texts() == ["Checks that ran (5)"]
    assert page.locator(".check-block").count() == 5 and page.locator(".sum-table").count() == 0
    assert page.locator(".group-block > summary .gname").all_inner_texts() == ["Integrity", "Current", "Switching", "EMC", "Circuit"]
    assert page.locator(".group-block > summary").last.locator(".badge").all_inner_texts() == ["1 pass"]
    text = head(page, "integrity.drc").inner_text()
    assert "drc" in text and "fail" in text and "25 findings" in text and "25 problems" in text
    assert "1 finding" in head(page, "switching.hotloop").inner_text()
    assert not block(page, "integrity.drc").locator(".finding").first.is_visible()
    # the checks that did not run live in their own closed section only
    nr = page.locator("#r-notrun")
    assert nr.locator(":scope > summary").inner_text() == "Not run (2)" and not is_open(nr) and not block(page, "thermal.map").is_visible()
    nr.locator(":scope > summary").click()
    assert nr.locator(".nr-row").count() == 2 and page.locator(".group-block .nr-row").count() == 0
    assert block(page, "thermal.map").inner_text().split("\n")[:1] == ["Thermal · map"]
    assert "not run" in block(page, "thermal.map").inner_text() and "Not selected" in block(page, "thermal.map").inner_text()
    assert "skipped" in block(page, "circuit.spice").inner_text() and "ngspice is not installed" in block(page, "circuit.spice").inner_text()
    # a check with nothing to show says so
    head(page, "emc.nothing").click()
    assert block(page, "emc.nothing").locator(".cbody").inner_text() == "No findings."
    # inputs: closed, one closed block per group
    inputs = page.locator("#r-inputs")
    assert not is_open(inputs)
    inputs.locator(":scope > summary").click()
    assert [" ".join(t.split()) for t in inputs.locator(".input-group > summary").all_inner_texts()] == ["Environment 1 value", "Stackup 1 value"]
    assert not inputs.locator("table").first.is_visible()
    inputs.locator(".input-group > summary").first.click()
    assert inputs.locator("table").first.is_visible() and not inputs.locator("table").last.is_visible()
    # affordance
    s = head(page, "emc.nothing")
    assert s.evaluate("n => [getComputedStyle(n).cursor, getComputedStyle(n, '::before').borderRightWidth]") == ["pointer", "2px"]
    closed, opened = (head(page, c).evaluate("n => getComputedStyle(n, '::before').transform") for c in ("integrity.drc", "emc.nothing"))
    assert closed != opened


def test_expand_collapse_and_filters(page, url):
    page.goto(url)
    page.click("#r-expand")
    assert page.evaluate("[...document.querySelectorAll('#r-main details')].every(d => d.open)")
    settle(page)
    assert selected(page) == [] and overlays(page) == 0 and page.evaluate("location.hash") == ""
    page.click("#r-collapse")
    assert open_ids(page) == []
    page.click("#r-expand")
    assert page.locator("#r-head button[data-filter]").evaluate_all("l => l.map(b => b.dataset.filter)") == ["fail", "warn", "pass", "info"]
    warn = page.locator("button.badge[data-filter='warn']")
    warn.click()
    assert warn.get_attribute("aria-pressed") == "false" and float(warn.evaluate("n => getComputedStyle(n).opacity")) < 1
    assert not block(page, "switching.hotloop").is_visible()
    assert not page.locator(".group-block", has_text="Switching").is_visible() and block(page, "integrity.drc").is_visible()
    page.locator("button.badge[data-filter='pass']").click()
    assert page.locator(".group-block:visible .gname").all_inner_texts() == ["Integrity", "EMC"]
    assert block(page, "thermal.map").is_visible()                                     # filters leave "Not run" alone
    warn.click()
    assert block(page, "switching.hotloop").is_visible() and not block(page, "current.density").is_visible()


def test_show_all_findings(page, url):
    page.goto(url)
    head(page, "integrity.drc").click()
    found = block(page, "integrity.drc").locator(".finding")
    assert found.count() == 25 and block(page, "integrity.drc").locator(".finding:visible").count() == 20
    assert found.first.locator(".msg").inner_text() == "error 0"                        # errors first
    button = block(page, "integrity.drc").locator("button.show-all")
    assert button.inner_text() == "Show all 25"
    button.click()
    assert block(page, "integrity.drc").locator(".finding:visible").count() == 25 and button.count() == 0
    found.last.click()
    assert page.locator("#r-board circle.mark").count() == 1


def test_maps_follow_the_open_check(page, url):
    page.goto(url)
    head(page, "current.density").click()
    assert selected(page) == ["d1"] and overlays(page) == 1 and page.evaluate("location.hash") == "#check-current.density"
    assert "Density" in block(page, "current.density").locator(".colorbar").inner_text()
    block(page, "current.density").locator(".map-select").select_option("d2")
    assert selected(page) == ["d2"] and "Potential" in block(page, "current.density").locator(".colorbar").inner_text()
    # keyboard on another summary: its map takes over
    head(page, "switching.hotloop").focus()
    page.keyboard.press("Enter")
    assert is_open(block(page, "switching.hotloop")) and selected(page) == ["loop"]
    assert page.locator("#r-board [data-overlay='results'] polyline").count() == 1
    assert block(page, "current.density").locator(".colorbar").inner_text() == ""
    # closing a check whose map is not shown changes nothing
    head(page, "current.density").click()
    settle(page)
    assert selected(page) == ["loop"] and overlays(page) == 1
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")                                                          # keyboard focus is visible
    head(page, "switching.hotloop").focus()
    assert head(page, "switching.hotloop").evaluate("n => getComputedStyle(n).outlineStyle") == "solid"
    page.keyboard.press("Space")
    settle(page)
    assert not is_open(block(page, "switching.hotloop")) and selected(page) == [] and overlays(page) == 0
    # the select still works after that, and Collapse all clears the map
    head(page, "current.density").click()
    block(page, "current.density").locator(".map-select").select_option("")
    assert overlays(page) == 0
    block(page, "current.density").locator(".map-select").select_option("d2")
    assert overlays(page) == 1
    page.click("#r-collapse")
    settle(page)
    assert selected(page) == [] and overlays(page) == 0


def test_deep_links(page, url):
    page.set_viewport_size({"width": 1500, "height": 300})
    page.goto(url + "#check-switching.hotloop")
    assert is_open(block(page, "switching.hotloop")) and in_view(head(page, "switching.hotloop")) and page.evaluate("scrollY") > 0
    page.click("#r-collapse")
    page.locator("button.badge[data-filter='fail']").click()
    page.evaluate("location.hash = '#check-integrity.drc'")
    page.wait_for_function("document.getElementById('check-integrity.drc').open")
    assert page.locator("button.badge[data-filter='fail']").get_attribute("aria-pressed") == "true"
    assert block(page, "integrity.drc").is_visible() and in_view(head(page, "integrity.drc"))
    page.evaluate("location.hash = '#check-circuit.spice'")
    page.wait_for_function("document.getElementById('r-notrun').open")
    assert in_view(block(page, "circuit.spice"))
    # opening a check writes the hash without a new history entry
    n = page.evaluate("history.length")
    page.locator(".group-block > summary", has_text="EMC").click()                     # closed by "Collapse all"
    head(page, "emc.nothing").click()
    assert page.evaluate("[location.hash, history.length]") == ["#check-emc.nothing", n]
    page.goto("about:blank")
    page.goto(url + "#check-thermal.map")
    assert is_open(page.locator("#r-notrun")) and in_view(block(page, "thermal.map"))


def test_print(page, url):
    page.goto(url)
    page.locator("button.badge[data-filter='fail']").click()
    head(page, "emc.nothing").click()
    before = open_ids(page)
    # print media alone already shows the closed blocks
    page.emulate_media(media="print")
    assert not page.locator("#r-board").is_visible() and not page.locator("#r-toolbar").is_visible()
    assert page.locator("figure.static:visible").count() == 3
    assert block(page, "integrity.drc").locator(".finding:visible").count() == 25 and block(page, "thermal.map").is_visible()
    assert not page.locator("button.show-all").is_visible() and page.locator("#r-inputs table").first.is_visible()
    page.emulate_media(media="screen")
    page.evaluate("dispatchEvent(new Event('beforeprint'))")
    assert page.evaluate("[...document.querySelectorAll('#r-main details')].every(d => d.open)")
    page.evaluate("dispatchEvent(new Event('afterprint'))")
    settle(page)
    assert open_ids(page) == before and not block(page, "integrity.drc").is_visible()
    # a real print fires both events and leaves the page as it was
    page.evaluate("window.seen = []; for (const e of ['beforeprint', 'afterprint']) addEventListener(e, () => window.seen.push(e))")
    assert page.pdf()[:4] == b"%PDF"
    assert page.evaluate("window.seen")[:2] == ["beforeprint", "afterprint"]
    settle(page)
    assert open_ids(page) == before


@pytest.mark.parametrize("width", [1500, 800, 420])
def test_nothing_overflows(page, url, width):
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(url)
    page.click("#r-expand")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.body.scrollWidth <= document.body.clientWidth")
    assert page.evaluate("[...document.querySelectorAll('#r-main *')].every(n => n.closest('pre') || n.parentElement.closest('svg') || n.getBoundingClientRect().right <= innerWidth + 1)")


def test_stale_report_is_rebuilt(tmp_path, monkeypatch):
    from cuprum.project import find_project
    from cuprum.session import Session
    folder = tmp_path / "Load"
    copy_load(folder)
    (folder / "cuprum.toml").write_text(TOML5)
    out = put_run(find_project(folder), results())
    store = Session.open(find_project(folder))
    assert "Checks that ran" in store.report()
    path = out / "report.html"
    os.utime(out / "summary.json", (1, 1))
    now = time.time()
    path.write_text("OLD")
    os.utime(path, (now + 60, now + 60))
    assert store.report() == "OLD"
    names = ["report.py", "report_static.py", "report.html", "THIRD-PARTY-LICENSES.txt"]
    assert sorted(p.name for p in report.SOURCES) == sorted(names) and all(p.exists() for p in report.SOURCES)
    for i, name in enumerate(names):                       # each source in turn is the only file newer than the report
        copy = tmp_path / name
        copy.write_text("x")
        os.utime(copy, (now + 120, now + 120))
        monkeypatch.setattr(report, "SOURCES", [copy])
        assert report.stale(path, out / "summary.json"), name
    monkeypatch.undo()
    os.utime(path, (2, 2))                                 # newer than the results, older than the code
    assert "Checks that ran" in store.report() and path.stat().st_mtime > 1000


def test_what_if_and_hostile_text(page, tmp_path):
    made = results()
    made["what_if"] = {"copper_um": {"F.Cu": 70}, "dielectric_mm": {}, "changes": ["F.Cu 35 µm to 70 µm"]}
    hostile = "</script><!--<script>window.pwned=1</script> see https://example.invalid/x"
    made["checks"][0]["findings"][0]["message"] = hostile
    path = tmp_path / "what-if.html"
    path.write_text(report.build("<b>Made</b>", made, BOARD, CONFIG, commit="test"), encoding="utf-8")
    page.goto(path.as_uri())
    assert page.title() == "What-if · Cuprum report · <b>Made</b>"
    banner = page.locator(".what-if-banner").inner_text()
    assert "not of the board as it is" in banner and "F.Cu 35 µm to 70 µm" in banner
    page.click("#r-expand")
    assert page.locator(".finding .msg", has_text="window.pwned").inner_text() == hostile
    assert page.evaluate("window.pwned === undefined")
    assert "SIL OPEN FONT LICENSE" in page.locator("#licenses").text_content().upper()


def test_pdf(tmp_path):
    out = tmp_path / "r.pdf"
    text = report.build("Made", results(), BOARD, CONFIG, commit="test")
    with ThreadPoolExecutor() as other:  # the browser of the other tests holds this thread's event loop
        other.submit(report.write_pdf, text, out).result()
    assert out.read_bytes()[:4] == b"%PDF" and out.stat().st_size > 10000


def test_pdf_without_playwright_says_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    with pytest.raises(report.NoBrowser, match="pip install playwright"):
        report.write_pdf("<p></p>", tmp_path / "r.pdf")
    assert not (tmp_path / "r.pdf").exists()
