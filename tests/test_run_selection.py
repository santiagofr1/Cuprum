"""Choosing which checks run: toml, server, runner, check dependencies, history, command line and the Run tab (issue #12)."""
import json
import re
import shutil
import threading
import time
import tomllib
import types
import urllib.error
import urllib.request

import pytest

from phase5_common import SHOTS, copy_load, TOML5, make_env
from test_project_files import make_project, opened

from boards_common import save_settings
from cuprum import config
from cuprum.__main__ import main
from cuprum.board import board_facts
from cuprum.checks import Check, Finding, Result, all_checks
from cuprum.ingest import load_board
from cuprum.infer import infer
from cuprum.project import find_project
from cuprum.results import latest
from cuprum.runner import RunInput, check_plan, format_line, run_all
from cuprum.api.http import make_server
from cuprum.session import Session
from ui_new_common import group, ready, run, step  # noqa: E402
from server_common import login

SELECTABLE = [c.id for c in all_checks() if c.selectable]
HISTORY = "history.changes"


def read(path):
    data = tomllib.loads(path.read_text())
    data.pop("schema", None)                                                    # test_settings.py covers it
    return data


def serve(store, port):
    srv = make_server(store, port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(base, path, method="GET", body=None):
    data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
    try:
        req = urllib.request.Request(base + path, data, method=method, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


# ---------------------------------------------------------------- toml and server
def test_toml_round_trip_and_form_save_keeps_the_selection(tmp_path):
    store = opened(make_project(tmp_path / "p", "A"))
    path = tmp_path / "p" / "cuprum.toml"
    assert store.set_selection(None).checks is None and not path.exists()              # nothing to write
    save_settings(store, {"environment": {"ambient_c": 31}})
    assert "run" not in read(path)
    assert store.set_selection(["current.vias", "integrity.drc", HISTORY]).checks == ["integrity.drc", "current.vias"]
    assert read(path) == {"environment": {"ambient_c": 31}, "run": {"checks": ["integrity.drc", "current.vias"]}}
    assert config.load_declared(store.project).checks == ["integrity.drc", "current.vias"]
    declared = store.settings().to_dict()["declared"]
    assert "run" not in declared and "checks" not in declared                   # not part of the form, so never dirty
    declared["environment"]["ambient_c"] = 40
    result, errors = save_settings(store, declared)
    assert not errors and "run" not in result["declared"]
    assert read(path) == {"environment": {"ambient_c": 40}, "run": {"checks": ["integrity.drc", "current.vias"]}}
    assert store.set_selection([]).checks == [] and read(path)["run"]["checks"] == []
    assert store.set_selection(SELECTABLE).checks is None                              # everything: the section goes away
    assert read(path) == {"environment": {"ambient_c": 40}}


def test_unknown_ids_in_the_file_are_ignored(tmp_path):
    store = opened(make_project(tmp_path / "p", "A"))
    (tmp_path / "p" / "cuprum.toml").write_text(f'[run]\nchecks = ["gone.check", "assembly.fiducials", "{HISTORY}"]\n')
    plan = check_plan(store.project, store.state.run_input())
    assert [c["id"] for c in plan if c["selectable"] and c["selected"]] == ["assembly.fiducials"]
    assert [c["id"] for c in plan if not c["selectable"]] == [HISTORY]
    rows = run_all(store.project, store.state.run_input())["checks"]             # selected=None: the stored one
    assert [r["id"] for r in rows if r["status"] != "notrun"] == ["assembly.fiducials", HISTORY]


def test_selection_endpoint_and_run(tmp_path):
    store = opened(make_project(tmp_path / "p", "A"))
    path = tmp_path / "p" / "cuprum.toml"
    srv, base = serve(store, 8891)
    try:
        for bad in ({"checks": ["nope.x"]}, {"checks": "integrity.drc"}, {"checks": [1]}, {}, [], b"{"):
            status, body = call(base, "/api/run-selection", "PUT", bad)
            assert status == 400 and json.loads(body)["error"], bad
        assert not path.exists()
        assert call(base, "/api/run-selection", "PUT", {"checks": []})[0] == 200
        status, body = call(base, "/api/run", "POST")
        assert status == 400 and "No checks selected" in json.loads(body)["error"]
        held, release = threading.Event(), threading.Event()

        def hold():                                                             # the board lock is busy: saving does not care
            with store.lock:
                held.set()
                release.wait(30)
        t = threading.Thread(target=hold)
        t.start()
        held.wait(5)
        t0 = time.time()
        status, body = call(base, "/api/run-selection", "PUT", {"checks": ["assembly.fiducials"]})
        assert status == 200 and json.loads(body)["checks"] == ["assembly.fiducials"] and time.time() - t0 < 3
        store.job = types.SimpleNamespace(finished=False)                       # a run is active: refused at once
        status, body = call(base, "/api/run-selection", "PUT", {"checks": None})
        assert status == 409 and "run is in progress" in json.loads(body)["error"]
        assert read(path)["run"]["checks"] == ["assembly.fiducials"]
        store.job = None
        release.set()
        t.join()
        status, body = call(base, "/api/run", "POST")
        assert status == 200
        events = call(base, f"/api/run/{json.loads(body)['id']}/events")[1].decode()
        assert events.count("event: check") == len(all_checks())
        rows = json.loads(call(base, "/api/results/latest")[1])["checks"]
        assert [r["id"] for r in rows if r["status"] != "notrun"] == ["assembly.fiducials", HISTORY]
        plan = {c["id"]: c for c in json.loads(call(base, "/api/checks")[1])}
        assert plan["assembly.fiducials"]["selected"] and not plan["integrity.drc"]["selected"]
        assert plan["assembly.fiducials"]["last_elapsed_s"] is not None and plan["integrity.drc"]["last_elapsed_s"] is None
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------- runner and history, with made-up checks
@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A synthetic project whose checks are assembly.x and assembly.y (a warning each while listed in `problems`) and History."""
    problems, calls = {"assembly.x": True, "assembly.y": True}, []

    def make(cid):
        def run(ctx):
            calls.append(cid)
            found = [Finding("warning", f"{cid} is wrong")] if problems[cid] else []
            return Result("warn" if found else "pass", "ran", found)
        return Check(cid, "Assembly", cid, [], run)
    checks = [make("assembly.x"), make("assembly.y")] + [c for c in all_checks() if c.id == HISTORY]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.session"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: checks)
    store = opened(make_project(tmp_path / "p", "A"))

    def go(selected=None, **kw):
        res = run_all(store.project, store.state.run_input(), selected=selected, **kw)
        return res, {r["id"]: r for r in res["checks"]}
    return types.SimpleNamespace(store=store, problems=problems, calls=calls, go=go,
                                 plan=lambda: {c["id"]: c for c in check_plan(store.project, store.state.run_input())})


def test_notrun_rows_and_plan(fake):
    assert fake.plan()["assembly.x"]["last_elapsed_s"] is None
    events = []
    res, rows = fake.go(["assembly.x"], on_event=lambda kind, data: events.append((kind, data)))
    assert fake.calls == ["assembly.x"]
    y = rows["assembly.y"]
    assert (y["status"], y["summary"], y["findings"], y["overlays"], y["elapsed_s"]) == ("notrun", "Not selected", [], [], 0.0)
    assert res["counts"]["notrun"] == 1 and format_line(y).startswith("[NRUN] ")
    assert [d["id"] for k, d in events if k == "check"] == ["assembly.y", "assembly.x", HISTORY]
    assert "assembly.y" not in [d.get("check") for k, d in events if d.get("state") == "running"]
    assert "1 check not run" in rows[HISTORY]["summary"]
    plan = fake.plan()
    assert plan["assembly.x"]["last_elapsed_s"] == rows["assembly.x"]["elapsed_s"] and plan["assembly.y"]["last_elapsed_s"] is None
    fake.go()
    _res, only_y = fake.go(["assembly.y"])
    assert fake.plan()["assembly.x"]["last_elapsed_s"] is not None             # from the run before, where it ran
    assert only_y["assembly.x"]["status"] == "notrun"
    before = latest(fake.store.project)
    with pytest.raises(ValueError, match="No checks selected"):
        fake.go([])
    assert latest(fake.store.project) == before


def test_history_does_not_count_checks_left_out(fake):
    first, rows = fake.go()
    assert rows[HISTORY]["summary"] == "no earlier run to compare with"
    _res, rows = fake.go(["assembly.y"])
    assert re.fullmatch(r"0 new problems, 0 fixed, 1 unchanged since \d{4}-\S+ \S+; 1 check not run", rows[HISTORY]["summary"])
    assert [c["id"] for c in rows[HISTORY]["data"]["checks"]] == ["assembly.y"] and not rows[HISTORY]["data"]["fixed"]
    _res, rows = fake.go()
    assert rows[HISTORY]["summary"] == "0 new problems, 0 fixed, 2 unchanged since each check last ran"
    assert not any(f.get("new") for r in rows.values() for f in r["findings"])
    assert {c["id"]: c["change"] for c in rows[HISTORY]["data"]["checks"]} == {"assembly.x": "same", "assembly.y": "same"}
    fake.go(["assembly.y"])
    fake.problems["assembly.x"] = False                     # fixed while it was left out: seen when it runs again
    _res, rows = fake.go()
    assert rows[HISTORY]["summary"].startswith("0 new problems, 1 fixed, 1 unchanged")
    assert [f["check"] for f in rows[HISTORY]["data"]["fixed"]] == ["assembly.x"]


def test_history_without_a_baseline_for_a_check(fake):
    fake.go(["assembly.y"])
    _res, rows = fake.go()                                  # x never ran: nothing to call new
    assert rows[HISTORY]["summary"].startswith("0 new problems, 0 fixed, 1 unchanged")
    assert not rows["assembly.x"]["findings"][0].get("new")


# ---------------------------------------------------------------- command line
def cli(capsys, *args):
    code = main([str(a) for a in args])
    out, err = capsys.readouterr()
    ran = [ln.split("] ", 1)[1].split(" — ")[0] for ln in out.splitlines() if ln.startswith("[") and not ln.startswith("[NRUN]")]
    return code, ran, err


def titles(*ids):
    return [f"{c.group} · {c.title}" for c in all_checks() if c.id in ids + (HISTORY,)]


def test_cli_only_and_skip(tmp_path, capsys):
    pro = make_project(tmp_path / "p", "A")
    path = tmp_path / "p" / "cuprum.toml"
    _code, ran, _err = cli(capsys, pro, "--run", "--only", "ASSEMBLY,emc.returnpath", "--skip", "assembly.polarity,assembly.courtyards")
    assert ran == titles("emc.returnpath", "assembly.fiducials", "assembly.testpoints") and not path.exists()
    stored = 'schema = 1\n\n[run]\nchecks = ["emc.returnpath", "assembly.fiducials"]\n'
    path.write_text(stored)
    assert cli(capsys, pro, "--run")[1] == titles("emc.returnpath", "assembly.fiducials")
    assert cli(capsys, pro, "--run", "--only", "assembly.testpoints")[1] == titles("assembly.testpoints")      # replaces the stored one
    assert cli(capsys, pro, "--run", "--skip", "emc")[1] == titles("assembly.fiducials")
    assert path.read_text() == stored


def test_cli_errors(tmp_path, capsys):
    pro = make_project(tmp_path / "p", "A")
    for args in (("--run", "--only", "assembly,bogus"), ("--run", "--skip", "history")):
        code, ran, err = cli(capsys, pro, *args)
        assert code == 1 and not ran and "unknown check or group" in err and "Groups: Integrity, " in err and "assembly.polarity" in err
    for args in (("--only", "assembly"), ("--skip", "emc")):
        code, _ran, err = cli(capsys, pro, *args)
        assert code == 1 and "need --run" in err
    code, _ran, err = cli(capsys, pro, "--run", "--only", "emc", "--skip", "emc")
    assert code == 1 and "no checks selected" in err
    (tmp_path / "p" / "cuprum.toml").write_text("[run]\nchecks = []\n")
    assert cli(capsys, pro, "--run")[0] == 1
    assert not (tmp_path / "p" / "cuprum-results").exists()


def test_cli_exit_code_only_counts_checks_that_ran(tmp_path, capsys, monkeypatch):
    checks = [Check("assembly.bad", "Assembly", "Bad", [], lambda ctx: Result("fail", "broken")),
              Check("assembly.good", "Assembly", "Good", [], lambda ctx: Result("pass", "fine"))]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.session"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: checks)
    pro = make_project(tmp_path / "p", "A")
    assert cli(capsys, pro, "--run", "--skip", "assembly.bad")[0] == 0
    assert cli(capsys, pro, "--run")[0] == 1


# ---------------------------------------------------------------- a check gives the same result alone
def comparable(row):
    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k not in ("elapsed_s", "seconds", "new", "kept", "took_s")}
        return [strip(v) for v in o] if isinstance(o, list) else o
    return strip(row)


def rows_of(project, inp, *selected):
    """Rows of a run that finds nothing kept from the one before."""
    shutil.rmtree(project.dir / "cuprum-results" / ".cache", ignore_errors=True)
    from cuprum.runner import _default
    res = json.loads(json.dumps(run_all(project, inp, selected=list(selected)), default=_default))
    return {r["id"]: r for r in res["checks"]}


def test_courtyards_same_without_the_drc_check(tmp_path):
    project, inp, _ctx = make_env(tmp_path, TOML5)
    text = project.pcb.read_text()
    at = {ref: [m for m in re.finditer(r'\(footprint "[^"]*"\s*\(layer "[^"]*"\)\s*\(uuid "[^"]*"\)\s*(\(at [^()]*\)).*?"Reference" "([^"]*)"',
                                       text, re.S) if m.group(2) == ref][0] for ref in ("C12", "C13")}
    a, b = at["C13"].span(1)
    project.pcb.write_text(text[:a] + at["C12"].group(1) + text[b:])
    board = load_board(project.pcb)
    facts = board_facts(board)
    inp = RunInput(board, facts, inp.netlist, infer(project, facts, inp.netlist))
    alone = rows_of(project, inp, "assembly.courtyards")
    both = rows_of(project, inp, "integrity.drc", "assembly.courtyards")
    assert alone["integrity.drc"]["status"] == "notrun" and both["integrity.drc"]["status"] == "fail"
    assert "(1 already reported by DRC)" in alone["assembly.courtyards"]["summary"]
    assert comparable(alone["assembly.courtyards"]) == comparable(both["assembly.courtyards"])


def test_thermal_users_same_without_the_heat_map_and_case_notes_move(tmp_path):
    bad = TOML5 + '\n[[currents]]\nname = "Bad"\nnet = "/V_Load"\ninjections = [ { pad = "J1.2", amps = 3 } ]\n'
    project, inp, _ctx = make_env(tmp_path, bad)
    full = rows_of(project, inp, "current.density", "current.vias", "thermal.map", "parts.resistors")
    alone = rows_of(project, inp, "parts.resistors")
    assert comparable(alone["parts.resistors"]) == comparable(full["parts.resistors"])
    note = lambda row: [f for f in row["findings"] if "'Bad' skipped" in f["message"]]
    assert note(full["current.density"]) and not note(full["current.vias"])
    vias = rows_of(project, inp, "current.vias")["current.vias"]
    assert note(vias) and [f for f in vias["findings"] if f not in note(vias)] == full["current.vias"]["findings"]


# ---------------------------------------------------------------- the checks to run (headless browser, real clicks)
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ui12") / "Load"
    copy_load(folder)
    (folder / "cuprum.toml").write_text(TOML5)
    store = Session.open(find_project(folder))
    srv, base = serve(store, 8893)
    yield base, folder
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def page(app):
    sync_api = pytest.importorskip("playwright.sync_api")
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
        yield pg
        browser.close()


def open_picker(page):
    if not page.locator("#check-picker").count():
        page.click("#checks-btn")
    page.wait_for_selector("#run-estimate")


def open_review(page, base):
    page.goto(login(base))
    ready(page)
    step(page, "Review")
    open_picker(page)


def box(page, key):
    open_picker(page)
    return page.locator(f'#check-picker input[data-box="{key}"]')


def estimate_text(page):
    open_picker(page)
    return page.inner_text("#run-estimate")


def stored(folder, expected):
    """Wait until the toml holds the selection `expected` (None = no [run] section)."""
    for _ in range(100):
        got = read(folder / "cuprum.toml").get("run", {}).get("checks")
        if got == expected:
            return True
        time.sleep(0.05)
    raise AssertionError(f"stored {got}, expected {expected}")


def fits(page):
    """Nothing of the picker is wider than it."""
    return page.evaluate("""() => { const b = document.querySelector('#check-picker'), edge = b.getBoundingClientRect().right;
        return b.scrollWidth <= b.clientWidth && [...b.querySelectorAll('.check, .check *, .head *')]
            .every((n) => n.getBoundingClientRect().right <= edge); }""")


def test_the_selection_of_checks(page, app):
    base, folder = app
    open_review(page, base)
    total = len(SELECTABLE)
    boxes = page.locator("#check-picker .check input:not([disabled])")
    assert boxes.count() == total and page.locator("#check-picker .check input:checked").count() == total + 1
    history = page.locator(f"#check-picker input[data-box='{HISTORY}']")
    assert history.is_disabled() and history.is_checked()
    assert estimate_text(page) == f"{total} of {total} checks, time unknown"
    page.click("#run-no-boxes")
    assert page.locator("#check-picker .check input:not([disabled]):checked").count() == 0 and page.locator("#run-btn").is_disabled()
    assert estimate_text(page) == f"0 of {total} checks"
    assert stored(folder, [])
    box(page, "group:Assembly").click()
    assert page.locator("#run-btn").is_enabled()
    box(page, "assembly.polarity").click()
    assert box(page, "group:Assembly").evaluate("b => b.indeterminate")
    chosen = ["assembly.fiducials", "assembly.testpoints", "assembly.courtyards"]
    assert stored(folder, chosen)
    assert config.load_toml(folder / "cuprum.toml").currents == config.declared_from_dict(tomllib.loads(TOML5)).currents
    open_review(page, base)                                                    # remembered after a reload
    assert [b for b in SELECTABLE if box(page, b).is_checked()] == chosen
    assert box(page, "group:Assembly").evaluate("b => b.indeterminate") and not box(page, "group:Current").is_checked()
    assert page.locator("#dirty.dirty").count() == 0
    # a save that fails: the message, and the box goes back
    page.route("**/api/run-selection", lambda r: r.fulfill(status=500, content_type="application/json", body='{"error": "disk full"}'))
    box(page, "assembly.fiducials").click()
    page.wait_for_function("document.querySelector('#run-msg').textContent.includes('disk full')")
    assert box(page, "assembly.fiducials").is_checked()
    page.unroute("**/api/run-selection")
    page.keyboard.press("Escape")
    page.click("#run-btn")
    page.wait_for_selector("#run-progress", timeout=10000)
    open_picker(page)
    assert page.locator("#check-picker input:not([disabled])").count() == 0 and page.locator("#run-all-boxes").is_disabled()
    page.wait_for_selector("#run-progress", state="detached", timeout=180000)
    open_picker(page)
    assert page.locator("#check-picker .check").count() == total + 1
    assert box(page, "current.density").is_enabled() and not box(page, "current.density").is_checked()
    assert f"{total - 3} not run" in page.inner_text("#counts")
    assert re.fullmatch(rf"3 of {total} checks, about \d+(\.\d)? s", estimate_text(page))
    assert re.search(r"~\d+\.\d s", page.inner_text("#check-picker .check[data-check='assembly.courtyards']"))
    group(page, "Current")
    left_out = page.locator("#group-view .check[data-check='current.density']")
    assert left_out.get_attribute("data-status") == "notrun" and "Not selected" in left_out.inner_text()
    box(page, "current.density").click()                                        # checkable again, estimate unknown
    assert estimate_text(page).endswith("s (some unknown)")
    assert stored(folder, ["current.density"] + chosen)
    # most of the checks, then run: the screenshot
    page.click("#run-all-boxes")
    assert stored(folder, None)
    for key in ("group:Thermal", "integrity.erc", "emc.kicad_happy"):
        box(page, key).click()
    off = {"integrity.erc", "emc.kicad_happy", "thermal.map", "thermal.junction", "thermal.vias"}
    assert stored(folder, [i for i in SELECTABLE if i not in off])
    page.keyboard.press("Escape")
    run(page)
    assert f"{len(off)} not run" in page.inner_text("#counts")
    group(page, "History")
    assert f"{len(off)} checks not run" in page.inner_text(f"#group-view .check[data-check='{HISTORY}']")
    open_picker(page)
    assert fits(page)
    page.evaluate("window.cuprum.viewer.fit()")
    page.screenshot(path=str(SHOTS / "cuprum_run_selection.png"))
    page.goto(base + "/api/report")
    page.wait_for_selector("#report .check-block")
    page.locator("#r-notrun > summary").click()
    assert page.locator("#r-notrun #check-thermal\\.map .badge.notrun").inner_text() == "not run"
    assert f"{len(off)} not run" in page.inner_text("#r-head")
    page.set_viewport_size({"width": 1500, "height": 950})
    page.locator("#r-notrun").evaluate("n => n.scrollIntoView({ block: 'end' })")
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "cuprum_report_notrun.png"))
    assert not page.errors, page.errors
