"""#14: junction temperature of the heatsinked parts (model, computation, checks) and their data in the Parts tab (headless
browser, real clicks). The thermal resistances are made up."""
import shutil
import threading
import tomllib

import pytest

from phase5_common import BOARDS, SHOTS, TOML5, check, make_env, need_boards

from cuprum import config
from cuprum.checks import all_checks


def heated(q1="power_w = 50\n", q2="power_w = 50\n", sa="0.3", extra=""):
    """TOML5 with Q1 and Q2 on the shared heatsink 'main'."""
    block = "heatsink = true\ntheta_jc = 0.5\ntheta_cs = 0.5\nsink = \"main\"\n"
    text = TOML5.replace("[parts.Q1]\nheatsink = true\n", f"[parts.Q1]\n{block}{q1}") \
        .replace("[parts.Q2]\nheatsink = true\n", f"[parts.Q2]\n{block}{q2}")
    return text + (f"\n[heatsinks.main]\ntheta_sa = {sa}\n" if sa else "") + extra


def test_toml_round_trip_and_validation(tmp_path):
    raw = {"parts": {"Q1": {"heatsink": True, "theta_jc": 0.5, "theta_cs": 0, "sink": 'big "one"'}, "Q2": {"theta_jc": 1}},
           "heatsinks": {'big "one"': {"theta_sa": 0.4}, "main": {"theta_sa": 2}, "empty": {}}}
    d = config.declared_from_dict(raw)
    d.checks = ["thermal.junction"]
    path = tmp_path / "cuprum.toml"
    config.save_toml(path, d, "x")
    data = tomllib.loads(path.read_text())
    assert data["heatsinks"] == {'big "one"': {"theta_sa": 0.4}, "main": {"theta_sa": 2}} and data["run"] == {"checks": ["thermal.junction"]}
    assert data["parts"]["Q1"] == raw["parts"]["Q1"]
    again = config.load_toml(path)
    assert again.to_dict() == d.to_dict() and config.toml_text(again, "x") == path.read_text()
    assert "heatsinks" not in config.Declared().to_dict()

    ctx = config.Ctx([], [], {}.get, None)
    ok, errors = config.validate(raw, ctx)
    assert not errors and ok.heatsinks["main"].theta_sa == 2
    bad = {"parts": {"Q1": {"theta_jc": -1, "theta_cs": float("nan"), "sink": " "}, "Q2": {"sink": 3, "theta_ja": 1}},
           "heatsinks": {"a": {"theta_sa": -0.1}, "b": {"theta_sa": "1"}, "c": {"theta": 1}, "d": 4, " ": {}}}
    _, errors = config.validate(bad, ctx)
    assert {e["path"] for e in errors} == {"parts.Q1.theta_jc", "parts.Q1.theta_cs", "parts.Q1.sink", "parts.Q2.sink", "parts.Q2.theta_ja",
                                           "heatsinks.a.theta_sa", "heatsinks.b.theta_sa", "heatsinks.c.theta", "heatsinks.d", "heatsinks. "}


@need_boards
def test_merged_values_and_sinks(tmp_path):
    ctx = make_env(tmp_path, heated(q2="", extra="\n[parts.R35]\nheatsink = true\n\n[heatsinks.spare]\ntheta_sa = 3\n"))[2]
    parts = {p["ref"]: p for p in ctx.merged["parts"]}
    assert parts["Q1"]["theta_jc"] == {"value": 0.5, "source": "declared", "why": "declared in cuprum.toml"}
    assert parts["R35"]["theta_jc"]["source"] == "missing" and (parts["R35"]["sink"]["value"], parts["R35"]["sink"]["source"]) == ("R35", "default")
    sinks = {s["name"]: s for s in ctx.merged["heatsinks"]}
    assert sinks["main"]["parts"] == ["Q1", "Q2"] and sinks["main"]["theta_sa"]["source"] == "declared"
    assert sinks["R35"]["theta_sa"]["source"] == "missing" and sinks["spare"]["parts"] == []


@need_boards
def test_heatsinked_part_that_is_no_heat_candidate_is_listed(tmp_path):
    ctx = make_env(tmp_path, "")[2]
    ref = next(r for r, p in ctx.inferred.parts.items() if not p.candidate)
    p, facts, nl, inf = ctx.project, ctx.facts, ctx.netlist, ctx.inferred
    assert ref not in {x["ref"] for x in config.merged(p, facts, nl, inf)["parts"]}
    from cuprum.values import Value
    old = inf.parts[ref].heatsink
    inf.parts[ref].heatsink = Value(True, "field", "test")
    try:
        assert ref in {x["ref"] for x in config.merged(p, facts, nl, inf)["parts"]}
    finally:
        inf.parts[ref].heatsink = old


@need_boards
def test_shared_heatsink(tmp_path):
    ctx = make_env(tmp_path, heated(q2="power_w = 30\n"))[2]
    j = check(ctx, "thermal.junction")
    rows = {r["ref"]: r for r in j.data["rows"] if r["kind"] == "sink"}
    for ref, p in (("Q1", 50), ("Q2", 30)):                                     # Ts = 30 + 0.3 * 80 = 54
        r = rows[ref]
        assert (r["t_sink"], r["t_case"], r["t_junction"]) == pytest.approx((54, 54 + 0.5 * p, 54 + p)) and r["sink"] == "main"
    found = {f.where["refs"][0]: f for f in j.findings}
    q1 = found["Q1"]
    assert q1.severity == "info" and "x" in q1.where
    for text in ("junction 104 °C", "case 79 °C", "heatsink 'main' 54 °C", "at 50 W", "θjc 0.5", "θcs 0.5", "θsa 0.3 K/W",
                 "80 W on the heatsink", "ambient 30 °C", "limit 125 °C"):
        assert text in q1.message
    sources = {p["what"]: p["source"] for p in q1.provenance}
    assert sources["power of Q2"] == "declared" and sources["θsa of heatsink 'main'"] == "declared" and sources["heatsink 'main' of Q1"] == "declared"
    assert {"power of Q1", "θjc of Q1", "θcs of Q1", "Q1 on a heatsink", "Tmax of Q1", "ambient 30"} <= set(sources)
    assert j.status == "pass" and "worst margin 21 K (Q1)" in j.summary and "board temperature only (no θjb)" in j.summary
    m = check(ctx, "thermal.map")
    assert m.status == "pass" and m.summary.endswith("; 2 heatsinked parts not in the board map (see Junction)")


@need_boards
@pytest.mark.parametrize("sa, status, severity", [("0.2", "pass", "info"), ("0.45", "warn", "warning"), ("0.6", "fail", "error")])
def test_margin(tmp_path, sa, status, severity):
    j = check(make_env(tmp_path, heated(sa=sa))[2], "thermal.junction")          # Tj = 30 + 100 * sa + 50
    assert j.status == status and next(f for f in j.findings if f.where["refs"] == ["Q1"]).severity == severity
    assert f"worst margin {125 - (80 + 100 * float(sa)):g} K (Q1)" in j.summary


@need_boards
def test_own_heatsink_and_no_power(tmp_path):
    toml = TOML5.replace("[parts.Q1]\nheatsink = true\n", "[parts.Q1]\nheatsink = true\npower_w = 0\ntheta_jc = 1\ntheta_cs = 1\n") \
        .replace("[parts.Q2]\nheatsink = true\n", "[parts.Q2]\nheatsink = true\npower_w = 20\ntheta_jc = 1\ntheta_cs = 1\n") + \
        "\n[heatsinks.Q1]\ntheta_sa = 2\n\n[heatsinks.Q2]\ntheta_sa = 1\n"
    j = check(make_env(tmp_path, toml)[2], "thermal.junction")
    rows = {r["ref"]: r for r in j.data["rows"] if r["kind"] == "sink"}
    assert (rows["Q1"]["sink"], rows["Q1"]["t_junction"], rows["Q1"]["t_sink"]) == ("Q1", 30, 30)
    assert (rows["Q2"]["t_sink"], rows["Q2"]["t_case"], rows["Q2"]["t_junction"]) == (50, 70, 90)
    assert j.status == "pass"


@need_boards
def test_missing_data(tmp_path):
    ctx = make_env(tmp_path / "a", heated(q2=""))[2]                             # Q2 without power: neither has a heatsink temperature
    j = check(ctx, "thermal.junction")
    found = {f.where["refs"][0]: f for f in j.findings}
    assert j.status == "warn" and found["Q1"].severity == found["Q2"].severity == "warning"
    assert "missing power of Q2 (same heatsink) (limit 125 °C)" in found["Q1"].message
    assert "missing power of Q2 (limit 125 °C)" in found["Q2"].message
    assert j.summary.endswith("2 heatsinked parts not computed: Q1, Q2")
    assert all(r["t_sink"] is None and r["t_junction"] is None for r in j.data["rows"] if r["kind"] == "sink")
    m = check(ctx, "thermal.map")
    assert m.status == "warn" and "2 heatsinked parts not in the board map (see Junction), not computed: Q1, Q2" in m.summary
    assert next(f for f in m.findings if f.severity == "warning").where == {"refs": ["Q1", "Q2"]}

    toml = heated(sa=None).replace("theta_jc = 0.5\ntheta_cs = 0.5\nsink = \"main\"\npower_w = 50\n\n[parts.Q2]",
                                   "sink = \"main\"\npower_w = 50\n\n[parts.Q2]")
    j = check(make_env(tmp_path / "b", toml)[2], "thermal.junction")
    found = {f.where["refs"][0]: f for f in j.findings}
    assert "missing θsa of heatsink 'main' (limit" in found["Q2"].message
    assert "missing θjc of Q1; θcs of Q1; θsa of heatsink 'main'" in found["Q1"].message
    sources = {p["what"]: p["source"] for p in found["Q1"].provenance}
    assert sources["θjc of Q1"] == "missing" and sources["θsa of heatsink 'main'"] == "missing"

    toml = heated().replace("theta_jc = 0.5\ntheta_cs = 0.5\nsink = \"main\"\npower_w = 50\n\n[parts.Q2]",
                            "theta_cs = 0.5\nsink = \"main\"\npower_w = 50\n\n[parts.Q2]")
    j = check(make_env(tmp_path / "c", toml)[2], "thermal.junction")              # what can be computed is still said
    q1 = next(f for f in j.findings if f.where["refs"] == ["Q1"])
    assert "missing θjc of Q1 (heatsink 'main' 60 °C, case 85 °C; limit 125 °C)" in q1.message
    assert j.summary.endswith("1 heatsinked part not computed: Q1")


@need_boards
def test_without_heat_sources(tmp_path):
    junction = next(c for c in all_checks() if c.id == "thermal.junction")
    ctx = make_env(tmp_path / "a", "")[2]                                        # nothing declared: Q1 and Q2 are inferred on heatsinks
    assert not ctx.has("heat")
    res = junction.run_without(ctx)
    assert res.status == "warn" and {f.where["refs"][0] for f in res.findings} == {"Q1", "Q2"}
    m = next(c for c in all_checks() if c.id == "thermal.map").run_without(ctx)
    assert m.status == "warn" and "not computed: Q1, Q2" in m.summary
    res = junction.run_without(make_env(tmp_path / "b", "[parts.Q1]\nheatsink = false\n\n[parts.Q2]\nheatsink = false\n")[2])
    assert res.status == "skipped" and res.summary.startswith("No heat sources")
    idle = "".join(f"[parts.{r}]\npower_w = 0\ntheta_jc = 1\ntheta_cs = 1\n\n[heatsinks.{r}]\ntheta_sa = 1\n\n" for r in ("Q1", "Q2"))
    res = junction.run_without(make_env(tmp_path / "c", idle)[2])
    assert res.status == "pass" and [r["t_junction"] for r in res.data["rows"]] == [25, 25]


# ---------------------------------------------------------------- the Parts tab (headless browser)
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum.project import find_project
    from cuprum.server import BoardStore, make_server
    folder = tmp_path_factory.mktemp("ui14") / "Potencia"
    shutil.copytree(BOARDS / "Potencia", folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    (folder / "cuprum.toml").write_text(TOML5 + '\n[run]\nchecks = ["thermal.map", "thermal.junction"]\n')
    store = BoardStore(find_project(folder))
    store.load()
    srv = make_server(store, 8935)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", folder
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def page(app):
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        pg = browser.new_page(viewport={"width": 1500, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        pg.errors = errors
        pg.goto(app[0])
        pg.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=90000)
        yield pg
        browser.close()


def tab(page, name):
    page.locator("#tabs button", has_text=name).click()


def main_row(page, ref):
    return page.locator(f"#tab-body tr.pick[data-ref='{ref}']")


def detail(page, ref):
    return page.locator(f"#tab-body tr.hs-detail[data-hs='{ref}']")


def number(page, ref, label):
    """The θ input of a detail row, by its order: θjc, θcs, θsa."""
    return detail(page, ref).locator("input.num").nth(("jc", "cs", "sa").index(label))


def enter(page, locator, text):
    locator.click()
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    if text:
        page.keyboard.type(text)


def power(page, ref):
    return main_row(page, ref).locator("input.num").nth(0)


def fits(page):
    """Nothing wider than the 440 px panel."""
    return page.evaluate("(() => { const b = document.querySelector('#tab-body'); return b.scrollWidth <= b.clientWidth })()")


def source(locator):
    return locator.evaluate("n => n.closest('.ring').dataset.source")


def save(page):
    page.click("#save")
    page.wait_for_selector("#form-status.ok, #form-status.err")


@need_boards
def test_heatsink_detail_row(page, app):
    tab(page, "Parts")
    assert detail(page, "Q1").is_visible() and detail(page, "Q2").is_visible()      # open: data is missing
    q3 = main_row(page, "Q3")
    assert not detail(page, "Q3").is_visible() and not q3.locator("button.hs-toggle").is_visible()
    q3.locator("input[type=checkbox]").click()                                      # at once, without saving or reloading
    assert detail(page, "Q3").is_visible() and q3.locator("button.hs-toggle").is_visible()
    assert detail(page, "Q3").locator("input.sink-name").get_attribute("placeholder") == "Q3"
    q3.locator("button.hs-toggle").click()
    assert not detail(page, "Q3").is_visible()
    q3.locator("button.hs-toggle").click()
    q3.locator("input[type=checkbox]").click()
    assert not detail(page, "Q3").is_visible() and not q3.locator("button.hs-toggle").is_visible()

    assert source(number(page, "Q1", "jc")) == "missing"
    enter(page, power(page, "Q1"), "50")
    enter(page, number(page, "Q1", "jc"), "0.5")
    enter(page, number(page, "Q1", "cs"), "0.5")
    name = detail(page, "Q1").locator("input.sink-name")
    assert source(name) == "default"
    enter(page, name, "main")
    assert source(name) == "declared" and source(number(page, "Q1", "jc")) == "declared"
    enter(page, number(page, "Q1", "sa"), "0.3")
    assert detail(page, "Q1").locator(".hs-shared").inner_text() == ""

    enter(page, power(page, "Q2"), "50")
    enter(page, number(page, "Q2", "jc"), "0.5")
    enter(page, number(page, "Q2", "cs"), "0.5")
    detail(page, "Q2").locator("button.chip[data-sink='main']").click()              # a chip of an existing heatsink
    assert detail(page, "Q2").locator("input.sink-name").input_value() == "main" and number(page, "Q2", "sa").input_value() == "0.3"
    for ref in ("Q1", "Q2"):
        assert detail(page, ref).locator(".hs-shared").inner_text() == "shared by Q1, Q2"
    enter(page, number(page, "Q2", "sa"), "0.4")                                    # one value for the heatsink
    assert number(page, "Q1", "sa").input_value() == "0.4"
    enter(page, detail(page, "Q2").locator("input.sink-name"), "")                  # back to its own heatsink
    assert number(page, "Q2", "sa").input_value() == "" and source(number(page, "Q2", "sa")) == "missing"
    assert detail(page, "Q1").locator(".hs-shared").inner_text() == ""
    enter(page, detail(page, "Q2").locator("input.sink-name"), "main")
    assert number(page, "Q2", "sa").input_value() == "0.4" and detail(page, "Q2").locator(".hs-shared").inner_text() == "shared by Q1, Q2"
    assert fits(page)

    save(page)
    data = tomllib.loads((app[1] / "cuprum.toml").read_text())
    assert data["heatsinks"] == {"main": {"theta_sa": 0.4}} and data["run"] == {"checks": ["thermal.map", "thermal.junction"]}
    assert data["parts"]["Q2"] == {"heatsink": True, "power_w": 50, "theta_jc": 0.5, "theta_cs": 0.5, "sink": "main"}
    assert page.locator("#dirty.clean").count() == 1
    assert not detail(page, "Q1").is_visible()                                      # complete now: closed until asked for
    main_row(page, "Q1").locator("button.hs-toggle").click()
    assert number(page, "Q1", "sa").input_value() == "0.4" and source(number(page, "Q1", "sa")) == "declared"
    page.screenshot(path=str(SHOTS / "cuprum_heatsink_parts.png"))

    # errors of Save land on their fields, opening the row that holds them
    enter(page, number(page, "Q1", "sa"), "-1")
    enter(page, number(page, "Q1", "cs"), "-2")
    main_row(page, "Q1").locator("button.hs-toggle").click()
    assert not detail(page, "Q1").is_visible()
    save(page)
    assert detail(page, "Q1").is_visible()
    for path in ("heatsinks.main.theta_sa", "parts.Q1.theta_cs"):
        assert detail(page, "Q1").locator(f".ring.has-err[data-path='{path}'] + .field-err").inner_text() == "Must be a finite number ≥ 0"
    page.screenshot(path=str(SHOTS / "cuprum_heatsink_error.png"))
    assert detail(page, "Q1").is_visible()
    for sa in ("0.45", "0.4"):                                                      # typing does not close the row
        enter(page, number(page, "Q1", "sa"), sa)
        enter(page, number(page, "Q1", "cs"), "0.5")
        assert detail(page, "Q1").is_visible()
        save(page)
        page.wait_for_selector("#form-status.ok")
        if not detail(page, "Q1").is_visible():
            main_row(page, "Q1").locator("button.hs-toggle").click()
    assert tomllib.loads((app[1] / "cuprum.toml").read_text())["heatsinks"] == {"main": {"theta_sa": 0.4}}


@need_boards
def test_junction_temperature_in_the_parts_tab(page, app):
    tab(page, "Run")
    page.click("#run-btn")
    page.wait_for_selector("#counts", timeout=180000)
    page.wait_for_selector(".check-row[data-check='thermal.junction'][data-status='warn']")   # Tj 120 °C, 5 K under the limit
    page.click("#view-nav button[data-view='Thermal']")
    finding = page.locator("#findings .finding", has_text="Q1 (").filter(has_text="junction 120 °C").first
    finding.click()
    assert page.locator("#viewer [data-mark='finding']").count() == 1
    tab(page, "Parts")
    cell = page.locator("#tab-body td.temp[data-ref='Q1']")
    page.wait_for_function("document.querySelector(\"#tab-body td.temp[data-ref='Q1']\").textContent !== ''")
    assert cell.inner_text() == "Tj 120.0"
    title = cell.get_attribute("title")
    assert "Junction temperature on heatsink 'main'" in title and "case 95.0 °C, heatsink 70.0 °C; limit 125 °C" in title
    assert float(page.locator("#tab-body td.temp[data-ref='R5']").inner_text()) > 30           # the others: the board under them
    assert fits(page)
    main_row(page, "Q1").locator("button.hs-toggle").click()
    page.screenshot(path=str(SHOTS / "cuprum_heatsink_parts_after_run.png"))
    page.goto(app[0] + "/api/report")
    page.locator("#r-inputs > summary").click()
    page.locator("#r-inputs .input-group > summary", has_text="Heatsinks").click()
    assert "main θsa (K/W; Q1, Q2)" in page.locator("#r-inputs").inner_text()
    page.locator("#r-inputs .input-group > summary", has_text="Parts").click()
    assert "Q1 IXTK90N25L2 theta_jc" in page.locator("#r-inputs").inner_text()
    page.goto(app[0])
    assert not page.errors, page.errors
