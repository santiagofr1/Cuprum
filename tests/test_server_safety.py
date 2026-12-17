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
