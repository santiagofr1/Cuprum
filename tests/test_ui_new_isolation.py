"""Headless browser check of the Isolation tab of Setup: [insulation] and [barriers.NAME] of cuprum.toml (#49)."""
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from phase5_common import copy_into  # noqa: E402
from test_ui_new_setup import browser, field, open_page, save, saved, serve, source, tab  # noqa: E402,F401

SEED = """\
[insulation]
pollution_degree = 2
proposed = ["pollution_degree"]

[barriers.mains]
a = ["/L"]
b = ["/SELV"]
insulation = "basic"
proposed = ["a", "insulation"]
"""


@pytest.fixture(scope="module")
def app(browser, tmp_path_factory):  # noqa: F811
    home = tmp_path_factory.mktemp("isolation")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = copy_into(home, "creepage")
    (folder / "cuprum.toml").write_text(SEED, encoding="utf-8")
    srv, base = serve(folder, 9180)
    pg = open_page(browser, base, "/")
    pg.wait_for_selector("#add-source")
    tab(pg, "Isolation")
    pg.wait_for_selector("[data-barrier='mains']")
    yield pg, folder / "cuprum.toml"
    pg.context.close()
    srv.shutdown()
    srv.server_close()
    mp.undo()


def test_proposed_values_are_confirmed(app):
    page, toml = app
    for path in ("insulation.pollution_degree", "barriers.mains.a", "barriers.mains.insulation"):
        assert source(page, path) == "proposed"
    page.locator("[data-path='barriers.mains.a']").get_by_role("button", name="Confirm").click()
    assert source(page, "barriers.mains.a") == "declared"
    page.click("#confirm-all")
    save(page)
    data = saved(toml)
    assert data["insulation"] == {"pollution_degree": 2}
    assert data["barriers"] == {"mains": {"a": ["/L"], "b": ["/SELV"], "insulation": "basic"}}


def test_values_are_edited_and_saved(app):
    page, toml = app
    field(page, "insulation.pollution_degree").select_option("3")
    field(page, "insulation.material_group").select_option("II")
    field(page, "insulation.altitude_m").fill("2000")
    field(page, "insulation.overvoltage_category").select_option("II")
    field(page, "insulation.mains_v").fill("230")
    field(page, "barriers.mains.insulation").select_option("reinforced")
    field(page, "barriers.mains.working_v_rms").fill("250")
    field(page, "barriers.mains.working_v_peak").fill("354")
    save(page)
    data = saved(toml)
    assert data["insulation"] == {"pollution_degree": 3, "material_group": "II", "altitude_m": 2000,
                                  "overvoltage_category": "II", "mains_v": 230}
    assert data["barriers"]["mains"] == {"a": ["/L"], "b": ["/SELV"], "insulation": "reinforced", "working_v_rms": 250,
                                         "working_v_peak": 354}
    field(page, "insulation.material_group").select_option("")
    save(page)
    assert "material_group" not in saved(toml)["insulation"]


def test_a_barrier_is_added_and_removed(app):
    page, toml = app
    page.fill("#barrier-name", "mains")
    page.click("#barrier-add")
    assert "already declared" in page.inner_text("#tab-body [role=alert]")
    page.fill("#barrier-name", "second")
    page.click("#barrier-add")
    page.click("#save")
    page.wait_for_selector("#form-status.err")
    assert "barriers.second.insulation" in page.inner_text("#form-status")
    side = lambda key: page.locator(f"[data-path='barriers.second.{key}']")
    side("a").locator("select").select_option("/L")
    assert "/L" not in side("b").locator("option").all_inner_texts()
    side("b").locator("select").select_option("/SELV")
    field(page, "barriers.second.insulation").select_option("functional")
    save(page)
    assert saved(toml)["barriers"]["second"] == {"a": ["/L"], "b": ["/SELV"], "insulation": "functional"}
    side("a").get_by_role("button", name="Remove net /L").click()
    assert side("a").locator("[data-net]").count() == 0
    for name in ("second", "mains"):
        page.get_by_role("button", name=f"Remove {name}").click()
    save(page)
    assert "barriers" not in saved(toml)
    assert not page.errors, page.errors
