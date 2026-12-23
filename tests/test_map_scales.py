"""Colour scales of the maps (#93) and values at a point (#92): the pure functions, and the routes over a run written by
hand on a small board."""
import http.client
import io
import json
import re
import threading
import urllib.parse
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cuprum import results
from cuprum.api.http import make_server
from cuprum.checks.maps import PALETTES, POTENTIAL_STOPS, colorize, npz, overlay
from cuprum.geometry import Grid
from cuprum.project import find_project
from cuprum.session import Session
from phase5_common import TOML5, copy_load
from server_common import AUTH

ROOT = Path(__file__).resolve().parent.parent
RUN = "20260101-000000-000"


def test_the_frontend_has_the_same_palettes():
    text = (ROOT / "frontend" / "src" / "scales" / "logic.ts").read_text(encoding="utf-8")
    there = {name: c.split() for name, c in re.findall(r'(\w+): sampled\("([0-9a-f ]+)"\)', text)}
    assert there == {name: [c[1:] for _p, c in stops] for name, stops in PALETTES.items()}


def test_out_of_range_saturates_or_hides():
    v = np.array([[0.0, 5.0, 10.0, 20.0]])
    img = colorize(v, v >= 0, 5.0, 10.0, POTENTIAL_STOPS)
    assert (img[0, 0] == img[0, 1]).all() and (img[0, 3] == img[0, 2]).all() and (img[..., 3] > 0).all()
    assert list(colorize(v, v >= 0, 5.0, 10.0, POTENTIAL_STOPS, hide=True)[0, :, 3] > 0) == [False, True, True, False]
    # a stored value a hair under the minimum (13 bits are kept) is not out of range
    assert colorize(np.array([[4.9999]]), np.array([[True]]), 5.0, 10.0, POTENTIAL_STOPS, hide=True)[0, 0, 3] > 0


def test_a_log_scale_puts_the_geometric_mean_in_the_middle():
    stops = [(0.0, "#000000"), (1.0, "#c8c8c8")]
    v = np.array([[1.0, 10.0, 100.0, -3.0]])
    assert list(colorize(v, v > -9, 1.0, 100.0, stops, log=True)[0, :, 0]) == [0, 100, 200, 0]


def test_drawn_scale():
    bar = {"min": 0.0, "max": 50.0, "stops": [[0, "#000000"], [1, "#ffffff"]]}
    assert results.drawn_scale(bar, {}) == {"min": 0.0, "max": 50.0, "stops": bar["stops"], "log": False, "hide": False}
    log = results.drawn_scale(bar, {"scale": "log", "palette": "viridis", "outside": "hide"})
    assert (log["min"], log["log"], log["hide"], log["stops"][0][1]) == (0.05, True, True, "#440154")
    assert results.drawn_scale(dict(bar, max=-1.0, min=-5.0), {"scale": "log"})["log"] is False
    with pytest.raises(ValueError):
        results.drawn_scale(bar, {"scale": "log", "min": 0.0})


def test_value_at_follows_the_raster():
    grid = Grid(0.5, (10.0, 20.0, 12.0, 21.0))                  # cell (i, j) is centred at (10 + j/2, 20 + i/2)
    values = np.arange(grid.ny * grid.nx, dtype=float).reshape(grid.ny, grid.nx)
    values[1, 1] = np.nan                                       # no copper there
    bbox = (grid.x0 - 0.25, grid.y0 - 0.25, grid.x0 + (grid.nx - 0.5) * 0.5, grid.y0 + (grid.ny - 0.5) * 0.5)
    for x, y in ((10.0, 20.0), (11.2, 20.6), (12.2, 21.2), (9.8, 19.8)):
        assert results.value_at(values, bbox, x, y) == values[grid.cell(x, y)]
    assert results.value_at(values, bbox, 10.5, 20.5) is None   # outside the copper
    for x, y in ((9.7, 20.0), (10.0, 19.7), (12.3, 20.0), (10.0, 21.3)):
        assert results.value_at(values, bbox, x, y) is None     # outside the picture


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder, TOML5)
    session = Session.open(find_project(folder))
    board = session.state.board
    bbox = list(board.bbox)
    ys, xs = np.mgrid[0:40, 0:60]
    values = xs.astype(float)                                   # 0 at the left edge of the board, 59 at the right
    a = overlay("potential:0:F.Cu", "Potential", "F.Cu", "case one", values, values >= 0, bbox, 0, 59, "mV", "potential",
                POTENTIAL_STOPS)
    old = dict(a, id="temperature:s:F.Cu", title="Old", case="s")          # the picture only
    row = {"id": "voltage.drop", "group": "Voltage", "title": "Drop", "needs": [], "status": "pass", "summary": "",
           "elapsed_s": 0.1, "findings": [], "data": {}, "overlays": [a, old]}
    kept = a.pop("npz")
    old.pop("npz")
    results.write(session.project, {"id": RUN, "started": "2026-01-01T00:00:00", "elapsed_s": 0.1, "mode": "full",
                                    "checks": [row]}, {a["id"]: kept})
    session = Session.open(find_project(folder))                # it reads the latest results when it opens
    srv = make_server(session, 9130)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1], session
    srv.shutdown()
    srv.server_close()
    mp.undo()


def ask(port, path, **query):
    url = path + ("?" + urllib.parse.urlencode(query) if query else "")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        conn.request("GET", url, headers=AUTH)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def colours(png):
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))


def test_the_map_route_colours_again(app):
    port, _ = app
    path = f"/api/results/{RUN}/maps/potential%3A0%3AF.Cu"
    plain = colours(ask(port, path)[1])
    status, body = ask(port, path, palette="viridis")
    assert status == 200 and tuple(colours(body)[0, 0][:3]) == (0x44, 0x01, 0x54) != tuple(plain[0, 0][:3])
    hidden = colours(ask(port, path, min=20, max=40, outside="hide")[1])
    assert list(hidden[0, [0, 19, 20, 40, 41, 59], 3] > 0) == [False, False, True, True, False, False]
    log = colours(ask(port, path, scale="log")[1])
    assert not np.array_equal(log, plain) and np.array_equal(log[0, -1], plain[0, -1])
    for bad in ({"palette": "jet"}, {"scale": "cubic"}, {"outside": "x"}, {"min": 0, "max": 1, "scale": "log"},
                {"min": 3, "max": 1}, {"min": 3}):
        assert ask(port, path, **bad)[0] == 400, bad
    # the run kept no values of the other: its picture, whatever is asked
    other = f"/api/results/{RUN}/maps/temperature%3As%3AF.Cu"
    assert ask(port, other, palette="viridis")[1] == ask(port, other)[1]


def test_the_runs_say_which_maps_kept_values(app):
    port, _ = app
    for path in ("/api/results/latest", f"/api/results/{RUN}/summary"):
        maps = json.loads(ask(port, path)[1])["checks"][0]["overlays"]
        assert [o.get("values") for o in maps] == [True, None]


def test_the_probe_route(app):
    port, session = app
    board = session.state.board
    net, copper = max(board.copper_by_net("F.Cu").items(), key=lambda kv: kv[1].area)
    at = copper.representative_point()
    status, body = ask(port, f"/api/results/{RUN}/probe", x=at.x, y=at.y, layer="F.Cu")
    found = json.loads(body)
    assert status == 200 and (found["net"], found["layer"]) == (net, "F.Cu")
    column = int((at.x - board.bbox[0]) / (board.bbox[2] - board.bbox[0]) * 60)
    one, two = found["values"]
    assert one == {"map_id": "potential:0:F.Cu", "kind": "potential", "label": "potential", "value": column, "unit": "mV",
                   "case": "case one", "stored": True}
    assert (two["kind"], two["value"], two["stored"]) == ("temperature", None, False)
    outside = json.loads(ask(port, f"/api/results/{RUN}/probe", x=board.bbox[0] - 5, y=at.y, layer="F.Cu")[1])
    assert outside["net"] is None and [v["value"] for v in outside["values"]] == [None, None]
    assert [v["map_id"] for v in json.loads(ask(port, "/api/results/latest/probe", x=1, y=1, layer="B.Cu")[1])["values"]] == []
    assert ask(port, f"/api/results/{RUN}/probe", x=1, y=1, layer="In9.Cu")[0] == 400
    assert ask(port, f"/api/results/{RUN}/probe", x="nan", y=1, layer="F.Cu")[0] == 400
    assert ask(port, "/api/results/20200101-000000-000/probe", x=1, y=1, layer="F.Cu")[0] == 404


def test_the_report_keeps_the_scale(app):
    port, session = app
    plain = ask(port, "/api/report")[1].decode()
    scales = json.dumps({"potential:0:F.Cu": {"min": 1, "max": 40, "scale": "log", "palette": "cividis", "outside": "hide"}})
    status, body = ask(port, "/api/report", scales=scales)
    text = body.decode()
    drawn = json.loads(re.search(r'id="results-data">(.*?)</script>', text)[1])["checks"][0]["overlays"][0]["colorbar"]
    assert status == 200 and drawn["label"] == "potential · log scale · cividis · out of range hidden"
    assert (drawn["min"], drawn["max"], drawn["stops"][0][1]) == (1, 40, "#00224e")
    assert "log scale" not in re.search(r'id="results-data">(.*?)</script>', plain)[1]      # the page's own strings aside
    assert ask(port, "/api/report")[1].decode() == plain            # the stored report is not replaced
    for bad in ("x", "[1]", '{"a": {"palette": "jet"}}', '{"potential:0:F.Cu": {"min": 0, "scale": "log"}}'):
        assert ask(port, "/api/report", scales=bad)[0] == 400, bad
