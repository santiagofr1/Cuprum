"""Point to point resistance (#42): numbers computed by hand, the errors, the endpoint and the command line."""
import json
import math
import threading

import pytest
from shapely.geometry import Polygon, box

from boards_common import copy_board
from cuprum import resistance
from cuprum.__main__ import main
from cuprum.model.board import BoardModel, Footprint, Layer, Pad, Track, Via
from cuprum.api.http import make_server
from cuprum.session import Session
from cuprum.solvers import dc
from test_server_safety import JSON, raw

RHO = 1.72e-8
# the strip board: 100 x 10 mm of 70 um copper between two pads as wide as it
STRIP_OHMS = RHO * 0.100 / (0.010 * 70e-6)


def layers():
    return (Layer("F.Cu", "F.Cu"), Layer("B.Cu", "B.Cu"))


def pad(ref, net, x, layer="F.Cu", size=2.0):
    return Footprint(ref, "", "", "F", x, 10, True, (Pad(ref, "1", net, "smd", x, 10, (size, size), (0, 0),
                                                        {layer: box(x - size / 2, 10 - size / 2, x + size / 2, 10 + size / 2)}),))


def two_layers():
    """/P: 2 mm wide, J1 on F.Cu at x=10, a 0.3 mm via at x=30, on to J2 on B.Cu at x=50. /Q apart; J4 of /P alone."""
    return BoardModel(layers(), {"/P": 1, "/Q": 2}, {}, (0, 0, 80, 20), Polygon(),
                      (Track("/P", "F.Cu", (10, 10), (30, 10), 2), Track("/P", "B.Cu", (30, 10), (50, 10), 2)),
                      (Via("/P", 30, 10, 0.3, {"F.Cu": 1.0, "B.Cu": 1.0}),),
                      footprints=(pad("J1", "/P", 10), pad("J2", "/P", 50, "B.Cu"), pad("J3", "/Q", 60), pad("J4", "/P", 70),
                                  pad("J5", "", 75)))


def stack(board):
    return dc.Stack.from_board(board, {"F.Cu": 35, "B.Cu": 35}, {"board_thickness_mm": 1.6, "dielectrics": []})


def ohms(board, a, b, **kw):
    return resistance.solve(board, stack(board), a, b, **kw)[3]


@pytest.mark.parametrize("triangles", [True, False])
def test_series_through_a_via(triangles):
    """rho L / (w t) of each track from the edge of its pad to the via, plus rho h / (pi d plating) of the barrel. The pads
    and the spreading into the via add a little, the grid rounds the width."""
    tracks = 2 * RHO * 0.019 / (0.002 * 35e-6)
    barrel = RHO * 1.6e-3 / (math.pi * 0.3e-3 * 25e-6)
    found = ohms(two_layers(), "J1.1", "J2.1", triangles=triangles)
    assert found == pytest.approx(tracks + barrel, rel=0.06)
    assert ohms(two_layers(), "J2.1", "J1.1", triangles=triangles) == pytest.approx(found, rel=0.01)


def test_points_add_up_along_a_track():
    """Between two points of the same track: rho L / (w t)."""
    found = ohms(two_layers(), "14,10,F.Cu", "26,10,F.Cu")
    assert found == pytest.approx(RHO * 0.012 / (0.002 * 35e-6), rel=0.08)


@pytest.mark.parametrize("a, b, message", [
    ("J9.1", "J1.1", "Unknown pad 'J9.1'"),
    ("J1.1", "J3.1", "both ends must be on the same net"),
    ("J5.1", "J1.1", "not on any net"),
    ("J1.1", "J1.1", "same point or overlap"),
    ("J1.1", "10,10,F.Cu", "same point or overlap"),
    ("J1.1", "J4.1", "not connected by copper on net /P"),
    ("J1.1", "20,18,F.Cu", "not on the copper of any net"),
    ("J1.1", "20,10,In1.Cu", "Unknown layer 'In1.Cu'"),
    ("J1.1", "20,10", "is not a point"),
    ("J1.1", "a,b,F.Cu", "is not a point"),
    ("J1.1", "nan,10,F.Cu", "is not a point"),
])
def test_errors(a, b, message):
    with pytest.raises(ValueError, match=message.replace(".", r"\.")):
        resistance.solve(two_layers(), stack(two_layers()), a, b)


def test_maps():
    board = two_layers()
    a, b, res, found = resistance.solve(board, stack(board), "J1.1", "J2.1")
    got = resistance.answer(a, b, res, found)
    assert got["net"] == "/P" and got["ohms"] == found
    assert [(m["id"], m["layer"]) for m in got["maps"]] == [("density", "B.Cu"), ("density", "F.Cu"), ("potential", "B.Cu"), ("potential", "F.Cu")]
    assert all(m["png_base64"].startswith("iVBOR") for m in got["maps"])
    density, voltage = got["maps"][0]["colorbar"], got["maps"][2]["colorbar"]
    assert density["max"] == pytest.approx(1 / 2, rel=0.15)                 # 1 A over 2 mm
    assert voltage["max"] == pytest.approx(found * 1000, rel=0.05)


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = copy_board(tmp_path, "strip")
    store = Session()
    srv = make_server(store, 8930)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield store, srv.server_address[1], folder
    srv.shutdown()
    srv.server_close()


def post(port, body, **kw):
    status, data = raw(port, "POST", "/api/resistance", json.dumps(body).encode(), JSON, **kw)
    return status, json.loads(data)


def test_endpoint(served):
    store, port, folder = served
    assert post(port, {"a": "J1.1", "b": "J2.1"})[0] == 409                  # nothing is open
    store.open_project(str(folder))
    toml = (folder / "cuprum.toml").read_bytes()
    with store.lock, store.toml_lock:                                        # it needs neither lock
        status, got = post(port, {"a": "J1.1", "b": "J2.1"})
    assert status == 200 and got["net"] == "/STRIP"
    assert got["ohms"] == pytest.approx(STRIP_OHMS, rel=0.01)                # 70 um, as cuprum.toml declares
    assert (folder / "cuprum.toml").read_bytes() == toml and not (folder / "cuprum-results").exists()
    for body in ({}, [], {"a": "J1.1"}, {"a": 1, "b": 2}):
        assert post(port, body)[0] == 400
    status, got = post(port, {"a": "J1.1", "b": "J1.1"})
    assert status == 400 and "same point" in got["error"]
    assert post(port, {"a": "J1.1", "b": "J2.1"}, host="evil.example")[0] == 403
    assert raw(port, "POST", "/api/resistance", b"{}", dict(JSON, Origin="http://evil.example"))[0] == 403
    assert raw(port, "POST", "/api/resistance", b"{}", {"Content-Type": "text/plain"})[0] == 415


def test_command_line(tmp_path, capsys):
    folder = str(copy_board(tmp_path, "strip"))
    assert main([folder, "--resistance", "J1.1", "J2.1"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("J1.1 to J2.1 on /STRIP: ")
    assert float(out.split(": ")[1].split()[0]) == pytest.approx(STRIP_OHMS * 1000, rel=0.01)
    assert main([folder, "--resistance", "J1.1", "J9.1"]) == 1
    assert "Unknown pad" in capsys.readouterr().err
    assert main([folder, "--resistance", "J1.1", "-3,4,F.Cu"]) == 1          # a point, not an option
    assert "not on the copper" in capsys.readouterr().err
    assert main([folder, "--resistance", "J1.1", "J2.1", "--run"]) == 1
