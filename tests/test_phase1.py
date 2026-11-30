import gzip
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

BOARDS = Path(os.environ.get("CUPRUM_BOARDS", "~/Git/cargaelectronica")).expanduser()
POTENCIA = BOARDS / "Potencia"
pytestmark = pytest.mark.skipif(not (POTENCIA / "Potencia.kicad_pcb").exists(), reason="boards not found")

from cuprum.board import copper_layers, load_board, parse_stackup  # noqa: E402
from cuprum.board_json import board_to_json  # noqa: E402
from cuprum.project import ProjectError, find_project  # noqa: E402
from cuprum.server import BoardStore, make_server  # noqa: E402


@pytest.fixture(scope="module")
def project():
    return find_project(POTENCIA)


@pytest.fixture(scope="module")
def board(project):
    return load_board(project.pcb)


@pytest.fixture(scope="module")
def data(project, board):
    return board_to_json(project, board)


def test_project_discovery(project):
    assert project.name == "Potencia"
    assert project.pcb.name == "Potencia.kicad_pcb"
    assert project.pro.name == "Potencia.kicad_pro"
    assert project.sch is not None
    assert find_project(project.pcb).pcb == project.pcb
    assert find_project(project.pro).pcb == project.pcb


def test_project_without_pcb(tmp_path):
    with pytest.raises(ProjectError, match="kicad_pcb"):
        find_project(tmp_path)


def test_copper_layers(board):
    assert [n for _, n in copper_layers(board)] == ["F.Cu", "B.Cu"]


def test_stackup_matches_file(project):
    st = parse_stackup(project.pcb)
    if "(stackup" in project.pcb.read_text():
        assert st["provenance"] == "inferred"
    else:  # the Potencia file has no stackup block: defaults apply
        assert st["provenance"] == "default"
        assert st["copper_um"] == {}
        assert st["board_thickness_mm"] == 1.6


def test_stackup_parser(tmp_path):
    f = tmp_path / "x.kicad_pcb"
    f.write_text('(kicad_pcb (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.07))'
                 ' (layer "dielectric 1" (type "core") (thickness 1.51) (material "FR4"))'
                 ' (layer "B.Cu" (type "copper") (thickness 0.035)))))')
    st = parse_stackup(f)
    assert st["copper_um"] == {"F.Cu": 70.0, "B.Cu": 35.0}
    assert st["board_thickness_mm"] == pytest.approx(1.615)
    assert st["dielectrics"][0]["thickness_mm"] == 1.51
    assert st["provenance"] == "inferred"


def test_board_json(data):
    nets = {n["code"]: n["name"] for n in data["nets"]}
    pads = {p["id"]: p for p in data["pads"]}
    assert nets[pads["J1.2"]["net"]] == "/V_Load"
    assert nets[pads["R5.1"]["net"]] == "/SP1"
    assert 0 not in nets
    x0, y0, x1, y1 = data["bbox"]
    assert x1 > x0 and y1 > y0
    assert data["outline"].startswith("M")
    for layer in ("F.Cu", "B.Cu"):
        assert data["copper"][layer]
        assert all(e["d"].startswith("M") for e in data["copper"][layer])
    assert data["vias"] and data["footprints"]
    assert {"ref", "value", "side", "bbox", "d"} <= set(data["footprints"][0])


@pytest.fixture(scope="module")
def server(project):
    store = BoardStore(project)
    store.load()
    srv = make_server(store, 8830)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        return urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        return e


def test_server_board(server):
    r = _get(server + "/api/board")
    assert r.status == 200 and json.loads(r.read())["project"] == "Potencia"
    r = _get(server + "/api/board", {"Accept-Encoding": "gzip"})
    assert json.loads(gzip.decompress(r.read()))["project"] == "Potencia"


def test_server_static_and_errors(server):
    assert _get(server + "/").status == 200
    r = _get(server + "/static/viewer.js")
    assert r.status == 200 and "javascript" in r.headers["Content-Type"]
    assert _get(server + "/static/../cuprum/server.py").status in (403, 404)
    assert _get(server + "/nope").status == 404
