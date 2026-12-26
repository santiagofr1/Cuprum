"""Clearance by voltage with the solder mask: IPC-2221C B2 / B4 / B1 on small synthetic boards."""

import pytest

from pcb_text import edges, footprint, rect, track, via, write_board

from cuprum.board import board_facts
from cuprum.checks import all_checks
from cuprum.checks.voltage_clear import held_voltage, required_mm
from cuprum.ingest import load_board
from cuprum.infer import infer
from cuprum.project import find_project
from cuprum.runner import RunInput, make_context
from cuprum.schematic import Component, Netlist, load_netlist



def test_table_values():
    volts = (15, 30, 50, 60, 100, 101, 150, 170, 250, 300, 500)
    assert [required_mm(v, "B4") for v in volts] == [0.075, 0.075, 0.3, 0.3, 0.3, 0.8, 0.8, 0.8, 0.8, 0.8, 1.6]
    assert required_mm(600, "B4") == pytest.approx(1.6 + 0.305)
    assert required_mm(60, "B2") == 0.64 and required_mm(60, "B1") == 0.1
    assert held_voltage(0.35, "B4") == 100 and held_voltage(0.25, "B2") == 30 and held_voltage(0.8, "B4") == 300
    assert held_voltage(1.905, "B4") == pytest.approx(600)


# both edges of every row of Table 6-1: 15, 16-30, 31-50, 51-100, 101-150, 151-170, 171-250, 251-300, 301-500 V
EDGES = (15, 16, 30, 31, 50, 51, 100, 101, 150, 151, 170, 171, 250, 251, 300, 301, 500)


@pytest.mark.parametrize("column,values", [
    ("B5", [0.075] * 3 + [0.13] * 4 + [0.4] * 8 + [0.8] * 2),
    ("A6", [0.13] * 7 + [0.4] * 8 + [0.8] * 2),
    ("A7", [0.13, 0.25, 0.25, 0.4, 0.4, 0.5, 0.5] + [0.8] * 8 + [1.5] * 2),
    ("A8", [0.13, 0.25, 0.25, 0.8, 0.8, 1.0, 1.0] + [1.6] * 8 + [3.0] * 2)])
def test_assembly_columns(column, values):
    assert [required_mm(v, column) for v in EDGES] == values
    per_volt = 0.0061 if column == "A8" else 0.00305
    assert required_mm(600, column) == pytest.approx(values[-1] + 100 * per_volt)        # per volt above 500 V
    assert held_voltage(values[-1] + 100 * per_volt, column) == pytest.approx(600)


def make(folder, *extra, a="", volts=True, setup="", toml=None, tracks=True, netlist=None):
    """Tracks of nets A (y=10) and B (y=10.65) on F.Cu, 0.35 mm apart, A at 60 V and B at 0 V, plus the `extra` items. `a`: the
    layers of track A."""
    folder.mkdir(exist_ok=True)
    pair = [track((0, 10), (10, 10), 0.3, "F.Cu", "A", a), track((0, 10.65), (10, 10.65), 0.3, "F.Cu", "B")] if tracks else []
    write_board(folder / "T.kicad_pcb", [*edges(-5, -5, 30, 30), *pair, *extra], setup=setup)
    if volts:
        (folder / "cuprum.toml").write_text(toml or '[nets."A"]\nv_max = 60\n\n[nets."B"]\nv_max = 0\n')
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(board)
    netlist = netlist or load_netlist(project)
    ctx = make_context(project, RunInput(board, facts, netlist, infer(project, facts, netlist)))
    check = next(c for c in all_checks() if c.id == "voltage.clearance")
    return check.run(ctx) if volts else check.run_without(ctx)


def front(res):
    return next(r for r in res.data["rows"] if r["layer"] == "F.Cu")


def test_covered_pair_passes_by_b4(tmp_path):
    res = make(tmp_path / "t")
    row = front(res)
    assert res.status == "pass" and not res.findings and row["table"] == "B4" and "under solder mask" in row["why"]
    assert row["distance_mm"] == pytest.approx(0.35, abs=1e-3) and row["required_mm"] == 0.3 and row["exposed_mm"] is None
    assert "permanent coating" in res.summary and "at 117 % of the requirement" in res.summary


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
    assert row["table"] == "B2" and row["required_mm"] == 0.64 and f.data["exposed_net"] == "A" and f.where["net"] == "A"
    assert "B2 external uncoated: copper exposed by a mask opening, on A" in f.message
    assert 0.35 - 1e-3 <= row["distance_mm"] < 0.55 and 9.8 < f.where["y"] < 10.16     # the point is on the exposed copper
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
    assert "B4 external under solder mask)" in res.findings[0].message


@pytest.mark.parametrize("extra,table,holds", [(None, "B4", 100), ("track", "B2", 30)])
def test_without_voltages(tmp_path, extra, table, holds):
    res = opened(tmp_path / "t", extra, volts=False) if extra else make(tmp_path / "t", volts=False)
    row = front(res)
    assert row["table"] == table and row["holds_v"] == holds and table in res.findings[0].message


SMD = '(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Mask") (net "{}"))'


def parts(gap):
    """1 x 1 mm SMD pads of nets A and B with their mask openings, `gap` apart along x."""
    return [footprint("R1", 20, 20, [SMD.format("A")]), footprint("R2", 21 + gap, 20, [SMD.format("B")])]


def assembled(folder, *extra, state="assembled", volts=60, tracks=False, **kw):
    toml = f'[environment]\nassembly = "{state}"\n\n[nets."A"]\nv_max = {volts}\n\n[nets."B"]\nv_max = 0\n'
    return make(folder, *extra, toml=toml, tracks=tracks, **kw)


@pytest.mark.parametrize("state,volts,gap,table,need", [
    ("assembled", 30, 0.26, "A7", 0.25), ("assembled", 30, 0.24, "A7", 0.25), ("assembled", 31, 0.39, "A7", 0.4),
    ("assembled", 60, 0.51, "A7", 0.5), ("assembled", 60, 0.49, "A7", 0.5), ("assembled", 600, 1.79, "A7", 1.805),
    ("assembled", 600, 1.82, "A7", 1.805), ("assembled_coated", 60, 0.14, "A6", 0.13), ("assembled_coated", 60, 0.12, "A6", 0.13),
    ("assembled_coated", 300, 0.35, "A6", 0.4), ("bare", 60, 0.63, "B2", 0.64),
    ("bare", 120, 0.7, "B2", 0.64)])                  # two exposed pads: B2 alone, though B4 asks 0.8 mm under the mask
def test_pads_of_parts(tmp_path, state, volts, gap, table, need):
    res = assembled(tmp_path / "t", *parts(gap), state=state, volts=volts)
    row = front(res)
    assert (row["table"], row["required_mm"], row["distance_mm"]) == (table, pytest.approx(need), pytest.approx(gap))
    assert res.status == ("fail" if gap < need else "pass"), res.summary
    if res.status == "fail":
        said = {p["what"] for p in res.findings[0].provenance}
        assert f"{table} " in res.findings[0].message
        assert (state == "bare") != (f"board assembly: {state}" in said)


def test_the_summary_says_which_assembly(tmp_path):
    res = assembled(tmp_path / "a", *parts(1))
    assert "A7 on component terminations" in res.summary
    res = assembled(tmp_path / "c", *parts(1), state="assembled_coated")
    assert "A6 on component terminations" in res.summary


# a pad of A with a 0.3 mm wide item of B next to it, 24 V (A7 0.25, B2 0.1) or 60 V (A7 0.5, B2 0.64) apart
@pytest.mark.parametrize("volts,gap,table", [(24, 0.2, "A7"), (60, 0.55, "B2")])
def test_termination_to_other_copper_takes_the_stricter(tmp_path, volts, gap, table):
    other = track((20.5 + gap + 0.15, 18), (20.5 + gap + 0.15, 22), 0.3, "F.Cu", "B")
    res = assembled(tmp_path / "t", footprint("R1", 20, 20, [SMD.format("A")]), other, volts=volts)
    row = front(res)
    assert res.status == "fail" and (row["table"], row["distance_mm"]) == (table, pytest.approx(gap, abs=1e-3))
    assert "stricter than" in row["why"] and "on A)" in res.findings[0].message


def test_coating_covers_exposed_copper_that_is_no_termination(tmp_path):
    """Two tracks with mask openings 0.35 mm apart, 60 V: B2 (0.64) bare or uncoated, B5 (0.13) under the coating."""
    both = [track((0, y), (10, y), 0.3, "F.Cu", net, '(layers "F.Cu" "F.Mask")') for y, net in ((10, "A"), (10.65, "B"))]
    for state, status, table in (("assembled", "fail", "B2"), ("assembled_coated", "pass", "B5")):
        res = assembled(tmp_path / state, *both, state=state)
        assert res.status == status and front(res)["table"] == table, res.summary


def test_coated_edge_contacts_stay_uncoated(tmp_path):
    edge = SMD.replace("smd", "connect")
    res = assembled(tmp_path / "t", footprint("J1", 20, 20, [edge.format("A")]), footprint("R2", 21.3, 20, [SMD.format("B")]),
                    state="assembled_coated")
    row = front(res)
    assert res.status == "fail" and (row["table"], row["required_mm"]) == ("B2", 0.64)


@pytest.mark.parametrize("second,status,table", [({"R2": False}, "pass", "A7"), ({"R2": True}, "fail", "B2"), ({}, "fail", "B2")],
                         ids=["fitted", "do not populate", "not in the schematic"])
def test_only_fitted_parts_have_terminations(tmp_path, second, status, table):
    """Pads 0.55 mm apart at 60 V: A7 asks 0.5 mm between two terminations, B2 0.64 mm when one gets no part."""
    netlist = Netlist({ref: Component(ref, "1k", "", "", "", "", dnp=dnp) for ref, dnp in ({"R1": False} | second).items()})
    res = assembled(tmp_path / "t", *parts(0.55), netlist=netlist)
    assert res.status == status and front(res)["table"] == table, res.summary


@pytest.mark.parametrize("state,holds,table", [("bare", 30, "B2"), ("assembled", 100, "A7"), ("assembled_coated", 300, "A6")])
def test_assembled_without_voltages(tmp_path, state, holds, table):
    """Pads 0.55 mm apart: what each column says they hold."""
    folder = tmp_path / "t"
    folder.mkdir()
    (folder / "cuprum.toml").write_text(f'[environment]\nassembly = "{state}"\n')
    res = make(folder, *parts(0.55), volts=False, tracks=False)
    row = front(res)
    assert (row["holds_v"], row["table"]) == (holds, table)


HIGH = "\n[insulation]\naltitude_m = {}\n"


@pytest.mark.parametrize("altitude,table,need,status", [(3050, "B2", 0.64, "pass"), (3051, "B3", 1.5, "fail")])
def test_bare_exposed_copper_above_3050_m_takes_b3(tmp_path, altitude, table, need, status):
    """Pads 0.65 mm apart at 60 V: B2 asks 0.64 mm up to 3050 m, B3 1.5 mm above (#164)."""
    toml = '[nets."A"]\nv_max = 60\n\n[nets."B"]\nv_max = 0\n' + HIGH.format(altitude)
    res = make(tmp_path / "t", *parts(0.65), toml=toml, tracks=False)
    row = front(res)
    assert (row["table"], row["required_mm"], res.status) == (table, need, status), res.summary


@pytest.mark.parametrize("state,table,need", [("assembled", "A8", 1.0), ("assembled_coated", "A6", 0.13)])
def test_terminations_above_3050_m(tmp_path, state, table, need):
    """A7 stops at 3050 m: above it an uncoated termination takes A8; a coated one stays A6."""
    toml = f'[environment]\nassembly = "{state}"\n\n[nets."A"]\nv_max = 60\n\n[nets."B"]\nv_max = 0\n' + HIGH.format(4000)
    res = make(tmp_path / "t", *parts(0.7), toml=toml, tracks=False)
    row = front(res)
    assert (row["table"], row["required_mm"]) == (table, need), res.summary
    if state == "assembled":
        assert "above 3050 m" in res.summary and res.status == "fail"


def test_values_of_b3():
    assert [required_mm(v, "B3") for v in EDGES] == [0.1] * 3 + [0.64] * 2 + [1.5] * 2 + [3.2] * 4 + [6.4] * 2 + [12.5] * 4
    assert required_mm(600, "B3") == pytest.approx(12.5 + 100 * 0.025)
