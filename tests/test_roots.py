"""CUPRUM_ROOTS, CUPRUM_BIND and CUPRUM_COMMIT: what a container needs from the code (#90)."""
import os

import pytest

from cuprum import picker, report
from cuprum.project import ProjectError, find_project
from cuprum.api.http import make_server
from cuprum.session import Session
from mini_board import write_mini
from server_common import AUTH


@pytest.fixture
def shared(tmp_path, monkeypatch):
    root = tmp_path / "shared"
    write_mini(root / "A")
    (root / "sub").mkdir()
    write_mini(tmp_path / "outside" / "B")
    monkeypatch.setenv("CUPRUM_ROOTS", str(root))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return root, tmp_path


def test_browse_starts_at_the_first_root_and_has_no_parent_above_it(shared):
    root, _ = shared
    d = picker.browse()
    assert d["dir"] == str(root.resolve()) and d["parent"] is None
    assert [e["name"] for e in d["entries"]] == ["A", "sub"]
    assert picker.browse(root / "A")["parent"] == str(root.resolve())


def test_paths_outside_are_403(shared):
    root, tmp = shared
    for bad in (tmp / "outside", root / ".." / "outside", "/", root.parent):
        with pytest.raises(picker.PickerError) as e:
            picker.browse(bad)
        assert e.value.status == 403 and "Outside the folders shared" in str(e.value)
    with pytest.raises(picker.PickerError) as e:
        picker.search("B", tmp / "outside")
    assert e.value.status == 403


def test_a_symlink_that_escapes_is_refused_and_hidden(shared):
    root, tmp = shared
    (root / "escape").symlink_to(tmp / "outside")
    assert "escape" not in [e["name"] for e in picker.browse()["entries"]]
    with pytest.raises(picker.PickerError) as e:
        picker.browse(root / "escape")
    assert e.value.status == 403
    assert picker.search("B")["results"] == []
    with pytest.raises(ProjectError):
        find_project(root / "escape")


def test_search_and_open_inside_work(shared):
    root, _ = shared
    assert [r["name"] for r in picker.search("A")["results"]] == ["Mini"]
    assert find_project(root / "A").name == "Mini"


def test_open_outside_is_403_over_http(shared):
    import http.client
    import json
    _root, tmp = shared
    srv = make_server(Session(), 8895, host="127.0.0.1")
    import threading
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        c.request("POST", "/api/open", json.dumps({"path": str(tmp / "outside" / "B")}), {"Content-Type": "application/json", **AUTH})
        r = c.getresponse()
        r.read()
        assert r.status == 403
        c.request("GET", "/api/browse?dir=" + str(tmp / "outside"), headers=AUTH)
        assert c.getresponse().status == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_without_the_variable_nothing_changes(tmp_path, monkeypatch):
    monkeypatch.delenv("CUPRUM_ROOTS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    write_mini(tmp_path / "X")
    assert picker.browse()["dir"] == str(tmp_path.resolve())
    assert picker.browse("/")["parent"] is None and picker.browse(tmp_path / "X")["parent"] == str(tmp_path.resolve())
    assert find_project(tmp_path / "X").name == "Mini"


def test_bind_address(monkeypatch):
    monkeypatch.delenv("CUPRUM_BIND", raising=False)
    srv = make_server(Session(), 8896)
    assert srv.server_address[0] == "127.0.0.1"
    srv.server_close()
    monkeypatch.setenv("CUPRUM_BIND", "0.0.0.0")
    busy = make_server(Session(), 8897)
    assert busy.server_address[0] == "0.0.0.0"
    with pytest.raises(OSError):                       # in a container a busy port is an error: no other is tried
        make_server(Session(), busy.server_address[1])
    busy.server_close()
    explicit = make_server(Session(), 8898, host="127.0.0.1")
    assert explicit.server_address[0] == "127.0.0.1"
    explicit.server_close()


def test_commit_variable(monkeypatch):
    monkeypatch.setenv("CUPRUM_COMMIT", "abc1234")
    report.git_commit.cache_clear()
    assert report.git_commit() == "abc1234"
    monkeypatch.delenv("CUPRUM_COMMIT")
    report.git_commit.cache_clear()
    assert report.git_commit() != "abc1234"
    report.git_commit.cache_clear()
