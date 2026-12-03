"""Clearance by voltage with the solder mask: IPC-2221B B2 / B4 / B1 on small synthetic boards."""
import sys

import pytest

sys.path.append("/usr/lib/python3/dist-packages")
import pcbnew  # noqa: E402

from cuprum.board import board_facts, load_board  # noqa: E402
from cuprum.checks import all_checks  # noqa: E402
from cuprum.checks.voltage_clear import held_voltage, required_mm  # noqa: E402
from cuprum.infer import infer  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.runner import RunInput, make_context  # noqa: E402
from cuprum.schematic import load_netlist  # noqa: E402

V = pcbnew.VECTOR2I_MM
MM = pcbnew.FromMM


def test_table_values():
    volts = (15, 30, 50, 60, 100, 101, 150, 170, 250, 300, 500)
    assert [required_mm(v, True, True) for v in volts] == [0.05, 0.05, 0.13, 0.13, 0.13, 0.4, 0.4, 0.4, 0.4, 0.4, 0.8]
    assert required_mm(600, True, True) == pytest.approx(0.8 + 0.305)
    assert required_mm(60, True) == 0.6 and required_mm(60, False) == required_mm(60, False, True) == 0.1   # inner stays B1
    assert held_voltage(0.25, True, True) == 100 and held_voltage(0.25, True) == 30 and held_voltage(0.4, True, True) == 300
    assert held_voltage(1.105, True, True) == pytest.approx(600)


def segment(board, layer, a, b, width, net=None):
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(V(*a))
    t.SetEnd(V(*b))
    t.SetWidth(MM(width))
    t.SetLayer(layer)
    board.Add(t)
    if net:
        t.SetNet(board.FindNet(net))
    return t


def shape(board, parent, layer, a, b):
    s = pcbnew.PCB_SHAPE(parent, pcbnew.SHAPE_T_RECTANGLE)
    s.SetStart(V(*a))
    s.SetEnd(V(*b))
    s.SetWidth(0)
    s.SetFilled(True)
    s.SetLayer(layer)
    parent.Add(s)


def make(folder, extra=None, volts=True):
    """Tracks of nets A (y=10) and B (y=10.55) on F.Cu, 0.25 mm apart, A at 60 V and B at 0 V. `extra(board, track_a)`."""
    folder.mkdir()
    path = str(folder / "T.kicad_pcb")
    board = pcbnew.NewBoard(path)
    for name in "AB":
        board.Add(pcbnew.NETINFO_ITEM(board, name))
    for a, b in (((-5, -5), (30, -5)), ((30, -5), (30, 30)), ((30, 30), (-5, 30)), ((-5, 30), (-5, -5))):
        edge = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
        edge.SetStart(V(*a))
        edge.SetEnd(V(*b))
        edge.SetLayer(pcbnew.Edge_Cuts)
        board.Add(edge)
    track_a = segment(board, pcbnew.F_Cu, (0, 10), (10, 10), 0.3, "A")
    segment(board, pcbnew.F_Cu, (0, 10.55), (10, 10.55), 0.3, "B")
    if extra:
        extra(board, track_a)
    pcbnew.SaveBoard(path, board)
    (folder / "T.kicad_pro").touch(exist_ok=True)
    if volts:
        (folder / "cuprum.toml").write_text('[nets."A"]\nv_max = 60\n\n[nets."B"]\nv_max = 0\n')
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(project, board)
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


def drawing(board, _a):
    shape(board, board, pcbnew.F_Mask, (4, 9.7), (6, 10.1))


def footprint_pad(board, _a):
    """A mask-only aperture pad of a footprint over track A."""
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference("J1")
    board.Add(fp)
    pad = pcbnew.PAD(fp)
    pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    pad.SetShape(pcbnew.PAD_SHAPE_RECTANGLE)
    pad.SetSize(V(1, 0.3))
    layers = pcbnew.LSET()
    layers.AddLayer(pcbnew.F_Mask)
    pad.SetLayerSet(layers)
    pad.SetPosition(V(5, 9.9))
    fp.Add(pad)


def masked_track(_board, a):
    a.SetHasSolderMask(True)


def mask_zone(board, _a):
    z = pcbnew.ZONE(board)
    z.SetLayer(pcbnew.F_Mask)
    z.Outline().NewOutline()
    for x, y in ((4, 9), (6, 9), (6, 10.1), (4, 10.1)):
        z.Outline().Append(MM(x), MM(y))
    board.Add(z)


@pytest.mark.parametrize("opening", [drawing, footprint_pad, masked_track, mask_zone])
def test_mask_opening_fails_by_b2(tmp_path, opening):
    res = make(tmp_path / "t", opening)
    assert res.status == "fail" and len(res.findings) == 1
    f, row = res.findings[0], front(res)
    assert row["table"] == "B2" and row["required_mm"] == 0.6 and f.data["exposed_net"] == "A" and f.where["net"] == "A"
    assert "B2 external uncoated: copper exposed by a mask opening, on A" in f.message
    assert 0.25 - 1e-3 <= row["distance_mm"] < 0.45 and 9.8 < f.where["y"] < 10.16     # the point is on the exposed copper
    assert any("permanent coating" in p["what"] for p in f.provenance)


def test_opening_on_the_other_side_does_not_count(tmp_path):
    res = make(tmp_path / "t", lambda b, a: shape(b, b, pcbnew.B_Mask, (4, 9), (6, 11)))
    assert res.status == "pass" and front(res)["table"] == "B4"


@pytest.mark.parametrize("mode,status", [(pcbnew.TENTING_MODE_TENTED, "pass"), (pcbnew.TENTING_MODE_NOT_TENTED, "fail"),
                                         (pcbnew.TENTING_MODE_FROM_BOARD, "fail")])
def test_via_tenting(tmp_path, mode, status):
    def via(board, _a):
        board.GetDesignSettings().m_TentViasFront = False                       # the board default is "not tented"
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(V(5, 9.8))
        v.SetWidth(MM(0.6))
        v.SetDrill(MM(0.3))
        board.Add(v)
        v.SetNet(board.FindNet("A"))
        v.SetFrontTentingMode(mode)
    res = make(tmp_path / "t", via)
    assert res.status == status, res.summary


def test_covered_pair_too_close_fails_by_b4(tmp_path):
    def closer(board, _a):
        for y, net in ((10, "A"), (10.4, "B")):
            segment(board, pcbnew.F_Cu, (12, y), (16, y), 0.3, net)
    res = make(tmp_path / "t", closer)
    assert res.status == "fail" and front(res)["table"] == "B4" and front(res)["distance_mm"] == pytest.approx(0.1, abs=1e-3)
    assert "B4 external coated: both coppers under solder mask)" in res.findings[0].message


@pytest.mark.parametrize("extra,table,holds", [(None, "B4", 100), (masked_track, "B2", 30)])
def test_without_voltages(tmp_path, extra, table, holds):
    res = make(tmp_path / "t", extra, volts=False)
    row = front(res)
    assert row["table"] == table and row["holds_v"] == holds and table in res.findings[0].message
