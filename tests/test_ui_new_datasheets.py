"""Headless browser check of Import from datasheets and the ratings of the Parts tab (#88). The extraction is made up."""
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import copy_into  # noqa: E402
from test_datasheets import MOSFET, extraction  # noqa: E402
from test_ui_new_setup import browser, field, open_page, save, saved, serve, source, tab  # noqa: E402,F401


@pytest.fixture(scope="module")
def app(browser, tmp_path_factory):  # noqa: F811
    home = tmp_path_factory.mktemp("datasheets")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = copy_into(home, "Load")
    (folder / "cuprum.toml").write_text("", encoding="utf-8")
    extraction(folder / "datasheets" / "extracted", "IXTK90N25L2", transistor=MOSFET)
    srv, base = serve(folder, 9190)
    pg = open_page(browser, base, "/")
    pg.wait_for_selector("#add-source")
    tab(pg, "Parts")
    pg.wait_for_selector("#import-datasheets")
    yield pg, folder / "cuprum.toml"
    pg.context.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def test_imported_ratings_are_shown_edited_and_saved(app):
    page, toml = app
    page.click("#import-datasheets")
    page.wait_for_selector(".import-report")
    assert "marked as proposed" in page.locator(".import-report").inner_text()
    page.wait_for_selector("tr[data-rating=Q1]:visible")
    assert source(page, "parts.Q1.v_rated") == "proposed"
    assert "Made Up IXTK90N25L2 datasheet" in page.locator("tr[data-rating=Q1]").inner_text()
    field(page, "parts.Q1.v_rated").fill("50")
    save(page)
    data = saved(toml)["parts"]["Q1"]
    assert data["v_rated"] == 50 and "v_rated" not in data["cite"] and "v_rated" not in data["proposed"]
    assert "p_rated_w" in data["cite"]
