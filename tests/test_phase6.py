"""Phase 6: switching, EMC, assembly, circuit and history checks, and the HTML report (on tmp copies of the boards)."""
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from cuprum.checks import all_checks
from cuprum.checks import assembly, circuit, emc, history, switching
from phase5_common import BOARDS, REPO, TOML5, check, make_env, need_boards

LAZO = BOARDS / "Verificacion" / "lazo.py"
LAZO_PY = Path.home() / ".local/src/autorouters/venv/bin/python"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("p6"), TOML5)


def pad_xy(inp, pad_id):
    p = next(p for p in inp.facts["pads"] if p["id"] == pad_id)
    return p["x"], p["y"]


# ---------------------------------------------------------------- switching
@need_boards
def test_hot_loop_finds_u16_and_its_input_capacitors(env):
    project, inp, ctx = env
    res = check(ctx, "switching.hotloop")
    loop = res.data["loops"][0]
    assert loop["regulator"] == "U16" and loop["cap"] == "C41"          # C41 (0.1 u) is the nearest input capacitor by copper
    assert 0 < loop["area_mm2"] < 150 and res.status in ("pass", "warn")
    assert res.overlays and res.overlays[0]["kind"] == "svg" and "<polyline" in res.overlays[0]["svg"]


@need_boards
def test_hot_loop_against_old_tool(old_boards, tmp_path):
    _project, inp, ctx = make_env(tmp_path, TOML5, boards=old_boards)  # the board the old number belongs to
    # C40 (22 u bulk) forced: the old tool measured this loop through the pad centres
    f, o, row = switching.hot_loop(ctx, inp.inferred.regulators["U16"], "C40")
    centres = Polygon([pad_xy(inp, p) for p in ("C40.1", "U16.2", "U16.9", "C40.2")]).area
    print(f"\nC40 loop: {row['area_mm2']:.1f} mm² along copper, {centres:.1f} mm² through pad centres")
    assert centres == pytest.approx(9.7, abs=0.3)                      # what lazo.py prints
    # The copper path from the ground pins to the capacitor ground is far longer than the straight line between pad
    # centres, so the loop it encloses is larger: that is the loop the current really takes.
    assert row["area_mm2"] > centres and row["gnd_leg_mm"] > 10


@need_boards
@pytest.mark.skipif(not LAZO_PY.exists(), reason="old tool venv not found")
def test_old_lazo_value(env):
    out = subprocess.run([str(LAZO_PY), str(LAZO), str(BOARDS / "Potencia" / "Potencia.kicad_pcb"),
                          str(LAZO.with_name("config_potencia.py"))], capture_output=True, text=True, cwd="/tmp").stdout
    assert "hot loop U16: area ≈ 9.7 mm²" in out


@need_boards
def test_switch_node_proximity(env, monkeypatch):
    project, inp, ctx = env
    res = check(ctx, "switching.proximity")
    row = res.data["rows"][0]
    assert row["switching"] == "Net-(U16-SW)" and 5 < row["distance_mm"] < 6 and res.status == "pass"
    assert {a["layer"] for a in res.data["areas"]} == {"F.Cu", "B.Cu"} and all(a["area_mm2"] < 100 for a in res.data["areas"])
    monkeypatch.setattr(switching, "NEAR_MM", 6.0)                      # one analog net is 5.35 mm away
    res = check(ctx, "switching.proximity")
    assert res.status == "warn" and "Net-(D2-K)" in res.findings[0].message and "x" in res.findings[0].where
    monkeypatch.setattr(switching, "NODE_AREA_WARN_MM2", 10.0)
    assert any("mm² of copper" in f.message for f in check(ctx, "switching.proximity").findings)


# ---------------------------------------------------------------- EMC
@need_boards
def test_return_path(env, tmp_path):
    project, inp, ctx = env
    res = check(ctx, "emc.returnpath")
    assert res.status == "warn" and res.data["gaps"] > 0                # SCL/SDA run on B.Cu over a pour with holes
    assert all(f.severity in ("warning", "info") for f in res.findings) and all(f.where.get("x") for f in res.findings[:3])
    assert all(f.data["length_mm"] > 1 for f in res.findings if f.data)
    _p, _i, bare = make_env(tmp_path, TOML5 + '\n[nets."GND"]\nkind = "signal"\n')   # no ground net, so no pour
    res = check(bare, "emc.returnpath")
    assert res.status == "info" and "no ground pour" in res.summary


@need_boards
def test_decoupling(env, monkeypatch):
    project, inp, ctx = env
    res = check(ctx, "emc.decoupling")
    rows = {(r["ref"], r["pin"]): r for r in res.data["rows"]}
    assert rows[("U16", "2")]["cap"] == "C41" and rows[("U16", "2")]["distance_mm"] < 1.5
    assert rows[("U3", "8")]["distance_mm"] > 3 and res.status == "warn"
    assert not any(r["ref"] == "U5" and r["pin"] == "2" for r in rows.values())    # AMS1117 VOUT is skipped
    monkeypatch.setattr(emc, "DECOUPLE_RADIUS_MM", 0.3)
    res = check(ctx, "emc.decoupling")
    assert any("no decoupling capacitor within 0.3 mm" in f.message for f in res.findings)


@need_boards
def test_kicad_happy_runs_or_is_skipped_and_leaves_no_files(env):
    from cuprum.checks.kicad_happy import skills_dir
    project, inp, ctx = env
    before = sorted(str(p) for p in project.dir.rglob("*"))
    parent_before = sorted(p.name for p in project.dir.parent.iterdir())
    res = check(ctx, "emc.kicad_happy")
    assert sorted(str(p) for p in project.dir.rglob("*")) == before
    assert sorted(p.name for p in project.dir.parent.iterdir()) == parent_before
    if skills_dir() is None:
        assert res.status == "skipped" and "not installed" in res.summary
    else:
        assert res.status in ("warn", "info") and res.findings
        assert all("kicad-happy (heuristic)" in [p["source"] for p in f.provenance] for f in res.findings if f.provenance)


# ---------------------------------------------------------------- assembly
@need_boards
def test_assembly(env):
    project, inp, ctx = env
    res = check(ctx, "assembly.fiducials")
    assert res.status == "warn" and len(res.findings) == 2 and "does not matter for hand assembly" in res.findings[0].message
    res = check(ctx, "assembly.testpoints")
    assert res.status == "warn" and any("+5VA" in f.message for f in res.findings)
    assert check(ctx, "assembly.courtyards").status == "pass"
    assert check(ctx, "assembly.polarity").status == "pass"


@need_boards
def test_courtyard_overlap_and_polarity_in_memory(tmp_path):
    import pcbnew
    project, inp, ctx = make_env(tmp_path, TOML5)
    fps = {f.GetReference(): f for f in ctx.board.GetFootprints()}
    fps["C12"].SetPosition(fps["C13"].GetPosition())                    # one part on top of another
    res = check(ctx, "assembly.courtyards")
    assert res.status == "fail" and "C12" in res.findings[0].message and "C13" in res.findings[0].message
    ctx.cache["drc_courtyards"] = [(["C12", "C13"], 0, 0)]               # DRC already reported the pair
    assert check(ctx, "assembly.courtyards").status == "pass"
    for it in fps["D1"].GraphicalItems():
        if it.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
            it.SetLayer(pcbnew.F_Fab)                                   # no silkscreen left on the part
    res = check(ctx, "assembly.polarity")
    assert res.status == "warn" and "D1" in res.findings[0].message and "pin 1 mark" in res.findings[0].message


# ---------------------------------------------------------------- circuit
@need_boards
def test_spice_skipped_on_potencia(env):
    project, inp, ctx = env
    res = check(ctx, "circuit.spice")
    assert res.status == "skipped" and "parts have no SPICE model" in res.summary and "Q1" in res.summary


def ngspice(tmp_path, deck):
    (tmp_path / "d.cir").write_text(deck)
    return subprocess.run(["ngspice", "-b", str(tmp_path / "d.cir")], capture_output=True, text=True).stdout


def test_spice_deck_and_op_parsing(tmp_path):
    deck = circuit.spice_deck("* t\nV1 +12V 0 DC 13\nR71 +12V Mid 10\nR72 Mid 0 10\nQQ1 a b c MODEL\n.end\n", ["Q1"])
    assert "* no model: QQ1" in deck and deck.rstrip().endswith(".op\n.end")
    volts, amps = circuit.parse_op(ngspice(tmp_path, deck))
    assert volts["+12v"] == pytest.approx(13) and volts["mid"] == pytest.approx(6.5) and abs(amps["v1#branch"]) == pytest.approx(0.65)
    res = circuit.resistor_powers(deck, volts)
    assert {r["ref"]: round(r["p_w"], 3) for r in res} == {"R71": 4.225, "R72": 4.225}


@need_boards
def test_spice_report_flags_power_and_voltage(env, tmp_path):
    project, inp, ctx = env
    deck = "* test\nV1 +12V 0 DC 13\nR71 +12V Mid 10\nR72 Mid 0 10\n.op\n.end\n"
    volts, amps = circuit.parse_op(ngspice(tmp_path, deck))
    res = circuit._op_result(ctx, deck, volts, amps, [])
    msgs = " | ".join(f.message for f in res.findings)
    assert res.status == "warn" and "R71" in msgs and "above its derated rating" in msgs and "+12V is at 13" in msgs


@need_boards
def test_user_simulations(env):
    project, inp, ctx = env
    sims = project.dir / "cuprum" / "sims"
    assert check(ctx, "circuit.sims").status == "skipped"
    sims.mkdir(parents=True)
    (sims / "ok.py").write_text("print('all good')\n")
    (sims / "pass.cir").write_text("* ok\nV1 a 0 DC 1\nR1 a 0 1k\n.op\n.end\n")
    res = check(ctx, "circuit.sims")
    assert res.status == "pass" and [s["status"] for s in res.data["sims"]] == ["pass", "pass"]
    (sims / "bad.cir").write_text("* fails by its output\nV1 a 0 DC 1\nR1 a 0 1k\n.control\nop\necho FAIL: gain 3 dB under the target\n.endc\n.end\n")
    (sims / "crash.py").write_text("import sys\nprint('line')\nsys.exit(3)\n")
    res = check(ctx, "circuit.sims")
    by = {s["name"]: s for s in res.data["sims"]}
    assert res.status == "fail" and by["bad.cir"]["status"] == "fail" and "FAIL: gain" in by["bad.cir"]["output"]
    assert by["crash.py"]["exit"] == 3 and by["ok.py"]["status"] == "pass" and by["ok.py"]["output"] == "all good"
    assert len(res.findings) == 2 and len(by["bad.cir"]["output"].splitlines()) <= 40
    shutil.rmtree(project.dir / "cuprum")


# ---------------------------------------------------------------- history and report
SUBSET = ("assembly.testpoints", "switching.hotloop", "circuit.sims", "history.changes")


@pytest.fixture
def subset(monkeypatch):
    chosen = [c for c in all_checks() if c.id in SUBSET]
    monkeypatch.setattr("cuprum.runner.all_checks", lambda: chosen)


@need_boards
def test_history_new_and_fixed_and_report(tmp_path, subset):
    from cuprum.runner import run_all
    project, inp, _ctx = make_env(tmp_path, TOML5)
    first = run_all(project, inp)
    hist = next(r for r in first["checks"] if r["id"] == "history.changes")
    assert hist["status"] == "info" and "no earlier run" in hist["summary"]
    # one config change: +5VA stops being a power net (fixed), a net of SMD pads becomes one (new, nothing to probe)
    smd = next(n.name for n in inp.inferred.nets.values() if n.kind.value == "signal" and not n.name.startswith("unconnected") and
               all(p["drill"] == 0 and p["ref"][0] in "RCUQD" for p in inp.facts["pads"] if p["net"] == n.name) and
               any(p["net"] == n.name for p in inp.facts["pads"]))
    (project.dir / "cuprum.toml").write_text(TOML5 + f'\n[nets."+5VA"]\nkind = "signal"\n\n[nets."{smd}"]\nkind = "power"\n')
    time.sleep(1.2)
    second = run_all(project, inp)
    hist = next(r for r in second["checks"] if r["id"] == "history.changes")
    print("\n" + hist["summary"])
    assert re.match(r"1 new problems, 1 fixed, \d+ unchanged since \d{4}-", hist["summary"])
    assert [f["message"] for f in hist["data"]["fixed"]] == ["+5VA has no test point, through-hole pad or connector pin to probe"]
    tp = next(r for r in second["checks"] if r["id"] == "assembly.testpoints")
    assert [f["message"].split()[0] for f in tp["findings"] if f.get("new")] == [smd]
    assert hist["data"]["previous"] == first["id"]
    # key: numbers become '#', positions round to 1 mm
    k1 = history.finding_key("c", {"message": "gap 1.5 mm at 3", "where": {"x": 10.4, "y": 2.6}})
    k2 = history.finding_key("c", {"message": "gap 2 mm at 40", "where": {"x": 9.6, "y": 3.4}})
    assert k1 == k2
    # the report written by the run
    path = project.dir / "cuprum-results" / "report.html"
    html = path.read_text()
    print(f"report.html: {len(html) / 1e6:.2f} MB")
    assert not re.search(r"https?://", html)
    assert not re.search(r'(src|href)="(?!#|data:)', html) and "@import" not in html and "url(http" not in html
    assert html.count('type="application/json"') == 4 and "<canvas" not in html
    assert 'id="board-data"' in html and "class Viewer" in html and "buildPanel" in html and "import " not in html.split("<script>")[-1]
    blocks = {m.group(1): json.loads(m.group(2).replace("<\\/", "</")) for m in
              re.finditer(r'<script type="application/json" id="(\w+)-data">(.*?)</script>', html, re.S)}
    assert blocks["results"]["id"] == second["id"] and len(blocks["meta"]["static"]) == 1
    assert blocks["meta"]["static"]["hotloop:U16"].startswith("data:image/png;base64,")
    assert re.fullmatch(r"[0-9a-f]{7,}|unknown", blocks["meta"]["commit"])
    ls = sorted(p.name for p in (project.dir / "cuprum-results").iterdir())
    assert ls == sorted([f"{first['id']}.json", f"{second['id']}.json", "latest.json", "report.html"])


@need_boards
def test_api_report(tmp_path, subset):
    import threading
    import urllib.error
    import urllib.request
    from cuprum.runner import run_all
    from cuprum.server import BoardStore, make_server
    project, inp, _ = make_env(tmp_path, TOML5)
    store = BoardStore(project)
    store.load()
    srv = make_server(store, 8895)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/report")
        assert e.value.code == 404
        run_all(project, store.state.run_input())
        store.state.results = (project.dir / "cuprum-results" / "latest.json").read_bytes()
        r = urllib.request.urlopen(base + "/api/report")
        assert r.headers["Content-Type"].startswith("text/html") and b"Cuprum report" in r.read()
        d = urllib.request.urlopen(base + "/api/report?download=1")
        assert "attachment" in d.headers["Content-Disposition"]
    finally:
        srv.shutdown()
        srv.server_close()
