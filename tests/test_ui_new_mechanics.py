"""Headless browser check of the Mechanics tab of Setup: [enclosure], [mounting], heatsink areas and part heights (#85)."""
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import copy_into  # noqa: E402
from test_ui_new_setup import browser, field, open_page, save, saved, serve, source, tab  # noqa: E402,F401

SEED = """\
[mounting]
head_mm = 6
proposed = ["head_mm"]
"""


@pytest.fixture(scope="module")
def app(browser, tmp_path_factory):  # noqa: F811
    home = tmp_path_factory.mktemp("mechanics")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = copy_into(home, "creepage")
    (folder / "cuprum.toml").write_text(SEED, encoding="utf-8")
    srv, base = serve(folder, 9185)
    pg = open_page(browser, base, "/")
    pg.wait_for_selector("#add-source")
    tab(pg, "Mechanics")
    pg.wait_for_selector("#zone-add")
    yield pg, folder / "cuprum.toml"
    pg.context.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def test_a_zone_and_the_screws_are_saved(app):
    page, toml = app
    assert source(page, "mounting.head_mm") == "proposed"
    page.fill("#zone-name", "lid")
    page.click("#zone-add")
    field(page, "enclosure.lid.max_height_mm").fill("12")
    page.locator("[data-path='enclosure.lid.area'] input").fill("0, 0, 40, 30")
    page.locator("[data-path='enclosure.lid.area'] input").press("Tab")
    field(page, "mounting.head_mm").fill("7")
    save(page)
    data = saved(toml)
    assert data["enclosure"] == {"lid": {"side": "front", "max_height_mm": 12, "area": [0, 0, 40, 30]}}
    assert data["mounting"] == {"head_mm": 7}
