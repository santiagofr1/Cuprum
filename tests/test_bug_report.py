"""Session logs and the bug report zip (#99): what they hold and, above all, what they do not."""
import io
import json
import logging
import os
import zipfile
from pathlib import Path

import pytest

from boards_common import copy_board
from cuprum import log
from cuprum.__main__ import main
from cuprum.session import NoProject, Session
from server_common import AUTH, TOKEN

PERSON, FULL, HOST = "marigomez", "Maria Gomez", "marias-laptop"


@pytest.fixture
def person(monkeypatch, tmp_path):
    """Someone with a name, a computer and a home, and an empty data folder."""
    home = tmp_path / "home" / PERSON
    home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CUPRUM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(log.getpass, "getuser", lambda: PERSON)
    monkeypatch.setattr(log.socket, "gethostname", lambda: HOST)
    import pwd
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: pwd.struct_passwd(("", "", uid, uid, FULL + ",,,", "", "")))
    return home


def private(text):
    """What of the person `text` still holds."""
    return [x for x in (PERSON, FULL, HOST, TOKEN, "maria@example.com", "Secret Folder") if x.lower() in text.lower()]


def logs(tmp_path):
    return "".join(p.read_text() for p in sorted((tmp_path / "data" / "logs").glob("*.log*")))


def unzip(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_redaction(person):
    log.private("/opt/work/Secret Folder/board")
    said = log.redact(f"""File "{person}/projects/x/a.py" /home/otherone/b C:\\Users\\Someone\\c /Users/someone/d
/mnt/disk/Secret Folder/e.kicad_pcb and D:\\Secret Folder\\f.txt and /opt/work/Secret Folder/board/g.toml
by {FULL} <maria@example.com> on {HOST} as {PERSON.upper()}
Authorization: token abcdefghijklmnopqrstuvwxyz /?token={TOKEN} cuprum_token_8765={TOKEN}
GET /api/results/latest and /usr/lib/python3 stay
in {person}/.local/lib/python3.12/site-packages/lib/m.py""")
    assert not private(said), said
    assert "otherone" not in said and "omeone" not in said and "abcdefghij" not in said and "disk" not in said
    assert 'File "<path>/a.py"' in said and "<path>/e.kicad_pcb" in said and "<project>/g.toml" in said
    assert "/api/results/latest and /usr/lib/python3 stay" in said and "<path>/site-packages/lib/m.py" in said


def test_the_log_of_a_command(person, tmp_path, capfd):
    board = copy_board(person / "Secret Folder", "strip")
    assert main(["run", str(board), "--only", "assembly"]) in (0, 1)
    assert main(["run", str(person / "Secret Folder" / "nothing")]) == 2
    text = logs(tmp_path)
    assert not private(text), private(text)
    assert str(tmp_path) not in text
    for part in ("Cuprum ", "command: cuprum run .../strip --only assembly", "run ", "check assembly.", "exit 2", "Does not exist"):
        assert part in text, part


def test_tracebacks_are_logged_without_paths(person, tmp_path, monkeypatch):
    from cuprum.checks import Check

    def broken(ctx):
        raise KeyError(f"{ctx.raw.project.dir}/thing of {PERSON}")
    made = [Check("assembly.broken", "Assembly", "Broken", [], broken)]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.session"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: made)
    log.start()
    Session.open(copy_board(person, "strip")).run().wait(60)
    text = logs(tmp_path)
    assert "Traceback" in text and "KeyError" in text and "<project>" in text and not private(text)


def test_sessions_are_rotated(person, tmp_path, monkeypatch):
    folder = tmp_path / "data" / "logs"
    folder.mkdir(parents=True)
    for i in range(15):
        (folder / f"20200101-0000{i:02d}-1.log").write_text("x")
    monkeypatch.setattr(log, "MAX_BYTES", 2000)
    monkeypatch.setattr(log, "_handler", None)
    log.start()
    for i in range(100):
        logging.getLogger("cuprum.test").info("line %d %s", i, "y" * 100)
    found = log.sessions()
    assert len(found) == log.SESSIONS and len(found[-1]) == log.BACKUPS + 1
    assert all(f.stat().st_size <= 2000 for f in found[-1])


def test_the_zip(person, tmp_path, capfd):
    board = copy_board(person / "Secret Folder", "strip")
    (board / "cuprum.toml").write_text(f'# {FULL}, maria@example.com\n[environment]\nambient_c = 30\n'
                                       f'[[accept]]\nid = "x"\nreason = "seen at {person}/notes by {PERSON}"\n')
    main(["run", str(board), "--only", "assembly"])
    out = tmp_path / "report.zip"
    assert main(["bug-report", str(board), "-o", str(out)]) == 0
    files = unzip(out)
    names = {n for n in files if not n.startswith("logs/")}
    assert names == {"README.txt", "versions.txt", "system.txt", "cuprum.toml"} and len(files) > len(names)
    text = b"".join(files.values()).decode()
    assert not private(text), private(text)
    assert str(tmp_path) not in text and "ambient_c = 30" in text and "KiCad (kicad-cli): " in text and "numpy " in text
    assert "not included" in files["README.txt"].decode()

    capfd.readouterr()
    assert main(["bug-report", str(board), "--board", "-o", str(out)]) == 0
    assert "holds your design" in capfd.readouterr().out
    files = unzip(out)
    assert "model.json" in zipfile.ZipFile(io.BytesIO(files["board.cuprum"])).namelist()
    assert "holds your design" in files["README.txt"].decode()


def test_the_zip_without_a_project(person, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["bug-report"]) == 0
    assert list(tmp_path.glob("cuprum-bug-report-*.zip"))
    assert main(["bug-report", "--board"]) == 2
    with pytest.raises(NoProject):
        Session().bug_report(tmp_path / "x.zip", board=True)


def test_the_route(person, tmp_path):
    from test_run_selection import call, serve
    session = Session()
    log.start()
    srv, base = serve(session, 8970)
    try:
        code, raw = call(base, "/api/bug-report", "POST", {})
        assert code == 200 and "versions.txt" in zipfile.ZipFile(io.BytesIO(raw)).namelist()
        assert call(base, "/api/bug-report", "POST", {"board": True})[0] == 409
        assert call(base, "/api/bug-report", "POST", {"board": "yes"})[0] == 400
        session.open_project(copy_board(person, "strip"))
        code, raw = call(base, "/api/bug-report", "POST", {"board": True})
        files = zipfile.ZipFile(io.BytesIO(raw))
        assert code == 200 and "board.cuprum" in files.namelist()
    finally:
        srv.shutdown()
        srv.server_close()
    text = logs(tmp_path)
    assert "POST /api/bug-report: 409" in text and not private(text)


def test_the_button(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    import threading
    from cuprum.api.http import make_server
    from server_common import login
    session = Session.open(copy_board(tmp_path, "strip"))
    srv = make_server(session, 8980)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync.sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(login(f"http://127.0.0.1:{srv.server_address[1]}"))
            page.wait_for_function("window.cuprum && window.cuprum.viewer.board")
            page.click("#bug-report")
            assert page.is_visible("#bug-dialog .warning") and not page.is_checked("#bug-board")
            page.check("#bug-board")
            with page.expect_download() as got:
                page.click("#bug-download")
            assert "board.cuprum" in zipfile.ZipFile(got.value.path()).namelist()
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_tests_do_not_use_the_real_data_folder():
    assert "cuprum-test-data-" in os.environ["CUPRUM_DATA_DIR"]
    assert str(log.data_dir()) == os.environ["CUPRUM_DATA_DIR"]
