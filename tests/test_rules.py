"""User rules (cuprum_rules/*.py): the trust they need, the process they run in and the public API (docs/RULES.md)."""
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request

import pytest

from boards_common import REPO, copy_board
from cuprum import cli, trust
from cuprum.checks import all_checks, checks_of
from cuprum import compare
from cuprum.session import Conflict, Invalid, Session

DOC = (REPO / "docs" / "RULES.md").read_text(encoding="utf-8")
EXAMPLE = next(b for b in re.findall(r"```python\n(.*?)```", DOC, re.S) if "def check" in b)
HEADER = "from cuprum import rules\nAPI = 1\n"


def rule(body="    return []", head=""):
    return f"{HEADER}{head}\ndef check(board):\n{body}\n"


def marker(path):
    """A rule that leaves a file behind when its code runs, at import and when it is called."""
    return (f"open({str(path)!r} + '.imported', 'w').close()\n" + HEADER +
            f"def check(board):\n    open({str(path)!r} + '.called', 'w').close()\n    return []\n")


@pytest.fixture(autouse=True)
def own_data(tmp_path, monkeypatch):
    """Each test has its own trust store."""
    monkeypatch.setenv("CUPRUM_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def folder(tmp_path):
    return copy_board(tmp_path, "tree")


def write(folder, **files):
    (folder / "cuprum_rules").mkdir(exist_ok=True)
    for name, text in files.items():
        (folder / "cuprum_rules" / f"{name}.py").write_text(text)


def trusted(folder):
    s = Session.open(folder)
    s.trust_rules(s.rules()["digest"])
    return s


def run(session, only=("Rules",), mode="full"):
    results = session.run(session.select(list(only)), mode).wait(120)
    return {r["id"]: r for r in results["checks"] if r["group"] == "Rules"}


def executed(path):
    return sorted(p.suffix for p in path.parent.glob(path.name + ".*"))


# ---------------------------------------------------------------- trust
def test_nothing_runs_before_it_is_trusted(folder, tmp_path, capsys):
    mark = tmp_path / "mark"
    write(folder, spy=marker(mark))
    s = Session.open(folder)
    s.info()
    planned = next(c for c in s.plan().checks if c["id"] == "user.spy")
    assert planned["blocked"].startswith("not trusted") and planned["group"] == "Rules"
    assert s.plan().estimated_s >= 0 and s.list_board() and s.validate()
    s.set_selection(["user.spy"])
    s.set_selection(None)
    assert s.rules()["files"][0]["text"] == marker(mark) and not s.rules()["trusted"]
    row = run(s)["user.spy"]
    assert row["status"] == "notrun" and row["summary"].startswith("not trusted") and not row["findings"]
    run(s, mode="quick", only=["Rules", "Integrity"])
    assert cli.main(["run", str(folder), "--only", "Rules"]) == 0
    out = capsys.readouterr()
    assert "[NRUN] Rules" in out.out and "not trusted" in out.err
    assert executed(mark) == [] and not list((folder / "cuprum_rules").glob("__pycache__"))


def test_trusted_rules_run_and_a_change_asks_again(folder, tmp_path):
    mark = tmp_path / "mark"
    write(folder, spy=marker(mark))
    s = trusted(folder)
    assert executed(mark) == []                         # trusting runs nothing
    assert run(s)["user.spy"]["status"] == "pass" and executed(mark) == [".called", ".imported"]
    for p in tmp_path.glob("mark.*"):
        p.unlink()
    write(folder, spy=marker(mark) + "# one more line\n")
    assert run(s)["user.spy"]["status"] == "notrun" and executed(mark) == []
    write(folder, spy=marker(mark))                     # as it was: trusted again
    assert s.rules()["trusted"]
    write(folder, _helper="X = 1\n")                    # a new file is a change too
    assert not s.rules()["trusted"]


def test_trust_is_of_one_folder_and_outside_it(folder, tmp_path, monkeypatch):
    write(folder, spy=marker(tmp_path / "mark"))
    trusted(folder)
    other = tmp_path / "copy"
    shutil.copytree(folder.parent, other)
    assert not Session.open(other / "tree").rules()["trusted"]
    store = tmp_path / "data" / trust.STORE
    assert store.stat().st_mode & 0o777 == 0o600 and str(folder) in store.read_text()
    # a project that brings its own trust file, also when the data folder points into it
    digest = Session.open(folder).rules()["digest"]
    inside = folder / "data"
    inside.mkdir()
    (inside / trust.STORE).write_text(json.dumps({"projects": {str(folder): digest}}))
    (folder / "cuprum.toml").write_text(f'{(folder / "cuprum.toml").read_text()}\n[run]\ntrusted = "{digest}"\n')
    monkeypatch.setenv("CUPRUM_DATA_DIR", str(inside))
    s = Session.open(folder)
    assert not s.rules()["trusted"]
    with pytest.raises(ValueError, match="inside the project"):
        s.trust_rules(digest)


def test_trust_is_for_what_was_shown(folder, tmp_path):
    write(folder, a=rule())
    s = Session.open(folder)
    shown = s.rules()["digest"]
    write(folder, a=marker(tmp_path / "mark"))
    with pytest.raises(Conflict):
        s.trust_rules(shown)
    assert not s.rules()["trusted"]
    s.trust_rules(s.rules()["digest"])
    assert s.rules()["trusted"] and not s.untrust_rules()["trusted"]


def test_what_cannot_be_trusted(folder, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text(marker(tmp_path / "mark"))
    write(folder, a=rule())
    os.symlink(outside, folder / "cuprum_rules" / "linked.py")
    s = Session.open(folder)
    found = s.rules()
    assert found["digest"] is None and "symbolic link" in found["problem"]
    rows = run(s)
    assert {r["status"] for r in rows.values()} == {"notrun"} and set(rows) == {"user.a", "user.linked"}
    with pytest.raises(ValueError, match="cannot be trusted"):
        s.trust_rules("0" * 64)
    shutil.rmtree(folder / "cuprum_rules")
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "a.py").write_text(marker(tmp_path / "mark"))
    os.symlink(tmp_path / "elsewhere", folder / "cuprum_rules")
    assert "symbolic link" in s.rules()["problem"] and run(s)["user.cuprum_rules"]["status"] == "notrun"
    os.unlink(folder / "cuprum_rules")
    write(folder, a=rule())
    for bad, why in ((b"# coding: latin-1\n\xe9\n", "UTF-8"), (b"#" * (trust.MAX_BYTES + 1), "larger")):
        (folder / "cuprum_rules" / "bad.py").write_bytes(bad)
        assert why in s.rules()["problem"] and not s.rules()["trusted"]
    (folder / "cuprum_rules" / "bad.py").unlink()
    os.mkfifo(folder / "cuprum_rules" / "pipe.py")          # must not hang
    assert "plain file" in s.rules()["problem"]
    assert executed(tmp_path / "mark") == []


def test_hidden_characters_are_shown():
    shown = trust.visible("# ok\rimport os\r\nx = '\u202e\x1b[2K'")
    assert shown == "# ok\nimport os\nx = '\\u202e\\u001b[2K'"


def test_the_bytes_that_were_hashed_are_what_runs(folder, tmp_path):
    """A file swapped after the run read it, a planted __pycache__ and a module of the project named like an import."""
    write(folder, a=rule("    from . import _h\n    import planted\n    return [rules.info(_h.WHO)]"),
          _h='WHO = "trusted"\n')
    (folder / "planted.py").write_text(marker(tmp_path / "mark"))
    cache = folder / "cuprum_rules" / "__pycache__"
    cache.mkdir()
    for name in ("a", "_h"):
        (cache / f"{name}.cpython-{os.sys.version_info[0]}{os.sys.version_info[1]}.pyc").write_bytes(b"not python")
    s = trusted(folder)
    s.load()
    checks = {c.id: c for c in checks_of(s.project)}
    write(folder, _h='WHO = "swapped"\n')
    from cuprum.runner import make_context
    from cuprum.engine.executor import run_check
    old = os.getcwd()
    os.chdir(folder)
    os.sys.path.insert(0, str(folder))
    try:
        res = run_check(checks["user.a"], make_context(s.project, s.state.run_input()))
    finally:
        os.sys.path.remove(str(folder))
        os.chdir(old)
    assert res.status == "fail" and "No module named 'planted'" in res.summary and executed(tmp_path / "mark") == []
    write(folder, _h='WHO = "trusted"\n', a=rule("    from . import _h\n    return [rules.info(_h.WHO)]"))
    s = trusted(folder)
    assert [f["message"] for f in run(s)["user.a"]["findings"]] == ["trusted"]


def test_the_command_line_asks(folder, tmp_path, capsys, monkeypatch):
    write(folder, spy=marker(tmp_path / "mark"))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    assert cli.main(["trust", str(folder)]) == 2
    out = capsys.readouterr()
    assert "cuprum_rules/spy.py" in out.out and "def check(board):" in out.out and "--yes" in out.err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _p: "")
    assert cli.main(["trust", str(folder)]) == 2 and not Session.open(folder).rules()["trusted"]
    assert cli.main(["trust", str(folder), "--yes"]) == 0 and Session.open(folder).rules()["trusted"]
    assert cli.main(["trust", str(folder), "--revoke"]) == 0 and not Session.open(folder).rules()["trusted"]
    assert executed(tmp_path / "mark") == []


def test_the_web_and_mcp(folder, tmp_path):
    from cuprum.api.http import make_server
    write(folder, spy=marker(tmp_path / "mark"))
    srv = make_server(Session.open(folder), 8975)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(method, path, body=None, headers=None):
        req = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    try:
        status, shown = call("GET", "/api/rules")
        assert status == 200 and not shown["trusted"] and "def check" in shown["files"][0]["text"]
        good = {"digest": shown["digest"]}
        assert call("POST", "/api/rules/trust", good, {"Origin": "http://evil.example"})[0] == 403
        assert call("POST", "/api/rules/trust", good, {"Authorization": "token wrong-token"})[0] == 401
        assert call("POST", "/api/rules/trust", {"digest": "0" * 64})[0] == 409
        assert call("POST", "/api/rules/trust", {})[0] == 400
        assert not call("GET", "/api/rules")[1]["trusted"]
        assert call("POST", "/api/rules/trust", good)[1]["trusted"]
        assert not call("DELETE", "/api/rules/trust")[1]["trusted"]
    finally:
        srv.shutdown()
        srv.server_close()
    from cuprum.api import mcp
    import asyncio
    server = mcp.build(Session.open(folder))
    names = [t.name for t in asyncio.run(server.list_tools())]
    assert not [n for n in names if "trust" in n or "rule" in n]
    assert executed(tmp_path / "mark") == []


# ---------------------------------------------------------------- running
def test_the_documented_example(folder):
    write(folder, power_width=EXAMPLE.replace("MIN_MM = 0.5", "MIN_MM = 100"))
    s = trusted(folder)
    row = run(s)["user.power_width"]
    assert row["title"] == "Power track width" and row["status"] == "fail" and row["findings"]
    first = row["findings"][0]
    assert first["where"]["net"] and first["where"]["layer"] and "x" in first["where"]
    used = {p["what"]: p["source"] for p in first["provenance"]}
    assert used["rule cuprum_rules/power_width.py"] == "declared"
    assert any(what.startswith("kind of ") for what in used)
    assert "errors" in row["summary"] and "user.power_width" in {f["check"] for f in s.results().findings()["findings"]}
    assert "Power track width" in s.report() and "user.power_width" in s.results().export("sarif")
    write(folder, power_width=EXAMPLE.replace("MIN_MM = 0.5", "MIN_MM = 0.01"))
    s = trusted(folder)
    assert run(s)["user.power_width"]["status"] == "pass"


def test_the_facade(folder):
    body = """    net = board.net("+12V")
    part = board.part("U1")
    assert net in board.nets and part in board.parts and part.pads[0].id.startswith("U1.")
    assert board.copper("+12V", board.layers[0]).area > 0 and board.outline.area > 0 and len(board.bbox) == 4
    assert board.tracks("+12V") and board.tracks("+12V")[0].length > 0 and all(v.net == "+12V" for v in board.vias("+12V"))
    assert net.kind_source != "missing" and board.net("no such net") is None and board.part("X99") is None
    print("this is not output of Cuprum")
    yield rules.warning("seen", ref="U1", x=part.x, y=part.y)"""
    write(folder, facade=rule(body))
    row = run(trusted(folder))["user.facade"]
    assert (row["status"], row["summary"]) == ("warn", "1 warning"), row["findings"]
    assert row["findings"][0]["where"]["refs"] == ["U1"]


@pytest.mark.parametrize("text, status, said", [
    (rule("    raise ValueError('boom')"), "fail", "ValueError: boom"),
    (rule("    raise SystemExit(0)"), "fail", "SystemExit"),
    (rule("    import os\n    os._exit(0)"), "fail", "without an answer"),
    (rule("    import os, signal\n    os.kill(os.getpid(), signal.SIGSEGV)"), "fail", "without an answer"),
    (rule("    pass"), "fail", "returned nothing"),
    (rule("    return ['text']"), "fail", "rules.Finding"),
    (rule("    return [rules.Finding('fatal', 'x')]"), "fail", "severity"),
    (rule("    while True:\n        pass", "TIMEOUT_S = 1"), "fail", "did not answer within 1 s"),
    (rule("    raise rules.Skip('no such thing here')"), "skipped", "not evaluated: no such thing here"),
    ("def check(board:\n", "fail", "SyntaxError"),
    ("def check(board):\n    return []\n", "fail", "API = 1"),
    (rule(head="API = 2"), "fail", "API = 1"),
    (HEADER, "fail", "AttributeError"),
])
def test_a_broken_rule_is_an_error_of_its_row(folder, text, status, said):
    write(folder, bad=text, good=rule("    return [rules.info('fine')]"))
    rows = run(trusted(folder))
    assert rows["user.bad"]["status"] == status and said in rows["user.bad"]["summary"], rows["user.bad"]["summary"]
    assert rows["user.good"]["status"] == "pass"


def test_cancel_stops_a_rule(folder, tmp_path):
    pid = tmp_path / "pid"
    write(folder, hang=rule(f"    import os, time\n    open({str(pid)!r}, 'w').write(str(os.getpid()))\n    time.sleep(300)",
                            "TIMEOUT_S = 300"))
    s = trusted(folder)
    job = s.run(s.select(["user.hang"]))
    until = time.monotonic() + 60
    while not (pid.exists() and pid.read_text()) and time.monotonic() < until:
        time.sleep(0.05)
    job.cancel()
    assert job.wait(20) is None
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_kept_results_quick_mode_and_workers(folder, tmp_path, monkeypatch):
    mark = tmp_path / "calls"
    body = f"    open({str(mark)!r}, 'a').write('x')\n    return [rules.error('one', net='+12V')]"
    write(folder, count=rule(body), fast=rule(head="QUICK = True"))
    s = trusted(folder)
    assert run(s)["user.count"]["kept"] is False
    again = run(s)["user.count"]
    assert again["kept"] and again["status"] == "fail" and mark.read_text() == "x"
    quick = run(s, mode="quick")
    assert quick["user.count"]["status"] == "notrun" and quick["user.fast"]["status"] == "pass"
    write(folder, count=rule(body) + "\n")              # other files, other key
    s = trusted(folder)
    assert run(s)["user.count"]["kept"] is False and mark.read_text() == "xx"
    # with worker processes for the other checks, the rule still runs here
    shutil.rmtree(folder / "cuprum-results")
    monkeypatch.setenv("CUPRUM_JOBS", "2")
    results = s.run(s.select(["Rules", "Current", "Thermal"])).wait(300)
    rows = {r["id"]: r for r in results["checks"]}
    assert rows["user.count"]["status"] == "fail" and mark.read_text() == "xxx"


def test_selection_filters_accept_and_history(folder):
    nets = "    return [rules.error(f'net {n.name} looked at', net=n.name) for n in board.nets]"
    write(folder, every=rule(nets, 'OBJECTS = "nets"'), plain=rule())
    s = trusted(folder)
    assert not {c.id for c in all_checks()} & {"user.every", "user.plain"}
    assert not [c.id for c in all_checks() if c.id.startswith("user.")]
    s.set_selection(["user.every"])
    assert [c["id"] for c in s.plan().checks if c["selected"] and c["group"] == "Rules"] == ["user.every"]
    s.set_selection(None)
    first = run(s)["user.every"]
    net = first["findings"][0]["where"]["net"]
    base = (folder / "cuprum.toml").read_text()
    s.patch_settings({"filters": {"user.every": {"exclude": [f"net:{net}"]}}})
    plan = next(c for c in s.plan().checks if c["id"] == "user.every")
    assert plan["objects"] == "nets" and plan["coverage"]["covered"] == plan["coverage"]["total"] - 1
    row = run(s)["user.every"]
    assert row["data"]["filter"]["excluded"] == [net] and net not in {f["where"]["net"] for f in row["findings"]}
    assert len(row["findings"]) == len(first["findings"]) - 1 and not s.validate()["errors"]
    with pytest.raises(Invalid):
        s.patch_settings({"filters": {"user.plain": {"exclude": ["net:*"]}}})
    (folder / "cuprum.toml").write_text(base)
    finding = run(s)["user.every"]["findings"][0]
    s.accept(finding["id"], "fine here")
    row = run(s)["user.every"]
    assert [f["severity"] for f in row["findings"] if f["id"] == finding["id"]] == ["info"]
    # a rule that stops being trusted fixed nothing
    write(folder, plain=rule() + "\n")
    before = s.results().id
    run(s, only=["Rules"])
    assert not compare.matched(s.results(before).read(maps=False)["checks"], s.results().read(maps=False)["checks"])[2]


def test_the_page_shows_the_files_before_trusting(folder, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from cuprum.api.http import make_server
    from server_common import login
    from ui_new_common import ready, run as press_run, step
    write(folder, spy=marker(tmp_path / "mark"))
    srv = make_server(Session.open(folder), 8976)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(login(f"http://127.0.0.1:{srv.server_address[1]}"))
            ready(page)
            page.click("#checks-btn")
            assert page.locator("[data-blocked='user.spy']").is_visible()
            assert page.locator("[data-box='user.spy']").is_disabled()
            page.click("#picker-rules")
            assert "def check(board):" in page.locator("#rules-dialog pre").inner_text()
            assert executed(tmp_path / "mark") == []
            page.click("#rules-trust")
            page.wait_for_selector("#rules-revoke")
            page.locator("#rules-dialog button", has_text="Close").click()
            page.wait_for_selector("#rules-btn:not(.untrusted)")
            assert executed(tmp_path / "mark") == []
            step(page, "Review")
            press_run(page)
            assert executed(tmp_path / "mark") == [".called", ".imported"]
            assert not errors, errors
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()
