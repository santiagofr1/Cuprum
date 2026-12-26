"""The generated test boards (tests/boards): every defect is found, every healthy twin passes, and the numbers are the ones
worked out by hand from the geometry. The boards are written by tests/boards/generate.py."""
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "boards"))

from boardgen import cases as C  # noqa: E402
from boards_common import BOARDS, copy_board, load_env, run_check  # noqa: E402
from cuprum.checks.parts import volts_across  # noqa: E402
from generate import generate  # noqa: E402

SMALL = sorted(p.name for p in BOARDS.iterdir() if p.is_dir() and p.name not in ("Libs", "boardgen", "Load", "__pycache__"))


def env(tmp_path, name, toml=None):
    return load_env(copy_board(tmp_path, name, toml))[2]


def messages(res):
    return [f.message for f in res.findings]


# ---------------------------------------------------------------------------------------------- the files themselves
def test_generator_is_deterministic(tmp_path):
    """Two runs give the same bytes, and they are the bytes committed in tests/boards."""
    generate(tmp_path / "a", only=SMALL)
    generate(tmp_path / "b", only=SMALL)
    for one in sorted((tmp_path / "a").rglob("*")):
        if one.is_file():
            rel = one.relative_to(tmp_path / "a")
            assert one.read_bytes() == (tmp_path / "b" / rel).read_bytes(), rel
            assert one.read_bytes() == (BOARDS / rel).read_bytes(), f"{rel} differs from the committed board: run tests/boards/generate.py"


def kicad(args, out):
    subprocess.run(["kicad-cli"] + args + ["--format", "json", "--severity-all", "-o", str(out)], capture_output=True, check=True)
    return json.loads(Path(out).read_text())


@pytest.mark.parametrize("name", SMALL)
def test_board_is_clean(tmp_path, name):
    """kicad-cli finds nothing wrong, except the one thing a board is built to show: the unit mismatch of multi_unit."""
    folder = copy_board(tmp_path, name)
    erc = kicad(["sch", "erc"] + [str(folder / f"{name}.kicad_sch")], tmp_path / "erc.json")
    kinds = sorted(v["type"] for s in erc["sheets"] for v in s["violations"])
    assert kinds == (["lib_symbol_mismatch"] * 3 if name == "multi_unit" else []), kinds
    drc = kicad(["pcb", "drc", "--refill-zones", "--schematic-parity", str(folder / f"{name}.kicad_pcb")], tmp_path / "drc.json")
    if name == "stubs":         # its dead end is the one thing KiCad also reports
        assert [v["type"] for v in drc["violations"]] == ["track_dangling"]
        drc["violations"] = []
    assert [(k, len(drc[k])) for k in ("violations", "unconnected_items", "schematic_parity") if drc[k]] == []


# ---------------------------------------------------------------------------------------------- one case per defect
def test_split(tmp_path):
    exp = C.split_expected()
    res = run_check(env(tmp_path, "split"), "emc.returnpath")
    assert res.status == "warn" and len(res.findings) == 1, messages(res)
    f = res.findings[0]
    assert f.data["gaps"] == 1 and f.data["reference"] == "B.Cu" and f.data["longest_mm"] == pytest.approx(exp["gap_mm"], abs=0.02)
    assert (f.where["x"], f.where["net"]) == (pytest.approx(exp["x"], abs=0.05), "/CLK")
    assert res.data["nets"] == {"/CLK": "high speed by name"} and "/CLK (high speed by name)" in res.summary
    res = run_check(env(tmp_path, "split_ok"), "emc.returnpath")
    assert res.status == "pass" and not res.findings


def with_plane_points(tmp_path, name, points):
    """The return path of board `name` with x of some points of its ground plane changed: {old x: new x}."""
    folder = copy_board(tmp_path, name)
    pcb = folder / f"{name}.kicad_pcb"
    text = pcb.read_text()
    for old, new in points.items():
        text, found = re.subn(rf"\(xy {old} ", f"(xy {new} ", text)
        assert found
    pcb.write_text(text)
    return run_check(load_env(folder)[2], "emc.returnpath")


@pytest.mark.parametrize("slot,found", [(0.4, 0), (0.6, 1)])
def test_return_path_ignores_gaps_under_half_a_millimetre(tmp_path, slot, found):
    res = with_plane_points(tmp_path, "split", {29.5: 30 - slot / 2, 30.5: 30 + slot / 2})
    assert res.data["gaps"] == found and len(res.findings) == found, messages(res)


def test_return_path_says_when_there_is_no_reference_plane(tmp_path):
    """A plane under a quarter of the track is not its reference crossed by a gap."""
    res = with_plane_points(tmp_path, "split_ok", {58: 20})
    (f,) = res.findings
    assert f.data["cause"] == "no_plane" and "no reference plane under most of it" in f.message, f.message
    assert "1 net" in res.summary and "without a reference plane" in res.summary
    res = run_check(env(tmp_path / "gap", "split"), "emc.returnpath")
    assert res.findings[0].data["cause"] == "gap" and "without a reference plane" not in res.summary


def test_declared_kind_decides_what_is_checked(tmp_path):
    toml = C._toml(C._net("/CLK", kind="signal"))
    res = run_check(env(tmp_path, "split", toml), "emc.returnpath")
    assert res.status == "info" and not res.findings


def test_plane_edge(tmp_path):
    exp = C.plane_edge_expected()
    res = run_check(env(tmp_path, "plane_edge"), "emc.planeedge")
    assert res.status == "warn" and len(res.findings) == 1, messages(res)
    assert res.findings[0].data["length_mm"] == pytest.approx(exp["length_mm"], abs=0.1)
    res = run_check(env(tmp_path, "plane_edge_ok"), "emc.planeedge")
    assert res.status == "pass" and not res.findings
    res = run_check(env(tmp_path / "off", "plane_edge", C._toml("plane_edge_mm = 0.1\n")), "emc.planeedge")
    assert res.status == "pass"


def test_layer_change(tmp_path):
    exp = C.layer_change_expected()
    res = run_check(env(tmp_path, "layer_change"), "emc.layerchange")
    assert res.status == "warn" and len(res.findings) == 1 and res.data["changes"] == 1, messages(res)
    assert f"{exp['nearest_mm']:.3g} mm away" in res.findings[0].message, messages(res)
    res = run_check(env(tmp_path, "layer_change_ok"), "emc.layerchange")
    assert res.status == "pass" and res.data["changes"] == 1 and not res.findings
    for name in ("layer_change", "layer_change_ok"):        # the via of the net itself is no gap in the plane
        assert run_check(env(tmp_path / "path", name), "emc.returnpath").status == "pass"


def test_stubs(tmp_path):
    exp = C.stubs_expected()
    ctx = env(tmp_path, "stubs")
    res = run_check(ctx, "emc.stubs")
    assert res.status == "warn" and len(res.findings) == 1, messages(res)
    f = res.findings[0]
    assert f.data["length_mm"] == pytest.approx(exp["test_point_mm"], abs=0.01) and "test point TP1" in f.message
    assert res.data["in_drc"] == 1 and "DRC" in res.summary                # the dead end is KiCad's to report
    ctx = env(tmp_path / "bare", "stubs")
    ctx.has = lambda need: False                                           # without kicad-cli both are Cuprum's
    res = run_check(ctx, "emc.stubs")
    assert res.data["stubs"] == 2 and res.data["in_drc"] == 0 and res.findings[0].data["places"] == 2
    assert res.findings[0].data["length_mm"] == pytest.approx(exp["test_point_mm"], abs=0.01)
    assert [35, pytest.approx(10 - exp["dead_mm"])] in res.findings[0].data["at"]
    res = run_check(env(tmp_path, "stubs_ok"), "emc.stubs")
    assert res.status == "pass" and not res.findings


def test_pairs(tmp_path):
    exp = C.pairs_expected()
    res = run_check(env(tmp_path, "pairs"), "emc.pairs")
    assert res.status == "warn", res.summary
    row = res.data["pairs"][0]
    assert (row["a"], row["b"], row["how"]) == ("/D_P", "/D_N", "pair by name")
    assert row["length_a_mm"] == pytest.approx(exp["length_p_mm"], abs=0.01)
    assert row["length_b_mm"] == pytest.approx(exp["length_n_mm"], abs=0.01)
    assert row["gap_mm"] == pytest.approx(exp["gap_mm"], abs=0.005)
    assert row["uncoupled_mm"] == pytest.approx(exp["uncoupled_mm"], abs=0.3)
    assert sorted(f.data["rule_id"] for f in res.findings) == ["pair_length", "pair_spacing"]
    res = run_check(env(tmp_path, "pairs_ok"), "emc.pairs")
    assert res.status == "pass" and not res.findings and res.data["pairs"][0]["mismatch_mm"] < 0.1


def test_pair_length_counts_pad_to_die(tmp_path):
    """The length inside the package (pad-to-die, a property of the pad) is part of the net: 3 mm in one pad of a matched
    pair unbalances it, and the same in both nets does not."""
    def with_die(sub, lengths):
        folder = copy_board(tmp_path / sub, "pairs_ok")
        pcb = folder / "pairs_ok.kicad_pcb"
        first, *rest = pcb.read_text().split('(footprint "')             # J1 and J2: pad 1 is /D_P, pad 2 /D_N
        for num, die in lengths.items():
            rest[0], found = re.subn(rf'(\(pad "{num}" [^\n]*)', rf'\1 (die_length {die})', rest[0])
            assert found == 1
        pcb.write_text('(footprint "'.join([first, *rest]))
        return run_check(load_env(folder)[2], "emc.pairs")

    base = with_die("none", {}).data["pairs"][0]
    res = with_die("one", {1: 3})
    row = res.data["pairs"][0]
    assert row["length_a_mm"] == pytest.approx(base["length_a_mm"] + 3)
    assert row["length_b_mm"] == pytest.approx(base["length_b_mm"])
    assert [f.data["rule_id"] for f in res.findings] == ["pair_length"]
    res = with_die("both", {1: 3, 2: 3})
    assert res.status == "pass" and res.data["pairs"][0]["length_b_mm"] == pytest.approx(base["length_b_mm"] + 3)


def test_pair_length_is_the_path_between_pads(tmp_path):
    """A branch off a net of a pair does not lengthen it (KiCad's net length adds it: docs/DESIGN.md says why not here)."""
    folder = copy_board(tmp_path, "pairs_ok")
    pcb = folder / "pairs_ok.kicad_pcb"
    branch = '\t(segment (start 30 11) (end 30 7) (width 0.3) (layer "F.Cu") (net "/D_P"))\n)'
    text = pcb.read_text().rstrip()
    before = run_check(env(tmp_path / "before", "pairs_ok"), "emc.pairs").data["pairs"][0]
    pcb.write_text(text[:-1] + branch + "\n")
    ctx = load_env(folder)[2]
    assert sum(t.net == "/D_P" for t in ctx.board.tracks) == 4
    after = run_check(ctx, "emc.pairs").data["pairs"][0]
    assert after["length_a_mm"] == pytest.approx(before["length_a_mm"])


def test_declared_pair(tmp_path):
    """Nets whose names do not say they are a pair."""
    toml = C._toml(C._net("/CLK", pair="GND", kind="highspeed"))
    res = run_check(env(tmp_path, "stubs", toml), "emc.pairs")
    assert [(r["a"], r["b"], r["how"]) for r in res.data["pairs"]] == [("/CLK", "GND", "declared pair")]


def test_clearance(tmp_path):
    exp = C.clearance_expected()
    res = run_check(env(tmp_path, "clearance"), "voltage.clearance")
    assert res.status == "fail" and len(res.findings) == 1
    row = next(r for r in res.data["rows"] if r["table"] == "B4")
    assert row["gap_mm"] == pytest.approx(exp["gap_mm"], abs=0.005) and row["required_mm"] == pytest.approx(exp["required_mm"])
    assert {row["a"], row["b"]} == {"/A", "GND"}
    res = run_check(env(tmp_path, "clearance_ok"), "voltage.clearance")
    assert res.status == "pass" and res.data["rows"] and all(r["distance_mm"] >= r["required_mm"] for r in res.data["rows"])


def test_no_volts(tmp_path):
    res = run_check(env(tmp_path, "no_volts"), "voltage.clearance")
    assert res.status != "pass"
    assert any("/PA" in m and "/PB" in m for m in messages(res)), messages(res)
    res = run_check(env(tmp_path, "no_volts_ok"), "voltage.clearance")
    assert res.status == "pass"


def test_hv_resistor(tmp_path):
    res = run_check(env(tmp_path, "hv_resistor"), "voltage.clearance")
    assert res.status == "warn"
    assert any("/TAP is declared at 3.3 V but can reach 60 V" in m for m in messages(res)), messages(res)
    res = run_check(env(tmp_path, "hv_resistor_ok"), "voltage.clearance")
    assert res.status == "pass" and not messages(res)


def test_kelvin(tmp_path):
    exp = C.kelvin_expected()
    res = run_check(env(tmp_path, "kelvin"), "voltage.kelvin")
    assert res.status == "fail"
    err = next(f for f in res.findings if f.severity == "error")
    assert "R1" in err.where["refs"] and "R2" in err.where["refs"]
    pct = float(re.search(r"\(([\d.]+) %", err.message).group(1))
    assert pct / 100 == pytest.approx(exp["fraction"], rel=exp["tolerance"]), (pct, exp)
    res = run_check(env(tmp_path, "kelvin_ok"), "voltage.kelvin")
    assert res.status == "pass"
    pct = float(re.search(r"\(([\d.]+) %", res.findings[0].message).group(1))
    assert pct / 100 < exp["ok_limit"]


def test_flyback(tmp_path):
    exp = C.flyback_expected()
    ctx = env(tmp_path, "flyback")
    for ref in ("D1", "C1"):
        assert volts_across(ctx, ref)[0] == pytest.approx(exp["volts"]), ref
    ctx = env(tmp_path, "flyback_ok")
    for ref in ("D1", "C1"):
        assert volts_across(ctx, ref)[0] == pytest.approx(exp["ok_volts"]), ref


def test_multi_unit(tmp_path):
    res = run_check(env(tmp_path, "multi_unit"), "integrity.erc")
    assert res.status == "warn" and len(res.findings) == 1
    assert "reported 3 times" in res.findings[0].message and res.findings[0].where["refs"] == ["U1"]
    res = run_check(env(tmp_path, "multi_unit_ok"), "integrity.erc")
    assert res.status == "pass" and not res.findings


def test_corners(tmp_path):
    res = run_check(env(tmp_path, "corners"), "integrity.angles")
    assert res.status == "warn" and "1 corners at 90 degrees, 1 acute angles" in res.summary, res.summary
    assert sorted(m.split(" in a track")[0] for m in messages(res)) == ["90 degree corner", "acute angle"]
    res = run_check(env(tmp_path, "corners_ok"), "integrity.angles")
    assert res.status == "pass"


def test_stackup(tmp_path):
    res = run_check(env(tmp_path, "stackup"), "integrity.stackup")
    assert res.status == "warn" and all("has no stackup for" in m for m in messages(res)) and len(res.findings) == 2
    ctx = env(tmp_path, "stackup_ok")
    res = run_check(ctx, "integrity.stackup")
    assert res.status == "pass" and not res.findings
    assert ctx.facts["stackup"]["copper_um"]["F.Cu"] == pytest.approx(C.CU_UM)


def test_relief(tmp_path):
    exp = C.relief_expected()
    res = run_check(env(tmp_path, "relief"), "current.reliefs")
    assert res.status == "fail"
    starved = [f for f in res.findings if f.data["rule_id"] == "relief.starved"]
    assert [(f.severity, f.data["components"], f.data["spokes"]) for f in starved] == [("warning", ["J3.1"], 1)]
    over = [f for f in res.findings if f.data["rule_id"] == "relief.capacity"]
    assert [(f.severity, f.data["components"]) for f in over] == [("error", ["J1.1"]), ("error", ["J2.1"])]
    assert (over[0].where["layer"], over[0].where["net"], over[0].where["refs"]) == ("F.Cu", "/P", ["J1"])
    assert "solid" in over[0].message and "conservative" in over[0].message
    for row in res.data["rows"]:
        assert row["spokes"] == exp["spokes"] and row["widths_mm"] == pytest.approx([exp["spoke"]] * exp["spokes"], rel=0.03)
        assert row["amps"] == pytest.approx(exp["amps"])
        assert (row["allowed_amps"], row["ratio"]) == pytest.approx((exp["allowed"], exp["ratio"]), rel=0.03)
        assert (row["ohms"], row["drop_mv"]) == pytest.approx((exp["ohms"], exp["drop_mv"]), rel=0.03)
    res = run_check(env(tmp_path, "relief_ok"), "current.reliefs")
    assert res.status == "pass" and {f.severity for f in res.findings} <= {"info"}
    assert [r["ratio"] for r in res.data["rows"]] == pytest.approx([exp["ok_ratio"]] * 2, rel=0.03)


def test_creepage(tmp_path):
    exp = C.creepage_expected()
    for name, prefix, status in (("creepage", "", "fail"), ("creepage_ok", "ok_", "pass")):
        res = run_check(env(tmp_path, name), "voltage.creepage")
        assert res.status == status
        row = res.data["rows"][0]
        assert (row["required_creepage_mm"], row["required_clearance_mm"]) == \
            pytest.approx((exp["required_creepage_mm"], exp["required_clearance_mm"]))
        assert (row["creepage_mm"], row["clearance_mm"]) == pytest.approx((exp[prefix + "creepage_mm"], exp[prefix + "clearance_mm"]), abs=0.005)
        found = {f.data["rule_id"]: f for f in res.findings}
        assert found["insulation.clearance"].severity == "info"
        creep = found["insulation.creepage"]
        assert creep.severity == ("info" if prefix else "error") and "IEC 60664-1 Table F.5" in creep.message
        assert any("Table F.5" in p["what"] for p in creep.provenance)
        assert creep.where["layer"] == "F.Cu" and 15.4 < creep.where["x"] < 19.6 and creep.where["net"] == "/L"
        assert len(creep.data["path"]) == (3 if prefix else 1)


# ---------------------------------------------------------------------------------------------- the solver on a known shape
def test_strip_drop(tmp_path):
    """A 100 x 10 mm strip, 10 A: the drop is rho L / (w t) I. The raster costs up to a cell of width, so 3 %."""
    ctx = env(tmp_path, "strip")
    res = ctx.dc(ctx.cases()[0])
    exp = C.strip_expected()
    assert res.step == 0.2 and not res.errors
    assert abs(res.drops[1]["mv"]) == pytest.approx(exp["drop_mv"], rel=0.03)
    assert res.loss_w == pytest.approx(exp["loss_w"], rel=0.03)


def test_plane_drop_uses_conjugate_gradients(tmp_path, monkeypatch):
    """A square plane (one square: R = rho / t) big enough, on the grid, for the iterative solver; the answer is the same."""
    import scipy.sparse.linalg as spl
    from cuprum.solvers import linear
    calls = []
    real = spl.cg

    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)
    monkeypatch.setattr(linear.spl, "cg", counting)
    ctx = env(tmp_path, "plane")
    ctx.raw.declared.run["mesh"] = "grid"
    res = ctx.dc(ctx.cases()[0])
    exp = C.plane_expected()
    assert calls, "the direct solver ran: the plane is too small for CG_THRESHOLD"
    assert abs(res.drops[1]["mv"]) == pytest.approx(exp["drop_mv"], rel=0.03)
    assert res.loss_w == pytest.approx(exp["loss_w"], rel=0.03)


# ---------------------------------------------------------------------------------------------- Load, the reference board
@pytest.fixture(scope="module")
def load(tmp_path_factory):
    """(project, inp, ctx) of Load with the configuration of phase5_common.TOML5."""
    from phase5_common import TOML5
    return load_env(copy_board(tmp_path_factory.mktemp("load"), "Load", TOML5))


def test_resistivity_matches_solver():
    from cuprum.solvers import dc
    assert C.RHO == dc.RHO_CU


def test_load_is_clean(tmp_path):
    """The only findings of kicad-cli are the deliberate ones."""
    folder = copy_board(tmp_path, "Load")
    erc = kicad(["sch", "erc", str(folder / "Load.kicad_sch")], tmp_path / "erc.json")
    kinds = sorted(v["type"] for s in erc["sheets"] for v in s["violations"])
    assert kinds == ["lib_symbol_mismatch"] * 4 + ["multiple_net_names"], kinds
    drc = kicad(["pcb", "drc", "--refill-zones", "--schematic-parity", str(folder / "Load.kicad_pcb")], tmp_path / "drc.json")
    assert [(k, len(drc[k])) for k in ("violations", "unconnected_items", "schematic_parity") if drc[k]] == []


def test_load_inference(load):
    inf = load[1].inferred
    n = inf.nets
    assert n["GND"].kind.value == "ground" and n["GND"].v_max.value == 0
    assert n["/V_Load"].kind.value == "power"
    assert n["+12V"].v_max.value == 12 and n["+5V"].v_max.value == 5 and n["+3.3V"].v_max.value == 3.3
    assert n["Net-(U16-SW)"].kind.value == "switching" and n["Net-(U16-SW)"].v_max.value == 12
    assert n["/SENSE_P"].kind.value == "analog" and n["/SENSE_N"].kind.value == "analog"
    assert n["/SP1"].kind.value == "power" and "R5" in n["/SP1"].kind.why
    assert n["SDA"].kind.value == "signal"
    assert inf.regulators["U16"].type == "switching" and inf.regulators["U16"].vin_net == "+12V"
    assert inf.regulators["U5"].vout.value == 3.3
    assert inf.parts["Q1"].heatsink.value is True


def test_load_pad_proposals(load):
    from cuprum.config import merged
    project, inp, _ctx = load
    prop = {k: {d["pad"]: d["dir"] for d in v} for k, v in merged(project, inp.facts, inp.netlist, inp.inferred)["pad_proposals"].items()}
    assert prop["/V_Load"] == {"J1.2": 1, "Q1.2": -1, "Q2.2": -1}
    assert prop["/SP1"] == {"Q1.3": 1, "R5.1": -1} and prop["/SP2"] == {"Q2.3": 1, "R41.1": -1}
    assert prop["Net-(U16-SW)"] == {"U16.3": 1, "L1.1": -1} and prop["Net-(D10-A)"] == {"J2.2": 1, "D10.2": -1}
    assert prop["+5V"]["L1.2"] == 1 and prop["+5V"]["J10.1"] == -1
    assert prop["GND"]["R5.2"] == 1 and prop["GND"]["R41.2"] == 1 and prop["GND"]["J1.3"] == -1


def test_load_erc_is_grouped(load):
    res = run_check(load[2], "integrity.erc")
    msgs = messages(res)
    assert any("Symbol U7 [LM393]" in m and "reported 3 times" in m for m in msgs), msgs
    assert any("Symbol D6" in m for m in msgs)
    assert any("Both GND and SN1 are attached to the same items" in m for m in msgs)


def test_load_kelvin_sense_points(load):
    """Both shunts are found from the netlist and the error of each sense point is a finite number."""
    res = run_check(load[2], "voltage.kelvin")
    text = " ".join(messages(res))
    for ref in ("R5 ", "R41 "):
        assert ref in text, text
    rows = res.data["rows"]
    assert {r["shunt"] for r in rows} >= {"R5", "R41"}, rows
    error = {r["pad"]: abs(r["error_mv"]) / r["drop_mv"] for r in rows}
    assert error["R12.2"] < 0.005 and error["R42.2"] > 0.05, error
    for r in rows:
        assert math.isfinite(r["error_mv"]) and r["drop_mv"] > 0, r


def test_load_regulators(load):
    """The regulators are told apart: the buck by its inductor and switch node, the linear one by its fixed 3.3 V."""
    inf = load[1].inferred
    assert inf.regulators["U16"].type == "switching" and inf.regulators["U5"].type == "linear"
    assert inf.regulators["U5"].vout.value == 3.3


def test_load_unit_roles(load):
    """The voltage a part sees follows from the nets it sits on: the clamp diode and the bulk capacitor see the 12 V rail."""
    ctx = load[2]
    for ref in ("D4", "D10", "C41"):
        assert volts_across(ctx, ref)[0] == pytest.approx(12), ref
    assert volts_across(ctx, "C13")[0] == pytest.approx(3.3)


def test_load_decoupling_and_assembly(load):
    ctx = load[2]
    res = run_check(ctx, "emc.decoupling")
    rows = {(r["ref"], r["pin"]): r for r in res.data["rows"]}
    assert rows[("U3", "8")]["cap"] == "C13" and rows[("U3", "8")]["distance_mm"] > 3
    assert all(r["distance_mm"] is not None and r["distance_mm"] < 3 for k, r in rows.items() if k != ("U3", "8")), rows
    res = run_check(ctx, "assembly.testpoints")
    assert "+5VA" in " ".join(messages(res))
    res = run_check(ctx, "assembly.courtyards")
    assert res.status == "pass"
    res = run_check(ctx, "integrity.stackup")
    assert res.status == "warn"


def test_load_shunts_are_alike(load):
    """Same part, same power, same pads: the two shunts run within a few degrees, and a pad is nearly at one temperature. (The
    copper of R5 used to be erased from the grid by the hole of the ground plane around it: 195 C against 85 C.)"""
    from cuprum.checks import thermal_data as td
    res = td.outcome(load[2], "full load").result
    assert abs(res.parts["R5"]["t_board"] - res.parts["R41"]["t_board"]) < 8, res.parts
    for x in (51.0, 79.0):
        pad = [res.temp_at(x + dx, 33.6, "F.Cu") for dx in (-2.5, 0, 2.5)]
        assert max(pad) - min(pad) < 5, pad


def test_load_full_run(load, tmp_path):
    """Every check runs on the whole board: none of them ends in an internal error."""
    from cuprum.runner import run_all
    project, inp, _ctx = load
    t = time.time()
    results = run_all(project, inp)
    print(f"\nrun_all on Load: {time.time() - t:.0f} s")
    for row in results["checks"]:
        print(f"  {row['id']:24} {row['status']:8} {row['elapsed_s']:6.1f} s  {row['summary'][:90]}")
    assert not [r["id"] for r in results["checks"] if "internal error" in r["summary"]]
