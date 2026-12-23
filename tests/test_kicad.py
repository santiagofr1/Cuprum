"""The KiCad side (cuprum/kicad.py, the plugin, its install and the reuse of a running server), with a fake of the
kicad-python objects: no KiCad is started."""
import http.server
import importlib.util
import json
import os
import shutil
import stat
import sys
import threading
import urllib.request
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from kipy.proto.board import board_commands_pb2
from kipy.proto.board.board_types_pb2 import BoardLayer
from kipy.proto.common.types import DocumentSpecifier

from boards_common import copy_board
from cuprum import cli, instances, kicad, kicad_install
from cuprum.api import models
from cuprum.session import Invalid, Session
from server_common import AUTH, TOKEN, login
from test_api import serve, stop

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "kicad_plugin"


# ---------------------------------------------------------------- a fake KiCad
def at(x, y):
    return NS(x=round(x * 1e6), y=round(y * 1e6))


def net(name):
    return NS(name=name)


def footprint(ref, x, y):
    return NS(id=NS(value=f"fp-{ref}"), reference_field=NS(text=NS(value=ref)), position=at(x, y))


def track(name, start, end, width=0.3, layer=BoardLayer.BL_F_Cu):
    return NS(id=NS(value=f"track-{name}-{start}"), net=net(name), start=at(*start), end=at(*end), width=round(width * 1e6),
              layer=layer)


def via(name, x, y):
    return NS(id=NS(value=f"via-{name}"), net=net(name), position=at(x, y), diameter=600_000)


def pad(name, x, y):
    return NS(id=NS(value=f"pad-{name}-{x}"), net=net(name), position=at(x, y),
              padstack=NS(copper_layers=[NS(size=at(1.6, 1.6))]))


class FakeBoard:
    """The two tracks of the clearance board where they are 0.1 mm apart, and a pad of each net far from there."""

    def __init__(self):
        self.footprints = [footprint("J1", 10, 10), footprint("J2", 50, 10)]
        self.tracks = [track("/A", (13, 11.07), (47, 11.07)), track("GND", (13, 11.47), (47, 11.47)),
                       track("/A", (13, 11.07), (47, 11.07), layer=BoardLayer.BL_B_Cu)]
        self.vias = [via("GND", 30, 20)]
        self.pads = [pad("/A", 10, 10), pad("GND", 10, 12.54)]
        self.selected, self.cleared = [], 0
        self.markers, self.document = {}, DocumentSpecifier()

    def remove_items_by_id(self, ids):
        for i in ids:
            self.markers.pop(i.value, None)

    get_footprints = lambda self: self.footprints
    get_tracks = lambda self: self.tracks
    get_vias = lambda self: self.vias
    get_pads = lambda self: self.pads

    def clear_selection(self):
        self.cleared += 1
        self.selected = []

    def add_to_selection(self, items):
        self.selected += items


class FakeKiCad:
    def __init__(self, pcb, board=None, error=None):
        self.pcb, self.board, self.error, self.actions = Path(pcb), board or FakeBoard(), error, []
        self._client, self.injected, self.fail_after = NS(send=self.send), 0, None

    def send(self, command, _response):
        if self.fail_after is not None and self.injected >= self.fail_after:
            raise ConnectionError("closed")
        self.injected += 1
        marker = f"marker-{self.injected}"
        self.board.markers[marker] = command
        return NS(marker=NS(value=marker))

    def get_open_documents(self, _type):
        if self.error:
            raise self.error
        return [NS(board_filename=self.pcb.name, project=NS(path=str(self.pcb.parent)))]

    def get_board(self):
        return self.board

    def run_action(self, action):
        self.actions.append(action)


def ids(items):
    return [i.id.value for i in items]


# ---------------------------------------------------------------- finding KiCad
def test_connect_takes_only_the_kicad_with_this_board(tmp_path, monkeypatch):
    pcb = tmp_path / "board.kicad_pcb"
    here, other = FakeKiCad(pcb), FakeKiCad(tmp_path / "other.kicad_pcb")
    assert kicad.connect(pcb, lambda s: here)[1] is here.board
    with pytest.raises(kicad.KiCadError, match="another board open \\(other.kicad_pcb\\)"):
        kicad.connect(pcb, lambda s: other)
    with pytest.raises(kicad.KiCadError, match="API is enabled"):
        kicad.connect(pcb, lambda s: FakeKiCad(pcb, error=ConnectionError("refused")))
    with pytest.raises(kicad.KiCadError, match="busy"):
        kicad.connect(pcb, lambda s: FakeKiCad(pcb, error=RuntimeError("KiCad returned error: KiCad is busy")))
    with pytest.raises(kicad.KiCadError, match="snapshot"):
        kicad.connect(tmp_path / "board.cuprum", lambda s: here)
    monkeypatch.setenv("CUPRUM_BIND", "0.0.0.0")
    with pytest.raises(kicad.KiCadError, match="container"):
        kicad.connect(pcb, lambda s: here)


def test_the_sockets_of_kicad(tmp_path, monkeypatch):
    monkeypatch.setenv("CUPRUM_KICAD_SOCKET", "ipc:///x.sock")
    assert kicad.sockets() == ["ipc:///x.sock"]
    monkeypatch.delenv("CUPRUM_KICAD_SOCKET")
    monkeypatch.setenv("KICAD_API_SOCKET", "ipc:///given.sock")
    monkeypatch.setattr(kicad.tempfile, "gettempdir", lambda: str(tmp_path))
    (tmp_path / "kicad").mkdir()
    (tmp_path / "kicad" / "api-123.sock").touch()
    found = kicad.sockets()
    assert found[0] == "ipc:///given.sock" and (os.name == "nt" or f"ipc://{tmp_path}/kicad/api-123.sock" in found)


# ---------------------------------------------------------------- what a finding selects
def find(where, data=None):
    return kicad.Board(FakeBoard()).find({"where": where, "data": data or {}}, {"F.Cu": "F.Cu", "B.Cu": "B.Cu"})


def test_a_finding_with_parts_selects_them():
    items, point = find({"refs": ["J2"]})
    assert ids(items) == ["fp-J2"] and point == (50, 10)
    assert ids(find({}, {"components": ["J1", "J2"]})[0]) == ["fp-J1", "fp-J2"]


def test_a_finding_at_a_point_selects_the_copper_of_each_of_its_nets_there():
    """The clearance check names its two nets as refs."""
    items, point = find({"x": 14.07, "y": 11.27, "layer": "F.Cu", "net": "/A", "refs": ["/A", "GND"]})
    assert [(i.net.name, i.layer) for i in items] == [("/A", BoardLayer.BL_F_Cu), ("GND", BoardLayer.BL_F_Cu)]
    assert point == (14.07, 11.27)
    assert ids(find({"x": 30.1, "y": 20.0})[0]) == ["via-GND"]
    assert ids(find({"x": 10.5, "y": 10.0, "net": "/A"})[0]) == ["pad-/A-10"]


def test_a_finding_of_a_net_selects_its_copper_and_one_without_a_place_nothing():
    assert len(find({"net": "GND"})[0]) == 3
    assert find({"layer": "F.Cu"}) == ([], None)
    assert find({"x": 100, "y": 100}) == ([], (100, 100))
    assert not kicad.has_place({"where": {"layer": "F.Cu"}}) and kicad.has_place({"where": {"x": 0, "y": 0}})


def test_show_selects_and_zooms():
    board, editor = FakeBoard(), FakeKiCad("b.kicad_pcb")
    assert kicad.show(editor, board, {"where": {"refs": ["J1"]}}) == 1
    assert board.cleared == 1 and ids(board.selected) == ["fp-J1"] and editor.actions == [kicad.ZOOM]
    with pytest.raises(kicad.KiCadError, match="Nothing to select.*100.000, 100.000"):
        kicad.show(editor, board, {"where": {"x": 100, "y": 100}})
    assert board.cleared == 1                                   # what the person had selected stays
    board.add_to_selection = lambda items: (_ for _ in ()).throw(RuntimeError("KiCad is busy"))
    with pytest.raises(kicad.KiCadError, match="did not answer: KiCad is busy"):
        kicad.show(editor, board, {"where": {"refs": ["J1"]}})


# ---------------------------------------------------------------- DRC markers
def finding(severity, message="m", check="x.y", **where):
    return {"severity": severity, "message": message, "check": check, "where": where}


def test_mark_puts_errors_and_warnings_with_a_place():
    board, editor = FakeBoard(), FakeKiCad("b.kicad_pcb")
    editor.board = board
    findings = [finding("warning", "w", refs=["J1"]), finding("info", refs=["J2"]), finding("warning", "nowhere", layer="F.Cu"),
                finding("error", "e", x=14.07, y=11.27, layer="F.Cu", refs=["/A", "GND"])]
    added = []
    assert kicad.mark(editor, board, findings, added=added) == {"added": 2, "without_place": 1, "left_out": 0}
    first, second = (board.markers[m] for m in added)
    assert first.message == "Cuprum x.y: e" and first.severity == board_commands_pb2.DRS_ERROR        # the errors first
    assert (first.position.x_nm, first.position.y_nm) == (14_070_000, 11_270_000) and len(first.items) == 2
    assert second.severity == board_commands_pb2.DRS_WARNING and [i.value for i in second.items] == ["fp-J1"]
    assert (second.position.x_nm, second.position.y_nm) == (10_000_000, 10_000_000)
    assert editor.actions == [kicad.DRC_DIALOG]


def test_marking_again_replaces_and_stops_at_the_limit(monkeypatch):
    monkeypatch.setattr(kicad, "MARKERS", 2)
    board = FakeBoard()
    editor = FakeKiCad("b.kicad_pcb", board)
    findings = [finding("error", str(n), refs=["J1"]) for n in range(5)]
    first, second = [], []
    assert kicad.mark(editor, board, findings, added=first) == {"added": 2, "without_place": 0, "left_out": 3}
    kicad.mark(editor, board, findings, previous=first, added=second)
    assert list(board.markers) == second
    assert kicad.unmark(board, second) == 2 and not board.markers


def test_markers_made_before_kicad_stops_are_remembered(checked):
    fake = FakeKiCad(checked.project.pcb)
    fake.fail_after = 1
    checked.kicad_client = lambda socket: fake
    fake_findings = [finding("error", refs=["J1"]), finding("error", refs=["J2"])]
    added = []
    with pytest.raises(kicad.KiCadError, match="did not answer: closed"):
        kicad.mark(fake, fake.board, fake_findings, added=added)
    assert added == ["marker-1"]
    checked.kicad_client = None


# ---------------------------------------------------------------- session and routes
@pytest.fixture(scope="module")
def checked(tmp_path_factory):
    """The clearance board, with a run."""
    session = Session.open(copy_board(tmp_path_factory.mktemp("kicad"), "clearance"))
    session.run(["voltage.clearance"]).wait()
    return session


def error_of(session):
    return next(f for f in session.results().findings()["findings"] if f["severity"] == "error")


def test_session_shows_a_finding(checked):
    fake = FakeKiCad(checked.project.pcb)
    checked.kicad_client = lambda socket: fake
    assert checked.kicad_status() == {"available": True, "reason": None}
    assert checked.show_in_kicad(error_of(checked)["id"]) == {"selected": 2}
    assert [i.net.name for i in fake.board.selected] == ["/A", "GND"]
    with pytest.raises(Invalid, match="No finding nope"):
        checked.show_in_kicad("nope")
    checked.kicad_client = None                                 # conftest points it at no KiCad
    status = checked.kicad_status()
    assert not status["available"] and "No KiCad" in status["reason"]


def request(port, path, body=None, method=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                               data=None if body is None else json.dumps(body).encode(),
                               headers={**AUTH, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture
def served(checked):
    srv, port = serve(checked)
    fake = FakeKiCad(checked.project.pcb)
    checked.kicad_client = lambda socket: fake
    yield port, fake, checked
    checked.kicad_client = None
    stop(srv)


def test_routes(served):
    port, fake, session = served
    status, body = request(port, "/api/kicad")
    assert status == 200 and models.KiCadStatus.model_validate(body).available
    finding = error_of(session)["id"]
    status, body = request(port, "/api/kicad/show", {"id": finding, "run": "latest"})
    assert status == 200 and models.KiCadShown.model_validate(body).selected == 2
    assert request(port, "/api/kicad/show", {})[0] == 400
    assert request(port, "/api/kicad/show", {"id": "nope"})[0] == 400
    status, body = request(port, "/api/kicad/markers", {"run": "latest"})
    assert status == 200 and models.KiCadMarked.model_validate(body).added == len(fake.board.markers) >= 1
    assert session.kicad_markers == list(fake.board.markers)
    status, body = request(port, "/api/kicad/markers", method="DELETE")
    assert status == 200 and models.KiCadCleared.model_validate(body).removed >= 1 and not fake.board.markers
    assert request(port, "/api/kicad/markers", {"run": "19990101-000000"})[0] == 404
    fake.error = ConnectionError("closed")
    assert request(port, "/api/kicad/markers", method="DELETE")[0] == 409
    status, body = request(port, "/api/kicad/show", {"id": finding})
    assert status == 409 and "No KiCad" in body["error"]


def test_the_page_offers_it_only_with_a_kicad(served):
    sync_api = pytest.importorskip("playwright.sync_api")
    port, fake, _session = served
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 900})

        def visit():
            page.goto(login(f"http://127.0.0.1:{port}"))
            page.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=60000)
            page.click("#tabs button:has-text('Run')")
            with page.expect_response("**/api/kicad"):
                page.click("#view-nav button[data-view='Voltage']")
            page.wait_for_selector("#findings .finding")

        fake.error = ConnectionError("closed")
        visit()
        assert page.locator(".kicad-show").count() == 0
        fake.error = None
        visit()
        page.locator(".kicad-show").first.click()
        page.wait_for_selector("#run-msg:has-text('Selected 2 objects in KiCad')")
        assert len(fake.board.selected) == 2
        page.click("#view-nav button[data-view='overview'], #view-nav button:has-text('Overview')")
        page.click("#kicad-mark")
        page.wait_for_selector("#run-msg:has-text('markers in KiCad')")
        assert fake.board.markers
        page.click("#kicad-unmark")
        page.wait_for_selector("#run-msg:has-text('Markers removed')")
        assert not fake.board.markers
        browser.close()


# ---------------------------------------------------------------- finding a running Cuprum
@pytest.fixture
def running(tmp_path, monkeypatch):
    monkeypatch.setenv("CUPRUM_DATA_DIR", str(tmp_path / "data"))
    session = Session.open(copy_board(tmp_path / "board", "clearance"))
    srv, port = serve(session)
    with instances.registered(port, srv.token, srv.key) as path:
        yield srv, port, session, path
    stop(srv)


def test_a_running_server_with_the_project_is_found(running, tmp_path, monkeypatch):
    srv, port, session, path = running
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    monkeypatch.setenv("http_proxy", "http://192.0.2.1:1")          # the token never goes to a proxy
    assert instances.find(session.project) == f"http://127.0.0.1:{port}/?token={TOKEN}"
    other = Session.open(copy_board(tmp_path / "other", "strip"), load=False)
    assert instances.find(other.project) is None
    monkeypatch.setattr(instances, "version_line", lambda: "Cuprum 9.9.9 (another)")
    assert instances.find(session.project) is None


def test_open_with_reuse_starts_nothing(running, capsys, monkeypatch):
    _srv, port, session, _path = running
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    assert cli.main(["open", "--reuse", str(session.project.pcb)]) == 0
    assert opened == [f"http://127.0.0.1:{port}/?token={TOKEN}"] and "already open" in capsys.readouterr().out


class Imposter(http.server.BaseHTTPRequestHandler):
    """Another program on the port of a server that died."""
    seen = []

    def do_GET(self):
        Imposter.seen.append((self.path, self.headers.get("Authorization")))
        body = json.dumps({"proof": "0" * 64, "version": instances.version_line()}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_the_token_is_not_sent_to_an_imposter(tmp_path, monkeypatch):
    monkeypatch.setenv("CUPRUM_DATA_DIR", str(tmp_path / "data"))
    server = http.server.HTTPServer(("127.0.0.1", 0), Imposter)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    session = Session.open(copy_board(tmp_path / "board", "clearance"), load=False)
    try:
        with instances.registered(server.server_address[1], TOKEN, "k" * 64):
            assert instances.find(session.project) is None
    finally:
        server.shutdown()
        server.server_close()
    assert Imposter.seen and all(auth is None and TOKEN not in path for path, auth in Imposter.seen)


def test_the_file_of_a_dead_server_is_removed(tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("no way to ask for a process without ending it")
    monkeypatch.setenv("CUPRUM_DATA_DIR", str(tmp_path / "data"))
    session = Session.open(copy_board(tmp_path / "board", "clearance"), load=False)
    stale = instances.folder() / "999999999-1.json"
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps({"pid": 999999999, "port": 1, "token": "t" * 8, "key": "k"}))
    assert instances.find(session.project) is None and not stale.exists()


# ---------------------------------------------------------------- the plugin and its install
def test_plugin_install(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("CUPRUM_BIND", raising=False)
    assert cli.main(["plugin", "install", "--dir", str(tmp_path / "plugins")]) == 0
    target = tmp_path / "plugins" / kicad_install.NAME
    assert "Enable KiCad API" in capsys.readouterr().out
    assert json.loads((target / "cuprum.json").read_text()) == {"python": sys.executable, "path": str(ROOT)}
    assert {p.name for p in target.iterdir()} >= {"plugin.json", "check_with_cuprum.py", "requirements.txt", "icon-24.png"}
    monkeypatch.setenv("CUPRUM_BIND", "0.0.0.0")
    assert cli.main(["plugin", "install", "--dir", str(tmp_path / "no")]) == 2
    assert not (tmp_path / "no").exists() and "natively" in capsys.readouterr().err


def test_plugins_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("KICAD_DOCUMENTS_HOME", str(tmp_path))
    assert kicad_install.plugins_dir() == tmp_path / "kicad" / "10.0" / "plugins"
    monkeypatch.delenv("KICAD_DOCUMENTS_HOME")
    if os.name != "nt" and sys.platform != "darwin":
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
        assert kicad_install.plugins_dir() == tmp_path / "data" / "kicad" / "10.0" / "plugins"


def test_plugin_manifest_is_what_kicad_expects():
    import jsonschema
    import kipy.packaging
    manifest = json.loads((PLUGIN / "plugin.json").read_text())
    schema = json.loads((Path(kipy.packaging.__file__).parent / "schemas" / "api.v1.schema.json").read_text())
    jsonschema.validate(manifest, schema)
    assert manifest["identifier"] == kicad_install.NAME
    for action in manifest["actions"]:
        assert all((PLUGIN / f).is_file() for f in [action["entrypoint"], *action["icons-light"], *action["icons-dark"]])
    assert (PLUGIN / "requirements.txt").read_text().strip() in (ROOT / "requirements.txt").read_text()


def load_plugin(folder):
    spec = importlib.util.spec_from_file_location("check_with_cuprum", folder / "check_with_cuprum.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_button_saves_and_launches(tmp_path, capsys, monkeypatch):
    shutil.copy(PLUGIN / "check_with_cuprum.py", tmp_path)
    plugin = load_plugin(tmp_path)
    assert plugin.main() == 1 and "cuprum plugin install" in capsys.readouterr().err
    saved, launched = [], []
    board = NS(document=NS(board_filename="b.kicad_pcb", project=NS(path=str(tmp_path))), save=lambda: saved.append(True))
    (tmp_path / "cuprum.json").write_text(json.dumps({"python": sys.executable, "path": str(ROOT)}))
    monkeypatch.setattr(plugin, "launch", lambda pcb, config: launched.append(pcb))
    assert plugin.main(NS(get_board=lambda: board)) == 0
    assert saved == [True] and launched == [tmp_path / "b.kicad_pcb"] and capsys.readouterr().err == ""
    board.document.board_filename = ""
    assert plugin.main(NS(get_board=lambda: board)) == 1 and "save the board" in capsys.readouterr().err


def test_the_launch_tells_what_went_wrong(tmp_path):
    plugin = load_plugin(PLUGIN)
    config = {"python": sys.executable, "path": str(ROOT)}
    wrong = plugin.launch(tmp_path / "missing.kicad_pcb", config, wait_s=60)        # the real Cuprum
    assert "missing.kicad_pcb" in wrong
