"""Run on save (#37): the watcher of the Session, `run --watch` and the box of the Run tab."""
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from boards_common import REPO, copy_board
from cuprum.api.http import make_server
from cuprum.checks import Check, Result
from cuprum.schematic import _stamp, sheet_files
from cuprum.session import Session
from cuprum.watch import watched

FAST = {"interval": 0.02, "settle": 0.25}
QUIET = 1.0                             # longer than a change takes to be seen and settle


@pytest.fixture
def checks(monkeypatch):
    """Instead of the real checks: a quick one and a slow one, which notes each time it works and can be held."""
    seen = {"quick": 0, "slow": 0, "active": 0, "most": 0}
    gate = threading.Event()
    gate.set()

    def quick(ctx):
        seen["quick"] += 1
        seen["active"] += 1
        seen["most"] = max(seen["most"], seen["active"])
        gate.wait(30)
        seen["active"] -= 1
        return Result("pass", f"{ctx.board.content_hash[:8]}")

    def slow(ctx):
        seen["slow"] += 1
        return Result("pass", "")
    made = [Check("assembly.quick", "Assembly", "Quick", [], quick, inputs=("board",)),
            Check("assembly.slow", "Assembly", "Slow", [], slow, inputs=("board",), cost="slow")]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.session"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: made)
    return seen, gate


def until(condition, timeout=20):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "did not happen"
        time.sleep(0.02)


def edit(path, n=1):
    """Save the board as KiCad does: another file renamed over it, with one more track."""
    text = path.read_text().rstrip()
    assert text.endswith(")")
    track = f'(segment (start {n} 1) (end {n} 2) (width 0.5) (layer "F.Cu") (net "")) '
    tmp = path.parent / f"_tmp{n}"
    tmp.write_text(text[:-1] + track + ")\n")
    os.replace(tmp, path)


@pytest.fixture
def session(tmp_path, checks):
    s = Session.open(copy_board(tmp_path, "strip"))
    yield s
    s.unwatch()


def start(session, **kw):
    jobs = []
    session.watch(on_run=jobs.append, **{**FAST, **kw})
    return jobs


def done(jobs, n):
    until(lambda: len(jobs) >= n and jobs[n - 1].finished)
    return jobs[n - 1].wait()


def test_a_save_runs_the_quick_checks_once(session, checks):
    seen, _ = checks
    jobs = start(session)
    time.sleep(QUIET)
    assert not jobs                                              # turning it on runs nothing
    edit(session.project.pcb)
    out = done(jobs, 1)
    assert out["mode"] == "quick" and seen["slow"] == 0
    assert [c["status"] for c in out["checks"]] == ["pass", "notrun"]
    time.sleep(QUIET)                                            # its own writes start nothing
    assert len(jobs) == 1 and session.watch_status()["run_id"] == jobs[0].id


def test_a_save_without_changes_and_cuprum_toml_run_nothing(session, checks):
    jobs = start(session)
    pcb = session.project.pcb
    shutil.copy(pcb, pcb.parent / "_same")
    os.replace(pcb.parent / "_same", pcb)                        # renamed over, same content
    os.utime(pcb)
    session.patch_settings({"environment": {"ambient_c": 33}})
    time.sleep(QUIET)
    assert not jobs


def test_nothing_runs_while_the_board_is_away_or_being_written(session, checks):
    jobs = start(session)
    pcb = session.project.pcb
    text = pcb.read_text()
    pcb.rename(pcb.parent / "_away")
    time.sleep(QUIET)
    assert not jobs
    for i in range(1, 6):                                        # written in pieces, closer together than `settle`
        pcb.write_text(text[:len(text) * i // 5])
        time.sleep(0.08)
    edit(pcb)
    assert done(jobs, 1)["checks"][0]["status"] == "pass"
    time.sleep(QUIET)
    assert len(jobs) == 1


def test_saves_during_a_run_queue_one_more(session, checks):
    seen, gate = checks
    gate.clear()
    jobs = start(session)
    edit(session.project.pcb, 1)
    until(lambda: seen["active"] == 1)
    for n in (2, 3, 4):
        edit(session.project.pcb, n)
        time.sleep(QUIET / 2)
    assert len(jobs) == 1
    gate.set()
    first, second = done(jobs, 1), done(jobs, 2)
    time.sleep(QUIET)
    assert len(jobs) == 2 and seen["most"] == 1 and seen["quick"] == 2
    assert first["checks"][0]["summary"] != second["checks"][0]["summary"]      # the queued one saw the last save


def test_full_mode_recomputes_only_what_changed(session, checks):
    seen, _ = checks
    jobs = start(session, mode="full", run_now=True)
    done(jobs, 1)
    edit(session.project.pcb)
    done(jobs, 2)
    assert seen["slow"] == 2


def test_opening_another_project_turns_it_off(session, checks, tmp_path):
    start(session)
    session.open_project(copy_board(tmp_path / "other", "strip"))
    assert session.watcher is None and not session.watch_status()["enabled"]


def test_sub_sheets_are_watched(tmp_path, checks):
    folder = tmp_path / "p"
    (folder / "sheets").mkdir(parents=True)
    sheet = lambda name: f'(sheet (property "Sheetfile" "{name}"))'
    (folder / "a.kicad_pcb").write_text("")
    (folder / "a.kicad_sch").write_text(f"(kicad_sch {sheet('sheets/one.kicad_sch')})")
    (folder / "sheets" / "one.kicad_sch").write_text(f"(kicad_sch {sheet('two.kicad_sch')} {sheet('../a.kicad_sch')})")
    (folder / "sheets" / "two.kicad_sch").write_text("(kicad_sch)")
    (folder / "_autosave-a.kicad_sch").write_text("(kicad_sch)")
    session = Session.open(folder, load=False)
    names = [str(p.relative_to(folder)) for p in watched(session.project)]
    assert names == ["a.kicad_pcb", "a.kicad_sch", "sheets/one.kicad_sch", "sheets/two.kicad_sch"]
    before = _stamp(session.project)
    assert not any("autosave" in f for f, _ in before)
    time.sleep(0.02)
    (folder / "sheets" / "two.kicad_sch").write_text(f"(kicad_sch {sheet('three.kicad_sch')})")
    assert _stamp(session.project) != before                     # re-inferred, although the sheet is not beside the project
    assert folder / "sheets" / "three.kicad_sch" in sheet_files(session.project)


def test_a_change_in_a_sub_sheet_runs(tmp_path, checks):
    folder = copy_board(tmp_path, "strip")
    s = Session.open(folder)
    (folder / "sub").mkdir()
    (folder / "sub" / "s.kicad_sch").write_text("(kicad_sch)")
    (folder / f"{s.project.name}.kicad_sch").write_text('(kicad_sch (sheet (property "Sheetfile" "sub/s.kicad_sch")))')
    jobs = start(s)
    try:
        (folder / "sub" / "s.kicad_sch").write_text("(kicad_sch (text \"x\"))")
        done(jobs, 1)
    finally:
        s.unwatch()


def test_the_routes(tmp_path, checks):
    from test_run_selection import call, serve
    import json
    session = Session()
    srv, base = serve(session, 8950)
    try:
        assert call(base, "/api/watch")[0] == 409
        session.open_project(copy_board(tmp_path, "strip"))
        assert json.loads(call(base, "/api/watch")[1])["enabled"] is False
        for body in ({}, {"enabled": "yes"}, {"enabled": True, "mode": "slow"}):
            assert call(base, "/api/watch", "PUT", body)[0] == 400
        code, raw = call(base, "/api/watch", "PUT", {"enabled": True})
        assert code == 200 and json.loads(raw)["mode"] == "quick" and session.watcher is not None
        assert json.loads(call(base, "/api/watch", "PUT", {"enabled": False})[1])["enabled"] is False
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.skipif(sys.platform == "win32", reason="needs SIGINT")
def test_the_command_line_watches_until_ctrl_c(tmp_path):
    project = copy_board(tmp_path, "strip")
    env = dict(os.environ, PYTHONPATH=str(REPO), PYTHONUNBUFFERED="1")
    p = subprocess.Popen([sys.executable, "-m", "cuprum", "run", str(project), "--watch", "--only", "assembly"], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    lines, errors = [], []
    for stream, into in ((p.stdout, lines), (p.stderr, errors)):
        threading.Thread(target=lambda s=stream, out=into: out.extend(s), daemon=True).start()
    try:
        results = lambda: sum(line.startswith("Results: ") for line in lines)
        until(lambda: results() == 1, 60)
        pcb = next(Path(project).glob("*.kicad_pcb"))
        edit(pcb)
        until(lambda: results() == 2, 60)
        p.send_signal(signal.SIGINT)
        assert p.wait(30) == 0
    finally:
        if p.poll() is None:
            p.kill()
    assert any("Watching" in e and "quick run" in e for e in errors)


def test_watch_with_a_machine_format_needs_a_file(tmp_path, capsys):
    from cuprum.__main__ import main
    assert main(["run", str(copy_board(tmp_path, "strip")), "--watch", "--format", "json"]) == 2
    assert "needs -o" in capsys.readouterr().err


# ---------------------------------------------------------------- the Run tab
def test_the_run_tab_shows_the_runs_of_a_save(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    from server_common import login
    session = Session.open(copy_board(tmp_path, "strip"))
    srv = make_server(session, 8960)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with sync.sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(login(base))
            page.wait_for_function("window.cuprum.viewer.board")
            page.click("#tabs button:has-text('Run')")
            page.check("#watch-box")
            page.wait_for_function("document.querySelector('#watch-box')?.checked")
            until(lambda: session.watcher is not None)
            tracks = "Object.values(window.cuprum.viewer.board.copper).flat().map(c => c.d).join('').length"
            before = page.evaluate(tracks)
            edit(session.project.pcb)
            page.wait_for_function("document.querySelector('#counts') !== null", timeout=60000)
            page.wait_for_function(f"({tracks}) !== {before}", timeout=30000)
            assert session.job.finished
            page.reload()                                       # still on after opening the page again
            page.wait_for_function("window.cuprum.viewer.board")
            page.click("#tabs button:has-text('Run')")
            page.wait_for_selector("#watch-box:checked")
            page.uncheck("#watch-box")
            until(lambda: session.watcher is None)
            assert not errors
            browser.close()
    finally:
        session.unwatch()
        srv.shutdown()
        srv.server_close()
