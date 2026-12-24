"""Headless browser check of the calibration fields and the measured temperatures of Setup, tab Environment (#52)."""
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import copy_into  # noqa: E402
from test_ui_new_setup import browser, field, open_page, save, saved, serve, tab  # noqa: E402,F401


@pytest.fixture(scope="module")
def app(browser, tmp_path_factory):  # noqa: F811
    home = tmp_path_factory.mktemp("measurements")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = copy_into(home, "heat")
    srv, base = serve(folder, 9240)
    pg = open_page(browser, base, "/")
    tab(pg, "Environment")
    pg.wait_for_selector("input[aria-label='Name of the measurement']")
    yield pg, folder / "cuprum.toml"
    pg.context.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def test_a_measurement_and_a_factor_are_added_saved_and_removed(app):
    page, toml = app
    page.fill("input[aria-label='Name of the measurement']", "TP1")
    page.get_by_role("button", name="Add measurement").click()
    field(page, "measurements.TP1.temp_c").fill("48.5")
    field(page, "measurements.TP1.x").fill("30")
    field(page, "measurements.TP1.y").fill("30")
    field(page, "measurements.TP1.layer").fill("F.Cu")
    field(page, "measurements.TP1.source").fill("thermocouple")
    field(page, "environment.convection_factor").fill("1.2")
    save(page)
    data = saved(toml)
    assert data["measurements"] == {"TP1": {"temp_c": 48.5, "x": 30, "y": 30, "layer": "F.Cu", "source": "thermocouple"}}
    assert data["environment"]["convection_factor"] == 1.2
    assert page.locator("#tab-body").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    page.get_by_role("button", name="Remove TP1").click()
    save(page)
    assert not saved(toml).get("measurements")
