"""Phase 3: DC solver vs the old caida.py, checks, runner, server endpoints and --run (all on tmp copies)."""
import base64
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest

BOARDS = Path(os.environ.get("CUPRUM_BOARDS", "~/Git/cargaelectronica")).expanduser()
pytestmark = pytest.mark.skipif(not (BOARDS / "Potencia" / "Potencia.kicad_pcb").exists(), reason="boards not found")

from cuprum.board import board_facts, load_board  # noqa: E402
from cuprum.checks import all_checks  # noqa: E402
from cuprum.checks.voltage_clear import held_voltage, required_mm  # noqa: E402
from cuprum.infer import infer  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.runner import RunInput, make_context, run_all  # noqa: E402
from cuprum.schematic import load_netlist  # noqa: E402
from cuprum.server import BoardStore, make_server  # noqa: E402
from cuprum.solvers import width as W  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TOML = """\
[environment]
copper_um = { "F.Cu" = 70, "B.Cu" = 70 }

[nets."/V_Load"]
v_max = 60

[[currents]]
name = "V_Load"
net = "/V_Load"
injections = [ { pad = "J1.2", amps = 14.5 }, { pad = "Q1.2", amps = -7.25 }, { pad = "Q2.2", amps = -7.25 } ]

[[currents]]
name = "SP1"
net = "/SP1"
injections = [ { pad = "Q1.3", amps = 7.25 }, { pad = "R5.1", amps = -7.25 } ]

[[currents]]
name = "SP2"
net = "/SP2"
injections = [ { pad = "Q2.3", amps = 7.25 }, { pad = "R41.1", amps = -7.25 } ]

[[currents]]
name = "GND return"
net = "GND"
fault_amps = 30
injections = [ { pad = "J1.3", amps = -14.5 }, { pad = "R5.2", amps = 7.25 }, { pad = "R41.2", amps = 7.25 } ]
"""

# Numbers printed by the old tool (reads, writes nothing):
#   ~/.local/src/autorouters/venv/bin/python ~/Git/cargaelectronica/Verificacion/caida.py Potencia.kicad_pcb config_potencia.py
# Same 70 um copper, 0.2 mm grid, mV relative to the first injection of each case.
OLD_DROPS = {"GND return": {"R5.2": 6.90, "R41.2": 9.99}, "V_Load": {"Q1.2": -15.52, "Q2.2": -24.28},
             "SP1": {"R5.1": -1.53}, "SP2": {"R41.1": -1.53}}
OLD_PROBES = {"U1.4": 5.385, "U17.4": 4.137, "U3.3": 5.661, "U2.2": 8.753, "U7.4": 8.733, "U8.4": 8.012, "U6.2": 8.782}
OLD_LOSS_W = {"V_Load": 0.29, "GND return": 0.12}


def close(a, b):
    return abs(a - b) <= max(0.1, 0.10 * abs(b))


def copy_project(tmp_path, name="Potencia", toml=TOML, boards=BOARDS):
    folder = tmp_path / name
    shutil.copytree(boards / name, folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    if toml:
        (folder / "cuprum.toml").write_text(toml)
    return folder


def load_env(folder):
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(project, board)
    nl = load_netlist(project)
    inp = RunInput(board, facts, nl, infer(project, facts, nl))
    return project, inp, make_context(project, inp)


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return load_env(copy_project(tmp_path_factory.mktemp("p3")))


@pytest.fixture(scope="module")
def old_env(old_boards, tmp_path_factory):
    """The board the OLD_* numbers belong to."""
    return load_env(copy_project(tmp_path_factory.mktemp("p3old"), boards=old_boards))


def run_check(ctx, cid):
    check = next(c for c in all_checks() if c.id == cid)
    t = time.time()
    res = check.run(ctx)
    print(f"\n{cid}: {res.status} in {time.time() - t:.2f}s - {res.summary}")
    return res


def test_dc_matches_old_tool(old_env):
    ctx = old_env[2]
    for case in ctx.cases():
        t = time.time()
        res = ctx.dc(case)
        print(f"\n{case.name}: {time.time() - t:.1f}s step {res.step} loss {res.loss_w:.3f} W")
        assert time.time() - t < 20 and not res.errors
        for d in res.drops[1:]:
            assert close(d["mv"], OLD_DROPS[case.name][d["label"]]), (case.name, d["label"], d["mv"])
        if case.name in OLD_LOSS_W:
            assert res.loss_w == pytest.approx(OLD_LOSS_W[case.name], rel=0.1)
        if case.name == "GND return":
            for pad, old in OLD_PROBES.items():
                mv = res.pad_potential(ctx.pads(pad)) * 1000
                print(f"  probe {pad}: {mv:.3f} mV (old {old})")
                assert close(mv, old), (pad, mv, old)


def test_current_conservation(env):
    ctx = env[2]
    res = ctx.dc(ctx.cases()[0])
    cross = [v["amps"] for v in res.vias]
    assert max(cross) < 14.5 and res.step == 0.2
    assert res.loss_w > res.via_loss_w >= 0


def test_density_check(env):
    ctx = env[2]
    res = run_check(ctx, "current.density")
    assert res.status in ("pass", "warn", "fail") and res.overlays
    ov = next(o for o in res.overlays if o["layer"] == "B.Cu" and o["case"] == "V_Load")
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(ov["png_base64"])))
    x0, y0, x1, y1 = ov["bbox"]
    assert im.mode == "RGBA" and max(im.size) <= 1500
    assert abs(im.width / im.height - (x1 - x0) / (y1 - y0)) < 0.02
    assert ov["colorbar"]["max"] == 1.5 and np.array(im)[..., 3].max() > 0 and np.array(im)[..., 3].min() == 0
    for f in res.findings:
        assert f.where["layer"] and f.where["net"] and f.provenance
    print("\n".join(f"  {f.severity}: {f.message}" for f in res.findings))


def test_capacity_vias_fusing(env):
    ctx = env[2]
    cap = run_check(ctx, "current.capacity")
    assert cap.status == "info" and cap.findings and all("narrowest neck" in f.message for f in cap.findings)
    assert run_check(ctx, "current.vias").status in ("pass", "warn", "fail")
    fus = run_check(ctx, "current.fusing")
    assert fus.status in ("pass", "warn", "fail") and fus.data["rows"][0]["case"] == "GND return"


def test_voltage_checks(env):
    ctx = env[2]
    drop = run_check(ctx, "voltage.drop")
    assert len(drop.overlays) == 8 and "largest drop" in drop.summary
    gnd = run_check(ctx, "voltage.ground")
    assert "differential" in gnd.summary and any(f.where["refs"] == ["U1"] for f in gnd.findings)
    kel = run_check(ctx, "voltage.kelvin")
    text = " ".join(f.message for f in kel.findings)
    for needle in ("R5 ", "R41 ", "R12.2", "R13.2", "R42.2", "R46.2"):
        assert needle in text, needle
    print("\n".join(f"  {f.severity}: {f.message}" for f in kel.findings))
    clr = run_check(ctx, "voltage.clearance")
    assert clr.status in ("pass", "warn", "fail")
    print("\n".join(f"  {f.severity}: {f.message}" for f in clr.findings))
    print(clr.data["rows"])


def test_without_data(tmp_path):
    folder = copy_project(tmp_path, toml=None)
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(project, board)
    nl = load_netlist(project)
    res = run_all(project, RunInput(board, facts, nl, infer(project, facts, nl)))
    by = {c["id"]: c for c in res["checks"]}
    assert by["current.density"]["status"] == "skipped" and "No current cases" in by["current.density"]["summary"]
    assert by["current.capacity"]["status"] == "info" and by["current.capacity"]["findings"]
    assert by["voltage.clearance"]["status"] in ("warn", "fail", "info")     # voltages are missing: never a pass
    assert (folder / "cuprum-results" / "latest.json").exists()


def test_formulas():
    assert W.ipc_current(1.0, 35, 10) == pytest.approx(2.39, abs=0.05)
    assert W.onderdonk_current(0.07, 25) == pytest.approx(20.2, abs=0.5)
    assert required_mm(60, True) == 0.6 and required_mm(60, False) == 0.1 and required_mm(600, True) == pytest.approx(2.5 + 0.5)
    assert held_voltage(0.6, True) == 150
    mask = np.zeros((60, 80), bool)
    mask[20:40, 5:75] = True        # strip 20 cells tall
    mask[28:32, 30:50] = False      # a slot narrows it
    w, edt = W.local_width(mask, 0.2)
    assert w[30, 10] == pytest.approx(4.0, abs=0.5) and w[21, 40] < 2.5 and w[0, 0] == 0
    sk = W.prune_to_terminals(W.medial_cells(edt), np.zeros_like(mask))
    assert 0 < sk.sum() <= W.medial_cells(edt).sum()


def test_runner_errors_are_caught(env, monkeypatch):
    from cuprum.checks import Check, _REGISTRY
    boom = Check("test.boom", "Integrity", "Boom", [], lambda ctx: 1 / 0)
    monkeypatch.setattr("cuprum.runner.all_checks", lambda: [boom])
    res = run_all(env[0], env[1])
    row = res["checks"][0]
    assert row["status"] == "fail" and "internal error" in row["summary"] and "ZeroDivisionError" in row["data"]["traceback"]


def test_server_run_and_sse(tmp_path):
    folder = copy_project(tmp_path)
    store = BoardStore(find_project(folder))
    store.load()
    srv = make_server(store, 8871)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/results/latest")
        assert e.value.code == 404
        plan = json.load(urllib.request.urlopen(base + "/api/checks"))
        assert {c["id"] for c in plan} >= {"integrity.drc", "current.density", "voltage.kelvin"}
        run = json.load(urllib.request.urlopen(urllib.request.Request(base + "/api/run", method="POST")))
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(base + "/api/run", method="POST"))
        assert e.value.code == 409
        kinds, checks = [], []
        with urllib.request.urlopen(base + f"/api/run/{run['id']}/events", timeout=120) as r:
            kind = None
            for line in r:
                line = line.decode().strip()
                if line.startswith("event:"):
                    kind = line[6:].strip()
                    kinds.append(kind)
                elif line.startswith("data:") and kind == "check":
                    checks.append(json.loads(line[5:])["id"])
        assert kinds[0] == "progress" and kinds[-1] == "done" and len(checks) == len(plan)
        latest = json.load(urllib.request.urlopen(base + "/api/results/latest"))
        assert len(latest["checks"]) == len(plan) and latest["counts"]["fail"] >= 0
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_run(tmp_path):
    folder = copy_project(tmp_path)
    t = time.time()
    p = subprocess.run([str(REPO / "cuprum.sh"), str(folder), "--run"], capture_output=True, text=True, timeout=300)
    print(f"\n--run took {time.time() - t:.1f}s exit {p.returncode}\n{p.stdout}")
    assert p.returncode in (0, 1)
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("[")]
    assert len(lines) == len(all_checks()) and all(ln.split("]")[0][1:] in ("PASS", "WARN", "FAIL", "INFO", "SKIP") for ln in lines)
    assert (p.returncode == 1) == any(ln.startswith("[FAIL]") for ln in lines)
    data = json.loads((folder / "cuprum-results" / "latest.json").read_text())
    assert data["project"] == "Potencia" and data["checks"]


def test_copper_override_roundtrip(tmp_path):
    from cuprum import config
    folder = copy_project(tmp_path)
    d = config.load_toml(folder / "cuprum.toml")
    assert d.environment.copper_um == {"F.Cu": 70, "B.Cu": 70}
    out = tmp_path / "x.toml"
    config.save_toml(out, d, "Potencia")
    assert config.load_toml(out).environment.copper_um == {"F.Cu": 70, "B.Cu": 70}
    from cuprum.config_validate import Ctx, validate
    ctx = Ctx([], ["F.Cu", "B.Cu"], lambda p: None, lambda *a: True)
    assert validate({"environment": {"copper_um": {"F.Cu": 70}}}, ctx)[1] == []
    assert validate({"environment": {"copper_um": {"In9.Cu": 70}}}, ctx)[1]


def test_invalid_case_is_skipped(env, tmp_path, monkeypatch):
    from dataclasses import replace
    bad = TOML + '\n[[currents]]\nname = "Bad"\nnet = "/V_Load"\ninjections = [ { pad = "J1.2", amps = 3 } ]\n'
    (tmp_path / "cuprum.toml").write_text(bad)
    project = replace(env[0], dir=tmp_path)
    ctx = make_context(project, env[1])
    assert "Bad" not in [c.name for c in ctx.cases()] and ctx.skipped[0][0] == "Bad"
    density = next(c for c in all_checks() if c.id == "current.density")
    monkeypatch.setattr("cuprum.runner.all_checks", lambda: [density])
    res = run_all(project, env[1])
    row = res["checks"][0]
    notes = [f for f in row["findings"] if f["severity"] == "info" and "'Bad' skipped" in f["message"]]
    assert notes and row["status"] in ("pass", "warn", "fail")
    for f in row["findings"]:
        if f["data"].get("ratio"):
            assert " near " in f["message"] and "x" in f["where"] and "y" in f["where"]


def test_checks_endpoint_does_not_wait_for_a_run(tmp_path):
    folder = copy_project(tmp_path)
    store = BoardStore(find_project(folder))
    store.load()
    srv = make_server(store, 8873)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    held, release = threading.Event(), threading.Event()

    def hold():
        with store.lock:
            held.set()
            release.wait(30)
    t = threading.Thread(target=hold)
    t.start()
    held.wait(5)
    try:
        t0 = time.time()
        plan = json.load(urllib.request.urlopen(base + "/api/checks", timeout=5))
        assert plan and time.time() - t0 < 3
    finally:
        release.set()
        t.join()
        srv.shutdown()
        srv.server_close()
