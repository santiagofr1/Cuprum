"""The HTTP API (cuprum/api): the session token and the other rules of who may talk to it, and its published OpenAPI,
which is checked against what the routes really answer."""
import gzip
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from boards_common import copy_board
from cuprum.api import models
from cuprum.api.http import make_server
from cuprum.api.security import session_token
from cuprum.session import Session
from mini_board import write_mini
from server_common import AUTH, TOKEN
from test_server_safety import JSON, raw

ROOT = Path(__file__).resolve().parent.parent


def serve(session, **options):
    srv = make_server(session, 8960, **options)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def stop(srv):
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    write_mini(tmp_path / "Mini")
    session = Session.open(tmp_path / "Mini")
    srv, port = serve(session)
    yield srv, port
    stop(srv)


def get(port, path, headers=None, method="GET"):
    """(status, {header: value}, body), sending only the headers given."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request(method, path, headers=headers or {})
    r = c.getresponse()
    out = r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    c.close()
    return out


# ---------------------------------------------------------------- the token
def test_every_route_needs_the_token(served):
    srv, port = served
    spec = srv.app.openapi()
    routes = [(method.upper(), re.sub(r"\{\w+\}", "x", path)) for path, ops in spec["paths"].items() for method in ops]
    assert len(routes) >= 20
    for method, path in routes + [("GET", "/openapi.json"), ("GET", "/nope"), ("GET", "/api"), ("HEAD", "/api/state"),
                                  ("OPTIONS", "/api/state"), ("POST", "/"), ("GET", "/static"), ("GET", "//api/state")]:
        assert raw(port, method, path, auth=False)[0] == 401, (method, path)


def test_what_is_and_is_not_a_token(served):
    _srv, port = served
    assert get(port, "/api/state", AUTH)[0] == 200
    assert get(port, "/api/state", {"Authorization": f"Token {TOKEN}"})[0] == 200
    for value in (f"Bearer {TOKEN}", TOKEN, "token ", f"token {TOKEN}x", f"token {TOKEN[:-1]}", "token \xe9\xe9"):
        assert get(port, "/api/state", {"Authorization": value})[0] == 401, value
    assert get(port, "/api/state", {"Cookie": f"a=1; cuprum_token_{port}={TOKEN}; b=2"})[0] == 200
    assert get(port, "/api/state", {"Cookie": f"cuprum_token_{port}=wrong"})[0] == 401
    assert get(port, "/api/state", {"Cookie": f"cuprum_token_{port + 1}={TOKEN}"})[0] == 401
    assert get(port, f"/api/state?token={TOKEN}")[0] == 401           # in an address it only logs a browser in


def test_the_address_logs_the_browser_in(served):
    srv, port = served
    assert srv.url == f"http://127.0.0.1:{port}/?token={TOKEN}"
    status, headers, _ = get(port, f"/?token={TOKEN}&a=1")
    assert status == 303 and headers["location"] == "/?a=1" and headers["referrer-policy"] == "no-referrer"
    cookie = headers["set-cookie"]
    assert cookie == f"cuprum_token_{port}={TOKEN}; Path=/; HttpOnly; SameSite=Strict"
    assert get(port, "/api/state", {"Cookie": cookie.split(";")[0]})[0] == 200
    status, headers, _ = get(port, "/?token=wrong-token")
    assert status == 401 and "set-cookie" not in headers
    assert get(port, "/")[0] == 200 and get(port, "/static/dist/app.js")[0] == 200       # the files of the page are public


def test_two_instances_have_their_own_token_and_cookie(served, monkeypatch):
    _srv, port = served
    monkeypatch.delenv("CUPRUM_BIND", raising=False)    # set in the image: then a busy port is an error, not tried further
    other, port2 = serve(Session(), token="the-other-token")
    try:
        assert port2 != port
        cookie = get(port2, "/?token=the-other-token")[1]["set-cookie"]
        assert cookie.startswith(f"cuprum_token_{port2}=")
        both = f"cuprum_token_{port}={TOKEN}; cuprum_token_{port2}=the-other-token"    # a browser sends both to both
        assert get(port, "/api/state", {"Cookie": both})[0] == 200
        assert get(port2, "/api/state", {"Cookie": both})[0] == 200
        assert get(port2, "/api/state", AUTH)[0] == 401
    finally:
        stop(other)


def test_token_is_random_unless_fixed(monkeypatch):
    monkeypatch.delenv("CUPRUM_TOKEN")
    a, b = session_token(), session_token()
    assert a != b and len(a) >= 40
    monkeypatch.setenv("CUPRUM_TOKEN", "")                          # compose passes it empty when it is not set
    assert len(session_token()) >= 40
    monkeypatch.setenv("CUPRUM_TOKEN", "fixed-for-compose")
    assert session_token() == "fixed-for-compose"
    for bad in ("short", "with space in it", "semi;colon-token", "\xe9" * 12):
        with pytest.raises(ValueError):
            session_token(bad)


def test_tokens_are_compared_in_constant_time(served, monkeypatch):
    import hmac
    _srv, port = served
    seen = []
    real = hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: seen.append(1) or real(a, b))
    get(port, "/api/state", AUTH)
    get(port, "/api/state", {"Cookie": f"cuprum_token_{port}=nope"})
    get(port, f"/?token={TOKEN}")
    assert len(seen) == 3


@pytest.mark.skipif(os.name == "nt", reason="sends SIGINT")
def test_the_token_is_printed_once_at_start_and_never_logged(tmp_path):
    write_mini(tmp_path / "Mini")
    env = {k: v for k, v in os.environ.items() if k != "CUPRUM_TOKEN"} | {"HOME": str(tmp_path), "PYTHONPATH": str(ROOT)}
    proc = subprocess.Popen([sys.executable, "-m", "cuprum", str(tmp_path / "Mini"), "--no-browser", "--port", "8970"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=tmp_path)
    try:
        found = re.fullmatch(r"Cuprum: http://127\.0\.0\.1:(\d+)/\?token=([\w-]{40,})\n", proc.stdout.readline())
        assert found, proc.stderr.read() if proc.poll() is not None else "no address"
        port, token = int(found[1]), found[2]
        auth = {"Authorization": f"token {token}"}
        assert get(port, f"/?token={token}")[0] == 303
        assert get(port, "/api/state", auth)[0] == 200
        assert get(port, "/api/results/latest", auth)[0] == 404
        assert get(port, f"/nope?token={token}", auth)[0] == 404
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.sock = __import__("socket").create_connection(("127.0.0.1", port))
        c.sock.sendall(f"GARBAGE ?token={token}\r\n\r\n".encode())          # what the server cannot read, it warns about
        c.sock.recv(1000)
        c.close()
    finally:
        proc.send_signal(signal.SIGINT)
        try:
            out, err = proc.communicate(timeout=20)
        finally:
            proc.kill()
    assert proc.returncode == 0, err
    assert token not in out and token not in err and "Traceback" not in err


# ---------------------------------------------------------------- the other rules (test_server_safety.py has more)
def test_host_and_origin_rules_hold_for_every_address(served):
    _srv, port = served
    for path in ("/", f"/?token={TOKEN}", "/static/dist/app.js", "/openapi.json"):
        assert get(port, path, {"Host": "evil.example", **AUTH})[0] == 403, path
        assert get(port, path, {"Origin": "http://evil.example", **AUTH})[0] == 403, path


def test_a_body_without_a_length_must_be_json_too(served):
    _srv, port = served
    # in one send: refused before its body is read, a body sent after the headers can meet a closed connection
    head = "".join(f"{k}: {v}\r\n" for k, v in {"Host": f"127.0.0.1:{port}", "Content-Type": "text/plain",
                                                 "Transfer-Encoding": "chunked", **AUTH}.items())
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(f'POST /api/open HTTP/1.1\r\n{head}\r\ne\r\n{{"path": "/x"}}\r\n0\r\n\r\n'.encode())
        assert s.makefile("rb").readline().split()[1] == b"415"
    assert raw(port, "DELETE", "/api/recent", b"x=1", {"Content-Type": "text/plain"})[0] == 415


def test_answers_are_not_cached_and_head_has_no_body(served):
    _srv, port = served
    for path in ("/", "/api/state", "/api/board"):
        status, headers, body = get(port, path, AUTH)
        assert status == 200 and headers["cache-control"] == "no-store" and body
        status, headers, empty = get(port, path, AUTH, method="HEAD")
        assert status == 200 and empty == b"" and int(headers["content-length"]) == len(body)


# ---------------------------------------------------------------- the OpenAPI
def test_openapi_is_complete_and_there_are_no_docs_pages(served):
    _srv, port = served
    status, _, body = get(port, "/openapi.json", AUTH)
    spec = json.loads(body)
    assert status == 200 and spec["info"]["title"] == "Cuprum"
    schemas = spec["components"]["schemas"]
    for ref in re.findall(r'"\$ref": *"([^"]+)"', body.decode()):
        assert ref.startswith("#/components/schemas/") and ref.rsplit("/", 1)[1] in schemas, ref
    assert {"Board", "Run", "Settings", "DeclaredSettings", "ProgressEvent", "CheckEvent", "DoneEvent"} <= set(schemas)
    ids = [op["operationId"] for ops in spec["paths"].values() for op in ops.values()]
    assert len(ids) == len(set(ids)) and not any(path.startswith("/static") or path == "/" for path in spec["paths"])
    for page in ("/docs", "/redoc", "/docs/oauth2-redirect"):
        assert get(port, page, AUTH)[0] == 404


def check(model, value):
    TypeAdapter(model).validate_python(value)


@pytest.mark.parametrize("board", ["strip", "tree", "heat", "flyback"])
def test_answers_are_what_the_openapi_says(board, tmp_path, monkeypatch):
    """Real answers against the models of the schema, which forbid keys they do not name."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = copy_board(tmp_path, board)
    srv, port = serve(Session())

    def call(model, method, path, body=None, status=200, headers=None):
        data = None if body is None else json.dumps(body).encode()
        got, out = raw(port, method, path, data, {**(JSON if data is not None else {}), **(headers or {})})
        assert got == status, (method, path, got, out[:500])
        value = json.loads(out)
        check(model, value)
        return value
    try:
        call(models.Error, "GET", "/api/board", status=409)
        call(models.Opened, "POST", "/api/open", {"path": str(folder)})
        call(models.AppState, "GET", "/api/state")
        call(list[models.Recent], "GET", "/api/recent")
        call(models.Folder, "GET", f"/api/browse?dir={tmp_path}")
        call(models.Search, "GET", f"/api/search?q={board}&root={tmp_path}")
        plain = call(models.Board, "GET", "/api/board")
        call(models.Board, "POST", "/api/reload")
        status, packed = raw(port, "GET", "/api/board", headers={"Accept-Encoding": "gzip"})
        assert status == 200 and json.loads(gzip.decompress(packed)) == plain
        config = call(models.Settings, "GET", "/api/config")
        call(models.Settings, "PUT", "/api/config", dict(config["declared"], base_revision=config["toml_revision"]))
        call(models.Errors, "PUT", "/api/config", {"environment": {"ambient_c": "hot"}}, status=400)
        call(models.Error, "PUT", "/api/config", {"base_revision": "old"}, status=409)
        call(models.Inference, "GET", "/api/infer")
        call(list[models.PlannedCheck], "GET", "/api/checks")
        call(models.SavedSelection, "PUT", "/api/run-selection", {"checks": None})

        run_id = call(models.Started, "POST", "/api/run")["id"]
        status, stream = raw(port, "GET", f"/api/run/{run_id}/events")
        assert status == 200
        by_name = {"progress": models.ProgressEvent, "check": models.CheckEvent, "done": models.DoneEvent}
        events = re.findall(r"^event: (\w+)\ndata: (.*)$", stream.decode(), re.M)
        for name, data in events:
            check(by_name[name], json.loads(data))
        assert events[0][0] == "progress" and events[-1][0] == "done" and "error" not in events[-1][1]

        call(list[models.RunInfo], "GET", "/api/results")
        run = call(models.Run, "GET", "/api/results/latest")
        call(models.Run, "GET", f"/api/results/{run_id}")
        summary = call(models.RunSummary, "GET", f"/api/results/{run_id}/summary")
        call(models.Findings, "GET", f"/api/results/{run_id}/findings?limit=1000")
        call(models.Error, "GET", f"/api/results/{run_id}/findings?offset=-1", status=400)
        call(models.Error, "GET", f"/api/results/{run_id}/findings?limit=many", status=400)
        call(models.Error, "GET", "/api/results/20000101-000000", status=404)
        call(models.Error, "POST", f"/api/run/{run_id}/cancel", status=409)
        pictures = [o["id"] for r in summary["checks"] for o in r["overlays"] if "file" in o]
        if pictures:
            from urllib.parse import quote
            status, png = raw(port, "GET", f"/api/results/{run_id}/maps/{quote(pictures[0], safe='')}")
            assert status == 200 and png.startswith(b"\x89PNG")
            url = f"/api/results/{run_id}/maps/{quote(pictures[0], safe='')}"
            status, other = raw(port, "GET", url + "?min=0&max=1e6")          # the same values over another scale
            assert status == 200 and other.startswith(b"\x89PNG") and other != png
            call(models.Error, "GET", url + "?min=0", status=400)
            call(models.Error, "GET", url + "?min=0&max=inf", status=400)
        for table in ("findings", "vias", "drops", "temperatures"):
            status, out = raw(port, "GET", f"/api/results/{run_id}/export/{table}.csv")
            if status == 200:
                assert out.decode("utf-8").startswith("run,"), table
            else:                                                             # a check of this table did not run
                assert status == 404 and table != "findings", (table, out)
                check(models.Error, json.loads(out))
        call(models.Error, "GET", f"/api/results/{run_id}/export/nothing.csv", status=404)
        call(models.Error, "GET", "/api/results/20000101-000000/export/findings.csv", status=404)
        assert raw(port, "GET", "/api/report")[0] == 200 and run["checks"]
        if board == "strip":
            call(models.Resistance, "POST", "/api/resistance", {"a": "J1.1", "b": "J2.1"})
        call(list[models.Recent], "DELETE", "/api/recent?pro=nothing")
    finally:
        stop(srv)


def test_stopping_ends_an_open_stream_of_events(tmp_path, monkeypatch, capfd):
    """Ctrl-C during a run: the server leaves at once and quietly, though the run has not finished."""
    import types
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    session = Session()
    session.job = types.SimpleNamespace(id="x", since=lambda i: ([], False))       # a run that never ends
    srv, port = serve(session)
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request("GET", "/api/run/x/events", headers=AUTH)
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Content-Type") == "text/event-stream"
    stop(srv)
    assert r.read() == b""
    c.close()
    assert "Traceback" not in capfd.readouterr().err


def test_the_tree_is_previewed_without_saving(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = copy_board(tmp_path, "tree")
    toml = folder / "cuprum.toml"
    before = toml.read_bytes()
    srv, port = serve(Session.open(folder))
    try:
        def post(body):
            status, data = raw(port, "POST", "/api/tree", body=json.dumps(body).encode(), headers=JSON)
            return status, json.loads(data)

        status, saved = post({})
        TypeAdapter(models.PowerTree).validate_python(saved)
        assert status == 200 and {n["name"] for n in saved["nodes"]} == {"input", "U1", "U2", "logic5", "logic3"}
        loads = {"big": {"supply": ["J2.1"], "ground": ["J2.2"], "amps": 2}}
        status, tree = post({"loads": loads})
        nodes = {n["id"]: n for n in tree["nodes"]}
        assert status == 200 and nodes["load:big"]["amps"] == {"main": 2} and "load:logic5" not in nodes
        assert nodes["regulator:U1"]["amps_out"]["main"] == pytest.approx(2.005)    # U2 only takes its quiescent current
        assert post({"sources": {}, "loads": {}, "regulators": {}})[1]["nodes"] == []
        status, out = post({"loads": {"big": dict(loads["big"], amps=-1)}})
        assert status == 400 and [e["path"] for e in out["errors"]] == ["loads.big.amps"]
        TypeAdapter(models.Errors).validate_python(out)
        assert toml.read_bytes() == before
    finally:
        stop(srv)


def test_two_runs_are_compared(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = copy_board(tmp_path, "strip")
    session = Session.open(folder)
    srv, port = serve(session)

    def call(model, path, status=200):
        got, out = raw(port, "GET", path)
        assert got == status, out[:500]
        value = json.loads(out)
        check(model, value)
        return value
    try:
        session.run().wait(120)
        first = session.results().id
        call(models.Error, "/api/compare", 404)                             # one run is not enough
        session.run().wait(120)
        second = session.results().id
        found = call(models.Comparison, "/api/compare")
        assert (found["before"]["id"], found["after"]["id"]) == (first, second)
        assert found["counts"]["new"] == 0 and found["counts"]["fixed"] == 0 and found["counts"]["still"] > 0
        assert all(f["state"] == "still" and f["severity"] != "info" for f in found["findings"])
        assert all(v["before"] == v["after"] for v in found["values"]) and found["values"]
        assert call(models.Comparison, f"/api/compare?before={second}&after={first}")["before"]["id"] == second
        call(models.Error, "/api/compare?before=20000101-000000", 404)
    finally:
        stop(srv)


def test_a_finding_is_accepted_with_a_reason(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = copy_board(tmp_path, "strip")
    session = Session.open(folder)
    session.run().wait(120)
    run = session.results().id
    found = session.results(run).findings()["findings"]
    problem = next(f for f in found if f["severity"] in ("error", "warning"))
    srv, port = serve(session)

    def post(path, body, status):
        got, out = raw(port, "POST", path, json.dumps(body).encode(), JSON)
        assert got == status, out[:500]
        return json.loads(out)
    try:
        url = f"/api/results/{run}/accept"
        check(models.Errors, post(url, {"id": problem["id"], "reason": "  "}, 400))
        check(models.Errors, post(url, {"id": problem["id"]}, 400))
        post(url, {"id": "nothing", "reason": "x"}, 404)
        post("/api/results/20000101-000000/accept", {"id": problem["id"], "reason": "x"}, 404)
        view = post(url, {"id": problem["id"], "reason": "tested on the bench"}, 200)
        check(models.Settings, view)
        assert view["accepted"] == [{"id": problem["id"], "reason": "tested on the bench"}]
        assert "tested on the bench" in (folder / "cuprum.toml").read_text(encoding="utf-8")
        assert post(url, {"id": problem["id"], "reason": "again", "base_revision": "old"}, 409)["conflict"] is True
        again = post(url, {"id": problem["id"], "reason": "again", "base_revision": view["toml_revision"]}, 200)
        assert again["accepted"] == [{"id": problem["id"], "reason": "again"}]
    finally:
        stop(srv)
