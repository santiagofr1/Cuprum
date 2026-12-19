"""Server safety: Host/Origin/content type (#23), atomic writes (#26), toml conflicts (#27), cancelling a run (#24), forms during a
run (#25), run ids (#29). Headless, on the small board of mini_board.py."""
import http.client
import json
import threading

import pytest

from cuprum.project import find_project
from cuprum.server import BoardStore, make_server
from mini_board import write_mini


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    write_mini(tmp_path / "Mini")
    store = BoardStore()
    srv = make_server(store, 8890)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield store, srv.server_address[1], tmp_path / "Mini"
    srv.shutdown()
    srv.server_close()


def raw(port, method, path, body=None, headers=None, host=True):
    """(status, body bytes) with full control of the headers; Host defaults to the server's own."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    if host is True:
        c.putheader("Host", f"127.0.0.1:{port}")
    elif host:
        c.putheader("Host", host)
    for k, v in (headers or {}).items():
        c.putheader(k, v)
    if body is not None:
        c.putheader("Content-Length", str(len(body)))
    c.endheaders(body)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


JSON = {"Content-Type": "application/json"}


# ---------------------------------------------------------------- #23
def test_foreign_host_is_refused(served):
    _store, port, folder = served
    assert raw(port, "GET", "/api/state", host="evil.example:8890")[0] == 403
    assert raw(port, "GET", "/api/state", host=f"127.0.0.1:{port + 1}")[0] == 403
    assert raw(port, "GET", "/api/state", host=False)[0] == 403
    body = json.dumps({"path": str(folder)}).encode()
    assert raw(port, "POST", "/api/open", body, JSON, host="evil.example")[0] == 403
    assert raw(port, "GET", "/api/state")[0] == 200


def test_origin_must_be_this_server(served):
    _store, port, _folder = served
    assert raw(port, "GET", "/api/state", headers={"Origin": "http://evil.example"})[0] == 403
    assert raw(port, "GET", "/api/state", headers={"Origin": "null"})[0] == 403
    assert raw(port, "GET", "/api/state", headers={"Origin": f"https://127.0.0.1:{port}"})[0] == 403
    assert raw(port, "GET", "/api/state", headers={"Origin": f"http://127.0.0.1:{port}"})[0] == 200
    assert raw(port, "GET", "/api/state", headers={"Origin": f"http://localhost:{port}"})[0] == 200


def test_localhost_host_is_accepted(served):
    _store, port, _folder = served
    assert raw(port, "GET", "/api/state", host=f"localhost:{port}")[0] == 200
    assert raw(port, "GET", "/api/state", host=f"LOCALHOST:{port}")[0] == 200


def test_post_needs_json_content_type(served):
    store, port, folder = served
    body = json.dumps({"path": str(folder)}).encode()
    assert raw(port, "POST", "/api/open", body, {"Content-Type": "text/plain"})[0] == 415
    assert raw(port, "POST", "/api/open", body)[0] == 415
    assert store.state is None
    assert raw(port, "PUT", "/api/config", b"{}", {"Content-Type": "application/x-www-form-urlencoded"})[0] == 415
    assert raw(port, "POST", "/api/open", body, {"Content-Type": "Application/JSON; charset=utf-8"})[0] == 200
    assert store.state is not None


def test_post_without_body_needs_no_content_type(served):
    store, port, folder = served
    raw(port, "POST", "/api/open", json.dumps({"path": str(folder)}).encode(), JSON)
    assert raw(port, "POST", "/api/reload")[0] == 200
    status, _ = raw(port, "POST", "/api/run")
    assert status in (200, 400, 409)                    # whatever the run does, it is not refused for its type


def test_bad_content_length_is_400(served):
    _store, port, _folder = served
    for value in ("abc", "-5"):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.putrequest("POST", "/api/open", skip_accept_encoding=True)
        c.putheader("Content-Length", value)
        c.putheader("Content-Type", "application/json")
        c.endheaders()
        r = c.getresponse()
        assert r.status == 400 and r.getheader("Connection") == "close"
        c.close()


def test_refused_request_closes_the_connection(served):
    _store, port, _folder = served
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("POST", "/api/open", b'{"path": "/x"}', {"Content-Type": "text/plain"})
    r = c.getresponse()
    assert r.status == 415 and r.getheader("Connection") == "close"
    c.close()


def test_page_and_static_still_work(served):
    _store, port, _folder = served
    assert raw(port, "GET", "/")[0] == 200
    assert raw(port, "GET", "/static/viewer.js")[0] == 200
    assert raw(port, "HEAD", "/")[0] == 200


# ---------------------------------------------------------------- #26
def test_write_atomic_content_and_mode(tmp_path):
    from cuprum.files import write_atomic
    f = tmp_path / "a.txt"
    write_atomic(f, "uno\r\ndos\n")
    assert f.read_bytes() == b"uno\r\ndos\n"                  # no newline translation
    f.chmod(0o640)
    write_atomic(f, b"\x00\x01")
    assert f.read_bytes() == b"\x00\x01" and f.stat().st_mode & 0o777 == 0o640
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"]


def test_write_atomic_new_file_uses_the_umask(tmp_path):
    import os
    from cuprum.files import write_atomic
    old = os.umask(0o027)
    try:
        write_atomic(tmp_path / "n.txt", "x")
    finally:
        os.umask(old)
    assert (tmp_path / "n.txt").stat().st_mode & 0o777 == 0o640


def test_write_atomic_keeps_a_symlink(tmp_path):
    from cuprum.files import write_atomic
    real = tmp_path / "real" / "cuprum.toml"
    real.parent.mkdir()
    real.write_text("old")
    link = tmp_path / "cuprum.toml"
    link.symlink_to(real)
    write_atomic(link, "new")
    assert link.is_symlink() and real.read_text() == "new" and not real.is_symlink()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cuprum.toml", "real"]
    assert [p.name for p in real.parent.iterdir()] == ["cuprum.toml"]


def test_write_atomic_failure_keeps_the_old_file(tmp_path, monkeypatch):
    import os
    from cuprum import files
    f = tmp_path / "a.txt"
    f.write_text("old")

    def boom(src, dst):
        raise OSError("disk on fire")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        files.write_atomic(f, "new")
    assert f.read_text() == "old" and [p.name for p in tmp_path.iterdir()] == ["a.txt"]


def test_writers_go_through_write_atomic(tmp_path, monkeypatch):
    from cuprum import config, picker, report, runner
    from cuprum.config import Declared
    project = find_project(write_mini(tmp_path / "Mini"))
    calls = []
    for mod in (config, runner, report, picker):
        monkeypatch.setattr(mod, "write_atomic", lambda path, data, _m=mod: calls.append((_m.__name__, str(path))))
    config.save_toml(tmp_path / "x.toml", Declared(), "Mini")
    runner.save(project, {"id": "20250101-000000-000"})
    monkeypatch.setattr(report, "build", lambda *a, **k: "<html>")
    report.write(project, {}, {}, {})
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    picker.recent_add("Mini", project.pro, project.dir)
    names = [c[0] for c in calls]
    assert names.count("cuprum.runner") == 2 and {"cuprum.config", "cuprum.report", "cuprum.picker"} <= set(names)
    assert {c[1].rsplit("/", 1)[1] for c in calls if c[0] == "cuprum.runner"} == {"20250101-000000-000.json", "latest.json"}


# ---------------------------------------------------------------- helpers for the project-based tests
def call(port, method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    status, out = raw(port, method, path, data, JSON if data is not None else None)
    return status, (json.loads(out) if out else None)


@pytest.fixture
def loaded(served):
    store, port, folder = served
    store.open(find_project(folder))
    return store, port, folder


# ---------------------------------------------------------------- #27
def test_conflict_when_the_toml_changed_outside(loaded):
    store, port, folder = loaded
    toml = folder / "cuprum.toml"
    _, cfg = call(port, "GET", "/api/config")
    assert cfg["toml_revision"] == ""                                      # no file yet
    body = {"environment": {"ambient_c": 30}, "base_revision": cfg["toml_revision"]}
    status, cfg = call(port, "PUT", "/api/config", body)                   # nothing in between: works
    assert status == 200 and cfg["toml_revision"] and "ambient_c = 30" in toml.read_text()
    toml.write_text("[environment]\nambient_c = 55\n")                     # outside edit
    status, out = call(port, "PUT", "/api/config", {"environment": {"ambient_c": 31}, "base_revision": cfg["toml_revision"]})
    assert status == 409 and out["conflict"] and "changed outside this page" in out["error"]
    assert toml.read_text() == "[environment]\nambient_c = 55\n"
    _, fresh = call(port, "GET", "/api/config")
    status, _ = call(port, "PUT", "/api/config", {"environment": {"ambient_c": 31}, "base_revision": fresh["toml_revision"]})
    assert status == 200 and "ambient_c = 31" in toml.read_text()


def test_put_without_base_revision_behaves_as_before(loaded):
    store, port, folder = loaded
    (folder / "cuprum.toml").write_text("[environment]\nambient_c = 55\n")
    assert call(port, "PUT", "/api/config", {"environment": {"ambient_c": 20}})[0] == 200
    assert call(port, "PUT", "/api/config", {"base_revision": 5})[0] == 400


def test_selection_then_form_save_works_and_reports_revisions(loaded):
    store, port, folder = loaded
    _, cfg = call(port, "GET", "/api/config")
    rev = cfg["toml_revision"]
    status, sel = call(port, "PUT", "/api/run-selection", {"checks": ["integrity.drc"]})
    assert status == 200 and sel["previous_revision"] == rev and sel["revision"] != rev
    status, _ = call(port, "PUT", "/api/config", {"environment": {"ambient_c": 33}, "base_revision": sel["revision"]})
    assert status == 200
    assert "integrity.drc" in (folder / "cuprum.toml").read_text()          # the form save kept the selection


def test_outside_edit_then_selection_then_form_save_conflicts(loaded):
    store, port, folder = loaded
    _, cfg = call(port, "GET", "/api/config")
    rev0 = cfg["toml_revision"]
    (folder / "cuprum.toml").write_text("[environment]\nambient_c = 55\n")
    _, sel = call(port, "PUT", "/api/run-selection", {"checks": ["integrity.drc"]})
    assert sel["previous_revision"] != rev0                                 # the web sees the file was not the one it knew
    status, out = call(port, "PUT", "/api/config", {"environment": {"ambient_c": 33}, "base_revision": rev0})
    assert status == 409 and out["conflict"]
    assert "ambient_c = 55" in (folder / "cuprum.toml").read_text()


def test_file_created_or_deleted_in_between_is_a_change(loaded):
    store, port, folder = loaded
    toml = folder / "cuprum.toml"
    _, cfg = call(port, "GET", "/api/config")
    toml.write_text("[environment]\nambient_c = 55\n")                     # created
    assert call(port, "PUT", "/api/config", {"base_revision": cfg["toml_revision"]})[0] == 409
    _, cfg = call(port, "GET", "/api/config")
    toml.unlink()                                                          # deleted
    assert call(port, "PUT", "/api/config", {"base_revision": cfg["toml_revision"]})[0] == 409
    assert not toml.exists()


@pytest.fixture
def browser_page(loaded):
    sync_api = pytest.importorskip("playwright.sync_api")
    _store, port, _folder = loaded
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 900})
        page.goto(f"http://127.0.0.1:{port}")
        page.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=60000)
        yield page
        browser.close()


def test_browser_shows_the_conflict_and_reload_clears_it(loaded, browser_page):
    _store, _port, folder = loaded
    page = browser_page
    page.evaluate("window.cuprum.form.setDeclared(['environment', 'ambient_c'], 40)")
    (folder / "cuprum.toml").write_text("[environment]\nambient_c = 55\n")
    page.click("#save")
    page.wait_for_selector("#conflict-reload")
    assert "changed outside this page" in page.inner_text("#form-status")
    assert page.evaluate("window.cuprum.form.draft.environment.ambient_c") == 40            # the draft stays
    assert "ambient_c = 55" in (folder / "cuprum.toml").read_text()
    page.click("#conflict-reload")
    page.wait_for_function("window.cuprum.form.draft.environment.ambient_c === 55")
    assert page.locator("#conflict-reload").count() == 0 or not page.locator("#conflict-reload").is_visible()


# ---------------------------------------------------------------- #24 cancel a run
def wait_for(cond, seconds=5.0):
    import time
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


@pytest.fixture
def slow(loaded, monkeypatch):
    """The project with two made-up checks: `fake.slow` works for up to 20 s (calling ctx.progress, or `fake.body` when set)
    until cancelled, `fake.quick` returns at once. Only `fake.active` decides which of them is the selected one."""
    import types
    from cuprum.checks import Check, Result, all_checks
    store, port, folder = loaded
    state = types.SimpleNamespace(started=threading.Event(), mode="slow", body=None)

    def run_slow(ctx):
        if state.mode == "slow":
            state.started.set()
            for _ in range(400):
                import time
                time.sleep(0.05)
                if state.body:
                    state.body(ctx)
                else:
                    ctx.progress("working")
        return Result("pass", "done")
    checks = [Check("assembly.slow", "Assembly", "Slow", [], run_slow)] + [c for c in all_checks() if c.id == "history.changes"]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.server"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: checks)
    return types.SimpleNamespace(store=store, port=port, folder=folder, state=state)


def start(fake):
    status, run = call(fake.port, "POST", "/api/run")
    assert status == 200
    return run["id"]


def results_files(store):
    from cuprum.config import results_dir
    folder = results_dir(store.project)
    return sorted(p.name for p in folder.glob("*.json")) if folder.exists() else []


def test_cancel_in_the_middle_of_a_check(slow):
    import time
    run_id = start(slow)
    assert slow.state.started.wait(5)
    t0 = time.time()
    assert call(slow.port, "POST", f"/api/run/{run_id}/cancel") == (200, {"id": run_id, "cancelling": True})
    assert wait_for(lambda: slow.store.run.finished, 3) and time.time() - t0 < 3
    assert results_files(slow.store) == []                                         # neither latest.json nor <id>.json
    assert slow.store.state.results is None
    assert call(slow.port, "POST", f"/api/run/{run_id}/cancel")[0] == 409           # finished
    slow.state.mode = "quick"                                                       # a new run starts afterwards
    second = start(slow)
    assert wait_for(lambda: slow.store.run.finished, 10) and second
    assert "latest.json" in results_files(slow.store)


def test_cancel_unknown_run_is_404(slow):
    assert call(slow.port, "POST", "/api/run/20000101-000000/cancel")[0] == 404
    start(slow)
    assert call(slow.port, "POST", "/api/run/nope/cancel")[0] == 404
    run_id = slow.store.run.id
    call(slow.port, "POST", f"/api/run/{run_id}/cancel")
    assert wait_for(lambda: slow.store.run.finished, 3)


def test_cancel_kills_the_child_process(slow, tmp_path):
    import os
    pidfile = tmp_path / "pid"
    slow.state.body = lambda ctx: ctx.run_process(["sh", "-c", f"echo $$ > {pidfile}; sleep 30"], 60)
    run_id = start(slow)
    assert wait_for(pidfile.exists, 5)
    assert wait_for(lambda: pidfile.read_text().strip(), 2)
    pid = int(pidfile.read_text())
    os.kill(pid, 0)                                                                 # alive
    call(slow.port, "POST", f"/api/run/{run_id}/cancel")
    assert wait_for(lambda: slow.store.run.finished, 3)

    def gone():
        try:
            os.kill(pid, 0)
            return False
        except ProcessLookupError:
            return True
    assert wait_for(gone, 3)


def test_run_process_times_out_and_does_not_deadlock_on_full_pipes(loaded):
    import subprocess
    import threading as th
    from cuprum.runner import make_context
    store, _port, _folder = loaded
    ctx = make_context(store.project, store.state.run_input())
    p = ctx.run_process(["sh", "-c", "head -c 2000000 /dev/zero; head -c 2000000 /dev/zero >&2"], 20)
    assert p.returncode == 0 and len(p.stdout) == 2000000 and len(p.stderr) == 2000000
    with pytest.raises(subprocess.TimeoutExpired):
        ctx.run_process(["sleep", "30"], 0.3)
    ctx.cancel = th.Event()
    ctx.cancel.set()
    from cuprum.checks.context import Cancelled
    with pytest.raises(Cancelled):
        ctx.run_process(["sleep", "30"], 30)


def test_cancel_inside_conjugate_gradients():
    import numpy as np
    import scipy.sparse as sp
    from cuprum.checks.context import Cancelled
    from cuprum.solvers.linear import solve_spd
    n = 40
    one = sp.diags([-np.ones(n - 1), 2 * np.ones(n), -np.ones(n - 1)], [-1, 0, 1])
    A = (sp.kronsum(one, one).tocsr() + 0.01 * sp.identity(n * n)).tocsr()
    b = np.ones(n * n)
    calls = []

    def stop():
        calls.append(1)
        if len(calls) > 3:
            raise Cancelled()
    with pytest.raises(Cancelled):
        solve_spd(A, b, 0, 1e-12, stop=stop)                  # threshold 0: conjugate gradients
    assert len(calls) == 4
    calls.clear()
    solve_spd(A, b, 10 ** 9, 1e-12, stop=lambda: calls.append(1))   # direct: called once before it
    assert calls == [1]


def test_browser_cancel_button(slow, browser_page):
    page = browser_page
    slow.state.mode = "quick"
    page.locator("#tabs button", has_text="Run").click()
    page.click("#run-btn")
    page.wait_for_selector("#report-open")                                          # a first result to keep
    first = page.evaluate("fetch('/api/results/latest').then(r => r.json()).then(j => j.id)")
    slow.state.mode = "slow"
    slow.state.started.clear()
    page.click("#run-btn")
    page.wait_for_selector("#cancel-btn:not([disabled])")                              # enabled once the run id is known
    assert slow.state.started.wait(5)
    page.click("#cancel-btn")
    assert page.evaluate("(() => { const b = document.querySelector('#cancel-btn'); return !b || b.disabled })()")   # in one step: it may go away
    page.wait_for_function("document.querySelector('#run-msg') && document.querySelector('#run-msg').textContent === 'Run cancelled'")
    assert page.locator("#cancel-btn").count() == 0
    assert page.locator("#report-open").count() == 1                                # the previous results stay
    assert page.evaluate("fetch('/api/results/latest').then(r => r.json()).then(j => j.id)") == first


def test_cancel_takes_a_click_while_progress_arrives(slow, browser_page):
    """A hand holds the button about 100 ms; messages come every 50 ms and must not replace the button meanwhile."""
    page = browser_page
    page.locator("#tabs button", has_text="Run").click()
    page.click("#run-btn")
    page.wait_for_selector("#cancel-btn:not([disabled])")
    assert slow.state.started.wait(5)
    page.wait_for_function("document.querySelector('#run-msg')?.textContent.includes('working')")
    box = page.locator("#cancel-btn").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(150)
    page.mouse.up()
    page.wait_for_function("document.querySelector('#run-msg')?.textContent === 'Run cancelled'", timeout=5000)


# ---------------------------------------------------------------- #25 forms during a run
@pytest.fixture
def busy(loaded):
    """The project after one quick run (so there is a report), with the store lock held by another thread and a run active."""
    import types
    store, port, folder = loaded
    assert call(port, "POST", "/api/run")[0] == 200
    assert wait_for(lambda: store.run.finished, 60)
    held, release = threading.Event(), threading.Event()

    def hold():
        with store.lock:
            held.set()
            release.wait(60)
    t = threading.Thread(target=hold)
    t.start()
    assert held.wait(5)
    real = store.run
    store.run = types.SimpleNamespace(finished=False, id="x")
    yield types.SimpleNamespace(store=store, port=port, folder=folder, release=release)
    store.run = real
    release.set()
    t.join()


FREE = {"currents": [{"name": "c", "net": "/A", "fault_amps": 0,
                      "injections": [{"pad": "J1.1", "amps": 1}, {"x": 20, "y": 8, "layer": "F.Cu", "amps": -1}]}]}


def timed(fn):
    import time
    t0 = time.time()
    out = fn()
    assert time.time() - t0 < 1
    return out


def test_forms_answer_while_a_run_holds_the_lock(busy):
    port, folder = busy.port, busy.folder
    status, cfg = timed(lambda: call(port, "GET", "/api/config"))
    assert status == 200 and "toml_revision" in cfg
    assert timed(lambda: call(port, "GET", "/api/infer"))[0] == 200
    assert timed(lambda: raw(port, "GET", "/api/report"))[0] == 200
    status, _ = timed(lambda: call(port, "PUT", "/api/config", {"environment": {"ambient_c": 41}}))
    assert status == 200 and "ambient_c = 41" in (folder / "cuprum.toml").read_text()
    pads = {"currents": [{"name": "p", "net": "/A", "fault_amps": 0,
                          "injections": [{"pad": "J1.1", "amps": 1}, {"pad": "R1.1", "amps": -1}]}]}
    assert timed(lambda: call(port, "PUT", "/api/config", pads))[0] == 200          # pads need no pcbnew


def test_a_free_point_needs_the_board_and_waits_for_the_run(busy):
    status, out = timed(lambda: call(busy.port, "PUT", "/api/config", FREE))
    assert status == 409 and "free point cannot be checked while a run is in progress" in out["error"]
    assert not (busy.folder / "cuprum.toml").exists() or "currents" not in (busy.folder / "cuprum.toml").read_text()
    busy.release.set()
    busy.store.run = None
    assert wait_for(lambda: call(busy.port, "PUT", "/api/config", FREE)[0] == 200, 10)


def test_without_a_run_the_form_waits_for_the_board_to_be_reloaded(busy):
    busy.store.run = None                                                      # another request is reloading the board
    out = []
    t = threading.Thread(target=lambda: out.append(call(busy.port, "GET", "/api/config")[0]))
    t.start()
    t.join(0.5)
    assert t.is_alive() and not out
    busy.release.set()
    t.join(10)
    assert out == [200]


def test_report_is_built_from_the_results_on_disk(busy):
    """A run that is ending has written latest.json before the state knows: the report must not go back to the old results."""
    folder = busy.folder / "cuprum-results"
    newer = json.loads((folder / "latest.json").read_text())
    newer["id"] = "20990101-000000-000"
    (folder / "latest.json").write_text(json.dumps(newer))
    (folder / "report.html").unlink()
    assert newer["id"] not in busy.store.state.results.decode()
    busy.store.report_html()
    assert newer["id"] in (folder / "report.html").read_text()


def test_a_free_point_with_cached_copper_is_checked_during_a_run(busy):
    st = busy.store.state
    from shapely.geometry import box
    st.copper[("/A", "F.Cu")] = box(10, 7, 30, 9)                  # as if computed before
    assert timed(lambda: call(busy.port, "PUT", "/api/config", FREE))[0] == 200
    bad = {"currents": [dict(FREE["currents"][0], injections=[{"pad": "J1.1", "amps": 1},
                                                              {"x": 20, "y": 15, "layer": "F.Cu", "amps": -1}])]}
    status, out = timed(lambda: call(busy.port, "PUT", "/api/config", bad))
    assert status == 400 and out["errors"]


# ---------------------------------------------------------------- #29 run ids
def test_new_run_id_never_repeats_and_always_sorts_after(tmp_path):
    from cuprum import runner
    ids = [runner.new_run_id(tmp_path) for _ in range(300)]
    assert len(set(ids)) == 300 and ids == sorted(ids)
    assert all(len(i) == len("20260101-120000-123") and i[8] == "-" and i[15] == "-" for i in ids)


def test_new_run_id_skips_a_name_that_exists(tmp_path, monkeypatch):
    from datetime import datetime
    from cuprum import runner

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2030, 1, 1, 12, 0, 0, 5000)
    monkeypatch.setattr(runner, "datetime", Frozen)
    monkeypatch.setattr(runner, "_last_id", "")
    (tmp_path / "20300101-120000-005.json").write_text("{}")
    (tmp_path / "20300101-120000-006.json").write_text("{}")
    assert runner.new_run_id(tmp_path) == "20300101-120000-007"
    assert runner.new_run_id(tmp_path) == "20300101-120000-008"          # the clock has not moved: still after the last one


def test_two_runs_in_one_second_make_two_files_and_history_compares_them(slow):
    import json
    from cuprum.config import results_dir
    slow.state.mode = "quick"
    first = start(slow)
    assert wait_for(lambda: slow.store.run.finished, 20)
    second = start(slow)
    assert wait_for(lambda: slow.store.run.finished and slow.store.run.id == second, 20)
    assert first != second and first[:15] <= second[:15]
    folder = results_dir(slow.store.project)
    assert (folder / f"{first}.json").exists() and (folder / f"{second}.json").exists()
    latest = json.loads((folder / "latest.json").read_bytes())
    assert latest["id"] == second == json.loads((folder / f"{second}.json").read_text())["id"]
    history = next(r for r in latest["checks"] if r["id"] == "history.changes")
    assert history["data"]["previous"] == first


def test_history_reads_old_and_new_names(slow):
    import json
    from cuprum.config import results_dir
    from cuprum.runner import run_all
    slow.state.mode = "quick"
    store = slow.store
    folder = results_dir(store.project)
    folder.mkdir(parents=True, exist_ok=True)
    row = {"id": "assembly.slow", "group": "Assembly", "title": "Slow", "status": "pass", "elapsed_s": 1.0, "findings": []}
    for name in ("20260101-120000", "20260101-120000-500", "20260101-120001"):
        (folder / f"{name}.json").write_text(json.dumps({"id": name, "checks": [row]}))
    res = run_all(store.project, store.state.run_input())
    history = next(r for r in res["checks"] if r["id"] == "history.changes")
    assert history["data"]["previous"] == "20260101-120001"               # old names sort before newer ones, in order
    assert "2026-01-01 12:00:01" in history["summary"]
    from cuprum.checks.history import last_ran
    assert last_ran(store.project, ["assembly.slow"], "20260101-120000-500")["assembly.slow"][0] == "20260101-120000"


def test_run_state_id_is_the_file_name(slow):
    import json
    from cuprum.config import results_dir
    slow.state.mode = "quick"
    run_id = start(slow)
    assert slow.store.run.id == run_id
    assert wait_for(lambda: slow.store.run.finished, 20)
    folder = results_dir(slow.store.project)
    assert json.loads((folder / "latest.json").read_bytes())["id"] == run_id and (folder / f"{run_id}.json").exists()
