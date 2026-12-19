"""Project picker backend: browse, search, recent list and /api/open (HOME is always a tmp folder)."""
import json
import os
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from cuprum import picker
from cuprum.server import BoardStore, make_server

BOARDS = Path(os.environ.get("CUPRUM_BOARDS", "~/Git/cargaelectronica")).expanduser()


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("(kicad_project)")
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    touch(h / "work" / "Alpha" / "Alpha.kicad_pro")
    touch(h / "work" / "Alpha" / "Alpha-backups" / "Alpha-old.kicad_pro")
    touch(h / "code" / "proj_beta" / "board.kicad_pro")
    touch(h / ".hidden" / "Secret" / "Secret.kicad_pro")
    touch(h / "node_modules" / "pkg" / "Alpha_in_modules.kicad_pro")
    touch(h / "a" / "b" / "c" / "d" / "e" / "f" / "g" / "h" / "i" / "Deep.kicad_pro")   # depth 9: out of reach
    touch(h / "a" / "b" / "c" / "d" / "e" / "f" / "g" / "h" / "Shallow.kicad_pro")      # depth 8
    (h / "plain").mkdir()
    (h / "notes.txt").write_text("x")
    monkeypatch.setenv("HOME", str(h))
    return h


@pytest.fixture
def server(home):
    store = BoardStore()
    srv = make_server(store, 8880)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield store, base
    srv.shutdown()
    srv.server_close()


def call(base, path, method="GET", body=None):
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_browse(home):
    d = picker.browse()
    assert d["dir"] == str(home.resolve()) and d["parent"] == str(home.resolve().parent)
    names = [e["name"] for e in d["entries"]]
    assert names == ["a", "code", "node_modules", "plain", "work"]          # sorted, hidden omitted, no loose files
    assert {e["name"]: e["has_project"] for e in d["entries"]}["a"] is False
    work = picker.browse(home / "work" / "Alpha")
    assert [(e["name"], e["kind"]) for e in work["entries"]] == [("Alpha-backups", "dir"), ("Alpha.kicad_pro", "project")]
    assert picker.browse(home / "work")["entries"][0] == {"name": "Alpha", "path": str((home / "work" / "Alpha").resolve()),
                                                          "kind": "dir", "has_project": True}
    assert ".hidden" in [e["name"] for e in picker.browse(home, hidden=True)["entries"]]


def test_browse_symlink_and_errors(home, server):
    (home / "link").symlink_to(home / "code")
    assert picker.browse(home / "link")["dir"] == str((home / "code").resolve())
    locked = home / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        status, body = call(server[1], "/api/browse?dir=" + urllib.parse.quote(str(locked)))
        assert status == 403 and "error" in body
    finally:
        locked.chmod(0o755)
    assert call(server[1], "/api/browse?dir=/nonexistent-dir-xyz")[0] == 404


def test_search(home, server):
    found = lambda q, **kw: [r["name"] for r in picker.search(q, **kw)["results"]]
    assert found("alpha") == ["Alpha"]                  # not the backup, not node_modules, not hidden
    assert found("proj_beta") == ["board"]              # matches the parent folder name
    assert found("secret") == []
    assert found("Shallow") == ["Shallow"] and found("Deep") == []
    assert found("alpha", root=home / "code") == []
    assert picker.search("")["results"] == []
    status, body = call(server[1], "/api/search?q=beta&root=" + urllib.parse.quote(str(home)))
    assert status == 200 and body["results"][0]["pro"].endswith("board.kicad_pro") and body["truncated"] is False


def test_search_truncates(home, monkeypatch):
    for i in range(205):
        touch(home / "many" / f"p{i}" / f"p{i}.kicad_pro")
    res = picker.search("p", root=home / "many")
    assert len(res["results"]) == 200 and res["truncated"] is True


def test_recent_order_max_remove(home, server):
    store, base = server
    assert call(base, "/api/recent") == (200, [])
    for i in range(17):
        pro = touch(home / "r" / f"P{i}" / f"P{i}.kicad_pro")
        picker.recent_add(f"P{i}", pro, pro.parent)
        time.sleep(0.002)
    rec = call(base, "/api/recent")[1]
    assert len(rec) == 15 and rec[0]["name"] == "P16" and rec[-1]["name"] == "P2" and all(r["exists"] for r in rec)
    old = home / "r" / "P5" / "P5.kicad_pro"
    picker.recent_add("P5", old, old.parent)                # reopening moves it to the top
    assert call(base, "/api/recent")[1][0]["name"] == "P5"
    gone = home / "r" / "P7" / "P7.kicad_pro"
    gone.unlink()
    row = next(r for r in call(base, "/api/recent")[1] if r["name"] == "P7")
    assert row["exists"] is False
    status, rec = call(base, "/api/recent?pro=" + urllib.parse.quote(str(gone)), "DELETE")
    assert status == 200 and all(r["name"] != "P7" for r in rec) and len(rec) == 14
    assert (home / ".config" / "cuprum" / "recent.json").exists()


@pytest.mark.skipif(not (BOARDS / "Control" / "Control.kicad_pcb").exists(), reason="boards not found")
def test_open_and_busy(home, server):
    store, base = server
    shutil.copytree(BOARDS / "Control", home / "Control", ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    assert call(base, "/api/state") == (200, {"project": None})
    assert call(base, "/api/board")[0] == 409 and call(base, "/api/config")[0] == 409
    status, body = call(base, "/api/open", "POST", {"path": str(home / "nope")})
    assert status == 400 and "Does not exist" in body["error"]
    status, body = call(base, "/api/open", "POST", {"path": str(home / "plain")})
    assert status == 400 and "No .kicad_pcb" in body["error"]
    status, body = call(base, "/api/open", "POST", {"path": str(home / "Control")})
    assert status == 200 and body["project"]["name"] == "Control" and body["board"]["project"] == "Control" and body["board"]["pads"]
    state = call(base, "/api/state")[1]["project"]
    assert state == {"name": "Control", "dir": str(home / "Control"), "pro": str(home / "Control" / "Control.kicad_pro")}
    assert call(base, "/api/recent")[1][0]["name"] == "Control"
    assert call(base, "/api/board")[0] == 200 and call(base, "/api/checks")[0] == 200
    store.run = SimpleNamespace(finished=False)            # a run is in progress: switching is refused
    status, body = call(base, "/api/open", "POST", {"path": str(home / "Control")})
    assert status == 409 and "run" in body["error"]
    assert call(base, "/api/state")[1]["project"]["name"] == "Control"
    store.run = None
