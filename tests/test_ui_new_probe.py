"""Headless browser check of the probes (#92) and of the colour scales of the maps (#93) in the new interface, on Load:
one run of the voltage and temperature maps."""
import json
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

MAPPED = ["voltage.drop", "thermal.map"]
IMAGE = "#viewer [data-overlay='results'] image"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder, TOML5)
    session = Session.open(find_project(folder))
    session.run(selection=MAPPED).wait(600)
    srv = make_server(session, 9140)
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
        open_review(page, base)
        yield page, session, base
        browser.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def open_review(page, base):
    page.goto(base + "/new")
    page.wait_for_function("window.cuprum && window.cuprum.viewer.board", timeout=90000)
    page.locator(".work > nav button", has_text="Review").click()
    page.locator(".review-list #groups button[data-group='Voltage']").click()
    page.wait_for_selector(IMAGE, state="attached")


def asked(page, selector=IMAGE):
    """What the picture of a map was asked with; {} for the stored one."""
    href = page.locator(selector).get_attribute("href")
    return {} if href.startswith("data:") else {k: v[0] for k, v in parse_qs(urlparse(href).query).items()}


def field(page, name, bar=0):
    return page.locator(f"#colorbar [data-scale='{bar}'] [data-scale-{name}]")


def change(page, name, value, bar=0):
    f = field(page, name, bar)
    f.fill(value)
    f.press("Tab")


def pins(page):
    return page.locator("#viewer .pins .pin")


def read_all(page):
    """Every pin has its answer."""
    page.wait_for_function("!document.querySelector('#probe-inspector').textContent.includes('reading…')")


def click_on(page, net, index=0):
    """Click a pad of a net of the board, on screen."""
    pad = page.evaluate("""([net, i]) => {
        const v = window.cuprum.viewer;
        const code = v.board.nets.find(n => n.name === net).code;
        const p = v.board.pads.filter(p => p.net === code && p.layers.includes('F.Cu'))[i];
        v.zoomTo(p.x, p.y, 25);
        return p.id;
    }""", [net, index])
    box = page.locator(f"#viewer .pads path[data-id='{pad}']").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.15, box["y"] + box["height"] / 2)     # beside the hole, if it has one


def test_the_scale_of_a_map_is_chosen_kept_and_given_to_the_report(app):
    page, _, base = app
    assert asked(page) == {}
    def show_heat():                                 # a log scale needs a map with values above zero
        page.locator(".review-list #groups button[data-group='Thermal']").click()
        option = page.locator("#map-select option", has_text="heat map").first.get_attribute("value")
        page.select_option("#map-select", option)
        page.wait_for_selector(IMAGE, state="attached")
    show_heat()
    auto = page.locator("#colorbar .ends span").all_inner_texts()
    change(page, "max", "50")
    page.wait_for_function("s => !document.querySelector(s).getAttribute('href').startsWith('data:')", arg=IMAGE)
    assert asked(page)["max"] == "50" and page.locator("#colorbar .ends span").last.inner_text() == "50 °C"
    field(page, "palette").select_option("viridis")
    field(page, "kind").select_option("log")
    field(page, "hide").check()
    q = asked(page)
    assert (q["palette"], q["scale"], q["outside"], q["max"]) == ("viridis", "log", "hide", "50") and float(q["min"]) > 0
    label = page.locator("#colorbar .label").inner_text()
    assert "log scale" in label and "viridis" in label and "out of range hidden" in label
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(SHOTS / "scale_log.png"))

    link = page.locator("#report-open").get_attribute("href")
    given = json.loads(parse_qs(urlparse(link).query)["scales"][0])
    (map_id, look), = given.items()
    assert map_id == page.input_value("#map-select") and look["palette"] == "viridis" and look["max"] == 50
    report = page.context.request.get(base + link)
    assert report.status == 200 and "out of range hidden" in report.text()

    open_review(page, base)                                     # the choice is still there
    show_heat()
    assert field(page, "max").input_value() == "50" and asked(page)["palette"] == "viridis"

    field(page, "kind").select_option("lin")
    change(page, "min", "90")
    assert "minimum must be below" in page.inner_text("#colorbar .problem")
    field(page, "reset").click()
    assert asked(page) == {} and page.locator("#colorbar .ends span").all_inner_texts() == auto
    assert page.locator("#report-open").get_attribute("href") == "/api/report"


def test_the_split_views_share_the_choice(app):
    page, _, _ = app
    page.locator(".review-list #groups button[data-group='Voltage']").click()
    page.wait_for_selector(IMAGE, state="attached")
    field(page, "palette").select_option("cividis")
    page.click("#split-btn")
    page.wait_for_selector("#viewer2 [data-overlay='results'] image", state="attached")
    assert "share one colour scale" in page.inner_text("#colorbar") and page.locator("#colorbar .grad").count() == 1
    one, two = asked(page), asked(page, "#viewer2 [data-overlay='results'] image")
    assert one == two and one["palette"] == "cividis"
    field(page, "palette").select_option("inferno")
    assert asked(page, "#viewer2 [data-overlay='results'] image")["palette"] == "inferno"
    heat = page.locator("#map-select-2 option[value^='temperature:']").first.get_attribute("value")
    page.select_option("#map-select-2", heat)
    assert page.locator("#colorbar .controls").count() == 2 and asked(page, "#viewer2 [data-overlay='results'] image") == {}
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(SHOTS / "scale_split.png"))
    field(page, "reset").click()
    page.click("#split-btn")


def test_probes(app):
    page, _, _ = app
    page.keyboard.press("p")
    assert page.locator("#probe-btn").get_attribute("aria-pressed") == "true"
    assert "Click the board" in page.inner_text("#probe-inspector")
    net = page.input_value("#map-select")
    name = page.evaluate("""id => window.cuprum.viewer.board.nets.map(n => n.name)""", net)
    assert "/V_Load" in name
    click_on(page, "/V_Load", 0)
    click_on(page, "/V_Load", 1)
    page.wait_for_selector("#probe-inspector [data-quantity='potential'] tr[data-pin='2']")
    read_all(page)
    assert pins(page).count() == 2 and pins(page).locator("text").all_text_contents() == ["1", "2"]
    assert page.locator("#probe-inspector li .net").all_inner_texts() == ["/V_Load", "/V_Load"]
    volts = page.locator("#probe-inspector [data-quantity='potential']")
    values = volts.locator("td.value").all_inner_texts()
    deltas = volts.locator("td.delta").all_inner_texts()
    assert all(v.endswith("mV") for v in values) and deltas[0] == "–"
    one, two = (float(v.split()[0]) for v in values)
    assert float(deltas[1].split()[0]) == pytest.approx(two - one, abs=0.02)
    assert page.locator("#probe-inspector [data-quantity='temperature'] td.value").first.inner_text().endswith("°C")
    assert "Current density" in page.inner_text("#probe-missing")
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(SHOTS / "probes.png"))

    page.keyboard.press("Escape")                                # leaves the tool, the pins stay
    assert page.locator("#probe-btn").get_attribute("aria-pressed") == "false" and pins(page).count() == 2
    click_on(page, "/V_Load", 2)
    assert pins(page).count() == 2

    page.click("#split-btn")                                     # both views carry the pins and take clicks
    page.wait_for_selector("#viewer2 .pins .pin")
    page.click("#split-btn")

    page.click("#probe-btn")
    page.locator("#probe-inspector button[aria-label='Remove probe 1']").click()
    assert pins(page).count() == 1 and page.locator("#probe-inspector td.delta").first.inner_text() == "–"
    page.click("#probe-clear")
    assert pins(page).count() == 0
    click_on(page, "/V_Load", 0)
    assert pins(page).count() == 1
    page.click(".tools button:has-text('Resistance')")            # another tool takes the clicks
    assert page.locator("#probe-btn").get_attribute("aria-pressed") == "false"
    page.click("#probe-btn")                                     # and gives them back
    assert page.locator(".res-panel").count() == 0
    page.locator(".work > nav button", has_text="Setup").click()
    assert pins(page).count() == 0


def test_no_console_errors(app):
    assert not app[0].errors, app[0].errors
