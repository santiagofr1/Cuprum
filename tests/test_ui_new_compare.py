"""Headless browser check of the Compare step (#77) and of the split view (#95) of the new interface, on Load: two quick runs
with settings changed between them, and two runs with maps for the shared colour scale."""
import threading
from urllib.parse import parse_qs, urlparse

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import SHOTS, TOML5, copy_load  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402

pytestmark = pytest.mark.slow

LIST = "#compared .finding"
# more current and thinner copper in F.Cu, and a net declared at a much higher voltage: its clearances fail
CHANGED = (TOML5.replace("14.5", "25").replace("-7.25", "-12.5").replace("amps = 7.25", "amps = 12.5")
           .replace('[nets."/V_Load"]\nv_max = 60', '[nets."/V_Load"]\nv_max = 300')
           .replace('copper_um = { "F.Cu" = 70', 'copper_um = { "F.Cu" = 35'))
MAPPED = ["voltage.drop", "voltage.clearance", "thermal.map"]


def run(session, folder, toml, **kw):
    (folder / "cuprum.toml").write_text(toml, encoding="utf-8")
    session.reload()
    session.run(**kw).wait(600)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder, TOML5)
    session = Session.open(find_project(folder))
    srv = make_server(session, 9100)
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
        page.on("console", lambda m: page.errors.append(m.text) if m.type in ("error", "warning") else None)
        SHOTS.mkdir(parents=True, exist_ok=True)
        yield page, session, folder, base
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def load(page, base):
    page.goto(base + "/new")
    page.wait_for_function("window.cuprum && window.cuprum.viewer.board", timeout=90000)


def step(page, name):
    page.locator(".work > nav button", has_text=name).click()


def states(page):
    return page.locator(LIST).evaluate_all("l => l.map(n => n.dataset.state)")


def look(page, viewer):
    """(scale in px/mm, centre x, centre y, flipped) of one view."""
    return page.locator(f"#{viewer}").evaluate("""v => {
        const [x, y, w, h] = v.querySelector('svg').getAttribute('viewBox').split(' ').map(Number);
        return [v.clientWidth / w, x + w / 2, y + h / 2, !!v.querySelector('svg > g').getAttribute('transform')];
    }""")


def together(page):
    a, b = look(page, "viewer"), look(page, "viewer2")
    assert a == pytest.approx(b, rel=1e-3), (a, b)
    return a


def overflow(page):
    return max(page.evaluate(
        "() => [document.documentElement, document.querySelector('.body')].map(e => e.scrollWidth - e.clientWidth)"))


def scales(page):
    """The min and max each view asked its map with."""
    out = []
    for viewer in ("viewer", "viewer2"):
        href = page.locator(f"#{viewer} [data-overlay] image").get_attribute("href")
        out.append({k: v[0] for k, v in parse_qs(urlparse(href).query).items()})
    return out


def test_fewer_than_two_runs_say_what_to_do(app):
    page, session, folder, base = app
    load(page, base)
    step(page, "Compare")
    assert "there is none yet" in page.inner_text("#compare-empty")
    run(session, folder, TOML5, mode="quick")
    load(page, base)
    step(page, "Compare")
    assert "there is one" in page.inner_text("#compare-empty")
    assert page.locator("#run-before").count() == 0


def test_counts_filters_and_markers(app):
    page, session, folder, base = app
    run(session, folder, CHANGED, mode="quick")
    load(page, base)
    step(page, "Compare")
    page.wait_for_selector(LIST)
    found = session.comparison()
    counts = found["counts"]
    assert counts["new"] > 0 and counts["still"] > 0 and counts["fixed"] == 0
    for state in ("new", "fixed", "still"):
        assert page.inner_text(f"[data-filter='{state}']").split()[1] == str(counts[state])
        assert page.locator(f"[data-count='{state}'] b").inner_text() == str(counts[state])
    assert page.inner_text("[data-filter='all']").split()[1] == str(sum(counts.values())) == str(page.locator(LIST).count())
    assert "new problem" in page.inner_text("#change-text")
    assert page.locator("#compare-inspector tr[data-kind='clearance'] td.worse").count() == 1
    assert page.locator("#viewer [data-marker].cmp-new").count() > 0 and page.locator("#viewer [data-marker].cmp-still").count() > 0
    assert set(page.locator("#viewer [data-marker] .state").all_text_contents()) == {"new", "still"}
    fill = page.locator("#viewer [data-marker].cmp-new > :first-child").first.evaluate("n => getComputedStyle(n).fill")
    assert fill == "rgb(240, 149, 74)"

    page.click("[data-filter='new']")
    assert set(states(page)) == {"new"} and len(states(page)) == counts["new"]
    assert page.locator("#viewer [data-marker]:not(.cmp-new)").count() == 0
    page.click("[data-filter='fixed']")
    assert states(page) == [] and page.locator("#viewer [data-marker]").count() == 0
    page.click("[data-filter='all']")

    before = look(page, "viewer")[0]
    page.locator(LIST).first.click()
    assert "New: the run before did not have it." in page.inner_text("#compare-selected")
    assert look(page, "viewer")[0] > before
    page.screenshot(path=str(SHOTS / "compare.png"))

    # the other way round: what was new is fixed
    old, now = page.input_value("#run-before"), page.input_value("#run-after")
    page.select_option("#run-before", now)
    page.select_option("#run-after", old)
    page.wait_for_function("n => document.querySelector(\"[data-filter='fixed'] span\").textContent === n", arg=str(counts["new"]))
    assert states(page).count("fixed") == counts["new"] and "new" not in states(page)
    assert page.locator("#viewer [data-marker].cmp-fixed .tick").count() > 0
    assert page.locator(f"{LIST}[data-state='fixed'] .tag svg").count() == counts["new"]
    assert page.locator("#compare-inspector tr[data-kind='clearance'] td.better").count() == 1
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "compare_fixed.png"))
    page.select_option("#run-before", old)
    page.select_option("#run-after", now)
    page.wait_for_function("document.querySelector(\"[data-filter='fixed'] span\").textContent === '0'")


def test_split_views_move_together(app):
    page, _, _, _ = app
    page.click("#split-btn")
    page.wait_for_selector("#viewer2 svg .pads path")
    page.wait_for_timeout(300)
    start = together(page)
    for viewer in ("viewer", "viewer2"):
        box = page.locator(f"#{viewer}").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 3, box["y"] + box["height"] / 2)
        was = look(page, viewer)
        page.mouse.wheel(0, -300)
        page.wait_for_function("([v, s]) => { const e = document.getElementById(v); "
                               "return e.clientWidth / e.querySelector('svg').viewBox.baseVal.width > s; }", arg=[viewer, was[0]])
        assert together(page)[0] > was[0]
        moved = look(page, viewer)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 3, steps=4)
        page.mouse.up()
        assert together(page)[1:3] != pytest.approx(moved[1:3])
    assert together(page)[0] > start[0]
    page.click("#viewer ~ .tools button:has-text('Layers'), .tools button:has-text('Layers')")
    page.locator("#layer-panel label", has_text="View from below").click()
    assert together(page)[3] is True
    page.locator("#layer-panel label", has_text="View from below").click()
    assert together(page)[3] is False
    page.locator("#layer-panel label", has_text="F.Cu").click()
    assert page.locator("#viewer2 .cu[data-layer='F.Cu']").evaluate("g => g.style.display") == "none"
    page.locator("#layer-panel label", has_text="F.Cu").click()
    page.click(".tools button:has-text('Layers')")
    # the left view is the run before, without what is new; the right one is now, without what is fixed
    assert page.locator("#viewer [data-marker].cmp-new").count() == 0 and page.locator("#viewer2 [data-marker].cmp-new").count() > 0
    assert page.locator("#viewer2 [data-marker].cmp-fixed").count() == 0
    assert "Before" in page.locator(".pane-name").first.inner_text() and "Now" in page.locator(".pane-name").nth(1).inner_text()


def test_the_same_map_of_both_runs_shares_its_scale(app):
    page, session, folder, base = app
    for toml in (TOML5, CHANGED):
        run(session, folder, toml, selection=MAPPED)
    load(page, base)
    step(page, "Compare")
    page.wait_for_selector(LIST)
    assert page.locator("#compare-inspector tr[data-kind='drop']").count() > 0
    assert page.locator("#compare-inspector tr[data-kind='temperature'] td.worse").count() > 0
    page.click("#split-btn")
    page.wait_for_selector("#viewer2 [data-overlay='compare'] image", state="attached")
    assert page.input_value("#compare-map").startswith("potential:")
    a, b = scales(page)
    assert a == b and float(a["min"]) < float(a["max"])
    assert "share one colour scale" in page.inner_text("#colorbar") and page.locator("#colorbar .grad").count() == 1
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(SHOTS / "compare_split.png"))
    step(page, "Setup")                                              # nothing of the comparison stays on the board
    assert page.locator("#viewer2, #viewer [data-overlay], #viewer [data-marker]").count() == 0


def test_review_split_view(app):
    page, _, _, _ = app
    step(page, "Review")
    page.locator(".review-list #groups button[data-group='Voltage']").click()
    page.click("#split-btn")
    page.wait_for_selector("#viewer2 [data-overlay='results'] image", state="attached")
    first, second = page.input_value("#map-select"), page.input_value("#map-select-2")
    assert first != second and second.split(":")[0] == "potential"
    a, b = scales(page)
    assert a == b and a and "share one colour scale" in page.inner_text("#colorbar")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)
    together(page)
    page.screenshot(path=str(SHOTS / "review_split.png"))
    other = page.locator("#map-select-2 option[value^='temperature:']").first.get_attribute("value")
    page.select_option("#map-select-2", other)
    assert "each view has its own" in page.inner_text("#colorbar") and page.locator("#colorbar .grad").count() == 2
    assert page.locator("#viewer [data-overlay] image").get_attribute("href").startswith("data:image/png")

    page.set_viewport_size({"width": 1000, "height": 900})          # below 1200 px: one over the other
    one, two = page.locator("#viewer").bounding_box(), page.locator("#viewer2").bounding_box()
    assert two["y"] >= one["y"] + one["height"] - 1 and two["x"] == pytest.approx(one["x"], abs=3)
    page.set_viewport_size({"width": 800, "height": 900})
    assert overflow(page) <= 0
    page.screenshot(path=str(SHOTS / "review_split_narrow.png"), full_page=True)
    step(page, "Compare")
    page.wait_for_selector(LIST)
    assert overflow(page) <= 0
    for viewer in ("viewer", "viewer2"):                             # still split: both maps are back
        page.wait_for_selector(f"#{viewer} [data-overlay='compare'] image", state="attached")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)
    page.screenshot(path=str(SHOTS / "compare_narrow.png"), full_page=True)
    page.set_viewport_size({"width": 1600, "height": 950})


def test_no_console_errors(app):
    assert not app[0].errors, app[0].errors
