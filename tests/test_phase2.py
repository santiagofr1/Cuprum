import json
import math
import os
import shutil
import threading
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

import pytest

BOARDS = Path(os.environ.get("CUPRUM_BOARDS", "~/Git/cargaelectronica")).expanduser()
pytestmark = pytest.mark.skipif(not (BOARDS / "Potencia" / "Potencia.kicad_pcb").exists(), reason="boards not found")

from cuprum import config  # noqa: E402
from cuprum.board import board_facts, load_board  # noqa: E402
from cuprum.infer import KIND_ORDER, infer, name_voltage  # noqa: E402
from cuprum.infer_parts import part_power  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.schematic import load_netlist, parse_rating, parse_value  # noqa: E402
from cuprum.server import BoardStore, make_server  # noqa: E402


@pytest.mark.parametrize("text,value", [
    ("4k7", 4700), ("33k", 33000), ("0.1u", 1e-7), ("100nF", 1e-7), ("20m", 0.02), ("0R02", 0.02),
    ("2A", 2), ("500mA", 0.5), ("10uF/50V", 1e-5), ("470p", 4.7e-10), ("2.2k 3W", 2200), ("1M", 1e6)])
def test_parse_value(text, value):
    assert parse_value(text) == pytest.approx(value)


def test_parse_value_none():
    assert parse_value("XT30") is None and parse_value("AMS1117-3.3") is None and parse_value(None) is None


def test_parse_rating():
    r = parse_rating("10uF/50V")
    assert r["value"] == pytest.approx(1e-5) and r["volts"] == 50
    assert parse_rating("2A")["amps"] == 2 and parse_rating("500mA")["amps"] == 0.5
    assert parse_rating("2.2k 3W")["watts"] == 3 and parse_rating("1/4W")["watts"] == 0.25


def test_name_voltage():
    assert name_voltage("+3V3") == 3.3 and name_voltage("/12V") == 12 and name_voltage("+3.3V") == 3.3
    assert name_voltage("VCC_5V") == 5 and name_voltage("VBUS") == 5 and name_voltage("+3V3_ESP") == 3.3
    assert name_voltage("GND") is None and name_voltage("/V_Load") is None


def _load(name):
    p = find_project(BOARDS / name)
    facts = board_facts(p, load_board(p.pcb, fill=False))
    nl = load_netlist(p)
    return p, facts, nl, infer(p, facts, nl)


@pytest.fixture(scope="module")
def pot():
    return _load("Potencia")


@pytest.fixture(scope="module")
def ctl():
    return _load("Control")


def _table(title, inf):
    print(f"\n=== {title}: redes ===")
    for n in sorted(inf.nets.values(), key=lambda x: (KIND_ORDER.index(x.kind.value), x.name)):
        if n.name.startswith("unconnected-"):
            continue
        print(f"{n.name:30} {n.kind.value:10} {n.v_max.value if n.v_max.known else '-':>5}  [{n.kind.why}] [{n.v_max.why}]")
    print(f"=== {title}: reguladores ===")
    for r in inf.regulators.values():
        print(f"{r.ref} {r.value} {r.type} in={r.vin_net} out={r.vout_net} sw={r.sw_net} vout={r.vout.value} [{r.vout.why}]")
    print(f"=== {title}: componentes con calor ===")
    for p in inf.parts.values():
        if p.candidate:
            print(f"{p.ref:5} {p.value:14} {p.why_candidate:34} Tmax={p.t_max_c.value} disipador={p.heatsink.value} [{p.heatsink.why}]")


def test_infer_potencia(pot):
    inf = pot[3]
    _table("Potencia", inf)
    n = inf.nets
    assert n["GND"].kind.value == "ground" and n["GND"].v_max.value == 0
    assert n["+12V"].v_max.value == 12 and n["+5V"].v_max.value == 5 and n["+3.3V"].v_max.value == 3.3
    assert n["/V_Load"].kind.value == "power"
    assert n["Net-(U16-SW)"].kind.value == "switching" and n["Net-(U16-SW)"].v_max.value == 12
    assert n["/SENSE_P"].kind.value == "analog" and n["/SENSE_N"].kind.value == "analog"
    assert n["/SP1"].kind.value == "power" and "R5" in n["/SP1"].kind.why
    assert n["SDA"].kind.value == "signal"
    cands = {r for r, p in inf.parts.items() if p.candidate}
    assert {"R5", "R41", "U16", "U5", "D10", "Q3", "L1"} <= cands
    assert "R2" not in cands
    assert inf.regulators["U16"].type == "switching" and inf.regulators["U16"].vin_net == "+12V"
    assert inf.regulators["U5"].vout.value == 3.3
    assert inf.parts["Q1"].heatsink.value is True and inf.parts["Q1"].heatsink.source == "inferred"
    assert inf.environment["ambient_c"].source == "default" and inf.stackup["F.Cu"].source == "default"
    assert all(v.why for v in inf.environment.values())


def test_infer_control(ctl):
    inf = ctl[3]
    _table("Control", inf)
    assert inf.nets["+3V3_ESP"].v_max.value == 3.3
    assert "AMS1117-3.3 (U10)" in inf.nets["+3V3_ESP"].v_max.why
    assert inf.nets["+5V"].v_max.value == 5
    assert inf.parts["U9"].t_max_c.value == 85


def test_no_schematic(tmp_path, pot):
    folder = tmp_path / "p"
    folder.mkdir()
    shutil.copy(pot[0].pcb, folder / "Potencia.kicad_pcb")
    p = find_project(folder)
    assert p.sch is None and not load_netlist(p).components
    inf = infer(p, pot[1], load_netlist(p))
    assert inf.nets["+12V"].v_max.value == 12 and inf.nets["GND"].kind.value == "ground"


def test_part_power_hook(pot):
    inf = pot[3]
    cases = [config.CurrentCase("c", "/SP1", [{"pad": "R5.1", "amps": 7.25}, {"pad": "Q1.3", "amps": -7.25}])]
    assert part_power(inf, "R5", cases).value == pytest.approx(7.25 ** 2 * 0.02)
    assert not part_power(inf, "R5", []).known
    d10 = [config.CurrentCase("c", "Net-(D10-A)", [{"pad": "D10.2", "amps": -1.5}, {"pad": "J2.2", "amps": 1.5}])]
    assert part_power(inf, "D10", d10).value == pytest.approx(0.45 * 1.5)
    ldo = [config.CurrentCase("c", "+3.3V", [{"pad": "J10.1", "amps": 0.01}, {"pad": "U2.3", "amps": -0.01}])]
    assert part_power(inf, "U5", ldo).value == pytest.approx((5 - 3.3) * 0.01)


def _declared():
    return config.declared_from_dict({
        "environment": {"ambient_c": 30, "airflow": "forced", "air_speed_ms": 1.5, "copper_rise_c": 10, "fab": "jlcpcb"},
        "nets": {"/V_Load": {"kind": "power", "v_max": 60}, 'odd "name"\\x': {"kind": "signal"}},
        "currents": [{"name": 'Carga "plena"', "net": "/V_Load", "fault_amps": 20,
                      "injections": [{"pad": "J1.2", "amps": 14.5}, {"pad": "Q1.2", "amps": -7.25},
                                     {"x": 30.0, "y": 10.0, "layer": "B.Cu", "amps": -7.25}]}],
        "parts": {"R5": {"power_w": 1.05, "heatsink": False, "theta_jb": 0, "t_max_c": 125, "soa": [[1, 60], [10, 6]]}}})


def test_toml_round_trip(tmp_path):
    d = _declared()
    path = tmp_path / "cuprum.toml"
    config.save_toml(path, d, "Potencia")
    text = path.read_text()
    assert text.startswith("# Cuprum settings for Potencia. Only values you declared are stored; the rest is inferred on every run.")
    assert "source" not in text
    tomllib.loads(text)
    assert config.load_toml(path).to_dict() == d.to_dict()
    config.save_toml(path, config.load_toml(path), "Potencia")
    assert path.read_text() == text  # stable
    assert config.load_toml(tmp_path / "nope.toml").to_dict()["currents"] == []


@pytest.fixture(scope="module")
def ctx(pot):
    facts = pot[1]
    pads = {p["id"]: p["net"] for p in facts["pads"]}
    return config.Ctx(facts["nets"], facts["layers"], pads.get, lambda x, y, layer, net: (x, y) == (30.0, 10.0))


def _case(**kw):
    c = {"name": "c", "net": "/V_Load", "fault_amps": 0,
         "injections": [{"pad": "J1.2", "amps": 14.5}, {"pad": "Q1.2", "amps": -7.25}, {"pad": "Q2.2", "amps": -7.25}]}
    c.update(kw)
    return {"currents": [c]}


def _paths(errors):
    return {e["path"]: e["message"] for e in errors}


def test_validation(ctx):
    d, e = config.validate(_case(), ctx)
    assert not e and d.currents[0].net == "/V_Load"
    _, e = config.validate(_case(injections=[{"pad": "J1.2", "amps": 14.5}, {"pad": "Q1.2", "amps": -7.0}]), ctx)
    assert "do not sum to 0" in _paths(e)["currents[0].injections"]
    _, e = config.validate(_case(injections=[{"pad": "J1.3", "amps": 1}, {"pad": "Q1.2", "amps": -1}]), ctx)
    assert "net 'GND'" in _paths(e)["currents[0].injections[0].pad"]
    _, e = config.validate(_case(injections=[{"pad": "ZZ.1", "amps": 1}, {"pad": "Q1.2", "amps": -1}]), ctx)
    assert "does not exist" in _paths(e)["currents[0].injections[0].pad"]
    _, e = config.validate(_case(injections=[{"x": 1, "y": 2, "layer": "F.Cu", "amps": 1}, {"pad": "Q1.2", "amps": -1}]), ctx)
    assert "is not on copper" in _paths(e)["currents[0].injections[0]"]
    for inj in ([{"pad": "J1.2", "amps": 1}], [{"pad": "J1.2", "amps": 1}, {"pad": "Q1.2", "amps": 1}], []):
        _, e = config.validate(_case(injections=inj), ctx)
        assert "at least one entry and one exit point" in _paths(e)["currents[0].injections"]
    _, e = config.validate(_case(net="/nada"), ctx)
    assert "currents[0].net" in _paths(e)
    _, e = config.validate({"nets": {"GND": {"kind": "bogus", "v_max": -1}}, "environment": {"ambient_c": math.inf, "fab": "x"},
                            "parts": {"R5": {"power_w": -1, "heatsink": 1}}}, ctx)
    assert {'nets."GND".kind', 'nets."GND".v_max', "environment.ambient_c", "environment.fab",
            "parts.R5.power_w", "parts.R5.heatsink"} <= set(_paths(e))
    _, e = config.validate({"currents": [_case()["currents"][0]] * 2}, ctx)
    assert "currents[1].name" in _paths(e)


def test_merged_provenance(pot, tmp_path):
    p, facts, nl, inf = pot
    d = _declared()
    (tmp_path / "cuprum.toml").write_text(config.toml_text(d, "Potencia"))
    from dataclasses import replace
    proj = replace(p, dir=tmp_path)
    m = config.merged(proj, facts, nl, inf)
    assert m["environment"]["ambient_c"]["source"] == "declared" and m["environment"]["ambient_c"]["value"] == 30
    n = {x["name"]: x for x in m["nets"]}
    assert n["/V_Load"]["v_max"]["source"] == "declared"
    assert n["+12V"]["v_max"]["source"] == "inferred" and n["+12V"]["v_max"]["why"]
    assert [x["kind"]["value"] for x in m["nets"]][0] == "power"
    parts = {x["ref"]: x for x in m["parts"]}
    assert parts["R5"]["power_w"]["source"] == "declared" and parts["R41"]["power_w"]["source"] == "missing"
    assert m["currents"][0]["fault_amps"]["value"] == 20


@pytest.fixture()
def tmp_server(tmp_path):
    folder = tmp_path / "Potencia"
    shutil.copytree(BOARDS / "Potencia", folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    store = BoardStore(find_project(folder))
    store.load()
    srv = make_server(store, 8850)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", folder
    srv.shutdown()
    srv.server_close()


def _req(url, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(r)
    except urllib.error.HTTPError as e:
        resp = e
    return resp.status, json.loads(resp.read())


def test_server_config(tmp_server):
    url, folder = tmp_server
    st, m = _req(url + "/api/config")
    assert st == 200 and m["environment"]["ambient_c"]["source"] == "default"
    assert not (folder / "cuprum.toml").exists()
    st, inf = _req(url + "/api/infer")
    assert st == 200 and inf["nets"]["GND"]["kind"]["value"] == "ground" and inf["regulators"]["U16"]["type"] == "switching"
    st, e = _req(url + "/api/config", "PUT", _case(injections=[{"pad": "J1.2", "amps": 1}]))
    assert st == 400 and e["errors"][0]["path"] == "currents[0].injections"
    assert not (folder / "cuprum.toml").exists()
    body = _case(name="Carga a plena corriente", fault_amps=30)
    body["environment"] = {"ambient_c": 31}
    body["nets"] = {"/V_Load": {"v_max": 60}}
    body["parts"] = {"R5": {"power_w": 1.05}}
    st, m = _req(url + "/api/config", "PUT", body)
    assert st == 200 and m["currents"][0]["fault_amps"]["value"] == 30
    saved = tomllib.loads((folder / "cuprum.toml").read_text())
    assert saved["currents"][0]["name"] == "Carga a plena corriente" and saved["environment"] == {"ambient_c": 31}
    st, m = _req(url + "/api/config")
    assert m["environment"]["ambient_c"]["source"] == "declared"
    # a free point on the V_Load strip (B.Cu) is accepted, one off the net is rejected
    pad = next(p for p in _req(url + "/api/board")[1]["pads"] if p["id"] == "J1.2")
    pt = {"x": pad["x"], "y": pad["y"], "layer": "F.Cu", "amps": 1.0}
    ok = _case(injections=[pt, {"pad": "Q1.2", "amps": -1.0}])
    assert _req(url + "/api/config", "PUT", ok)[0] == 200
    bad = _case(injections=[dict(pt, x=-500.0), {"pad": "Q1.2", "amps": -1.0}])
    assert _req(url + "/api/config", "PUT", bad)[0] == 400
