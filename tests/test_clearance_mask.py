"""Clearance by voltage with the solder mask: IPC-2221B B2 / B4 / B1 on small synthetic boards."""

import pytest

from pcb_text import edges, footprint, rect, track, via, write_board

from cuprum.board import board_facts
from cuprum.checks import all_checks
from cuprum.checks.voltage_clear import held_voltage, required_mm
from cuprum.ingest import load_board
from cuprum.infer import infer
from cuprum.project import find_project
from cuprum.runner import RunInput, make_context
from cuprum.schematic import load_netlist



def test_table_values():
    volts = (15, 30, 50, 60, 100, 101, 150, 170, 250, 300, 500)
    assert [required_mm(v, True, True) for v in volts] == [0.05, 0.05, 0.13, 0.13, 0.13, 0.4, 0.4, 0.4, 0.4, 0.4, 0.8]
    assert required_mm(600, True, True) == pytest.approx(0.8 + 0.305)
    assert required_mm(60, True) == 0.6 and required_mm(60, False) == required_mm(60, False, True) == 0.1   # inner stays B1
    assert held_voltage(0.25, True, True) == 100 and held_voltage(0.25, True) == 30 and held_voltage(0.4, True, True) == 300
    assert held_voltage(1.105, True, True) == pytest.approx(600)


def make(folder, *extra, a="", volts=True, setup=""):
    """Tracks of nets A (y=10) and B (y=10.55) on F.Cu, 0.25 mm apart, A at 60 V and B at 0 V, plus the `extra` items. `a`: the
    layers of track A."""
    folder.mkdir()
    write_board(folder / "T.kicad_pcb", [*edges(-5, -5, 30, 30), track((0, 10), (10, 10), 0.3, "F.Cu", "A", a),
                                         track((0, 10.55), (10, 10.55), 0.3, "F.Cu", "B"), *extra], setup=setup)
    if volts:
        (folder / "cuprum.toml").write_text('[nets."A"]\nv_max = 60\n\n[nets."B"]\nv_max = 0\n')
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(board)
    netlist = load_netlist(project)
    ctx = make_context(project, RunInput(board, facts, netlist, infer(project, facts, netlist)))
    check = next(c for c in all_checks() if c.id == "voltage.clearance")
    return check.run(ctx) if volts else check.run_without(ctx)


def front(res):
    return next(r for r in res.data["rows"] if r["layer"] == "F.Cu")


def test_covered_pair_passes_by_b4(tmp_path):
    res = make(tmp_path / "t")
    row = front(res)
    assert res.status == "pass" and not res.findings and row["table"] == "B4" and "under solder mask" in row["why"]
    assert row["distance_mm"] == pytest.approx(0.25, abs=1e-3) and row["required_mm"] == 0.13 and row["exposed_mm"] is None
    assert "permanent coating" in res.summary and "at 192 % of the requirement" in res.summary


OPENING = {
    "drawing": dict(extra=[rect((4, 9.7), (6, 10.1), "F.Mask")]),
    "footprint pad": dict(extra=[footprint("J1", 5, 9.9, ['(pad "1" smd rect (at 0 0) (size 1 0.3) (layers "F.Mask"))'])]),
    "track": dict(a='(layers "F.Cu" "F.Mask")'),
    "zone": dict(extra=["""(zone (net 0) (net_name "") (layer "F.Mask") (hatch edge 0.5) (connect_pads (clearance 0.5)) (min_thickness 0.25)
        (fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5)) (polygon (pts (xy 4 9) (xy 6 9) (xy 6 10.1) (xy 4 10.1))))"""]),
}


def opened(folder, name, **kw):
    case = dict(OPENING[name])
    return make(folder, *case.pop("extra", ()), **case, **kw)


@pytest.mark.parametrize("opening", list(OPENING))
def test_mask_opening_fails_by_b2(tmp_path, opening):
    res = opened(tmp_path / "t", opening)
    assert res.status == "fail" and len(res.findings) == 1
    f, row = res.findings[0], front(res)
    assert row["table"] == "B2" and row["required_mm"] == 0.6 and f.data["exposed_net"] == "A" and f.where["net"] == "A"
    assert "B2 external uncoated: copper exposed by a mask opening, on A" in f.message
    assert 0.25 - 1e-3 <= row["distance_mm"] < 0.45 and 9.8 < f.where["y"] < 10.16     # the point is on the exposed copper
    assert any("permanent coating" in p["what"] for p in f.provenance)


def test_opening_on_the_other_side_does_not_count(tmp_path):
    res = make(tmp_path / "t", rect((4, 9), (6, 11), "B.Mask"))
    assert res.status == "pass" and front(res)["table"] == "B4"


@pytest.mark.parametrize("tenting,status", [("(tenting (front yes) (back none))", "pass"), ("(tenting (front no) (back none))", "fail"),
                                            ("", "fail")], ids=["tented", "not tented", "as the board"])
def test_via_tenting(tmp_path, tenting, status):
    res = make(tmp_path / "t", via(5, 9.8, 0.6, 0.3, "A", tenting), setup="(tenting (front no) (back yes))")     # the board default
    assert res.status == status, res.summary


def test_covered_pair_too_close_fails_by_b4(tmp_path):
    res = make(tmp_path / "t", *(track((12, y), (16, y), 0.3, "F.Cu", net) for y, net in ((10, "A"), (10.4, "B"))))
    assert res.status == "fail" and front(res)["table"] == "B4" and front(res)["distance_mm"] == pytest.approx(0.1, abs=1e-3)
    assert "B4 external coated: both coppers under solder mask)" in res.findings[0].message


@pytest.mark.parametrize("extra,table,holds", [(None, "B4", 100), ("track", "B2", 30)])
def test_without_voltages(tmp_path, extra, table, holds):
    res = opened(tmp_path / "t", extra, volts=False) if extra else make(tmp_path / "t", volts=False)
    row = front(res)
    assert row["table"] == table and row["holds_v"] == holds and table in res.findings[0].message
