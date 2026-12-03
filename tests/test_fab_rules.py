"""Fab rules by via/pad and copper weight: the tables, and kicad-cli DRC on small synthetic boards."""
import re
import shutil
import sys

import pytest

sys.path.append("/usr/lib/python3/dist-packages")
import pcbnew  # noqa: E402

from cuprum import fab_rules  # noqa: E402
from cuprum.board import board_facts, load_board  # noqa: E402
from cuprum.checks import all_checks  # noqa: E402
from cuprum.infer import infer  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.runner import RunInput, make_context  # noqa: E402
from cuprum.schematic import load_netlist  # noqa: E402

need_cli = pytest.mark.skipif(not shutil.which("kicad-cli"), reason="kicad-cli not found")
V = pcbnew.VECTOR2I_MM
MM = pcbnew.FromMM


def test_weight_classes():
    jlc = fab_rules.track_space_table("jlcpcb", 2)
    assert [fab_rules.weight_class(um, jlc)[0] for um in (18, 35, 52, 53, 70, 87.5, 105, 140, 210)] == \
        [1, 1, 1, 2, 2, 2.5, 3.5, 4.5, 4.5]
    pcbway = fab_rules.track_space_table("pcbway", 4)
    assert fab_rules.weight_class(105, pcbway) == (3, 0.203, 0.254) and fab_rules.weight_class(70, pcbway) == (2, 0.152, 0.178)


@pytest.mark.parametrize("fab,um,n,track,space,via,pth", [
    ("jlcpcb", 35, 2, 0.10, 0.10, 0.05, 0.18), ("jlcpcb", 35, 4, 0.09, 0.09, 0.05, 0.15),
    ("jlcpcb", 70, 2, 0.16, 0.16, 0.05, 0.254), ("jlcpcb", 70, 4, 0.15, 0.15, 0.05, 0.254),
    ("pcbway", 35, 2, 0.10, 0.10, 0.15, 0.15), ("pcbway", 105, 2, 0.203, 0.254, 0.15, 0.15),
    ("generic", 35, 2, 0.15, 0.15, 0.15, 0.15), ("generic", 70, 2, 0.20, 0.20, 0.15, 0.15),
    ("generic", 105, 2, 0.30, 0.30, 0.15, 0.15)])
def test_limits(fab, um, n, track, space, via, pth):
    lim = fab_rules.limits(fab, {"F.Cu": um, "B.Cu": um}, n)
    assert (lim["layers"]["F.Cu"]["track_mm"], lim["layers"]["F.Cu"]["space_mm"]) == (track, space)
    assert (lim["via_ring_mm"], lim["pth_ring_mm"]) == (via, pth)


def track(board, x0, y, layer, width):
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(V(x0, y))
    t.SetEnd(V(x0 + 5, y))
    t.SetWidth(MM(width))
    t.SetLayer(layer)
    board.Add(t)
    return t


def fab_check(folder, copper, width=0.12, layers=2, fab="jlcpcb", rename=False):
    """A board with a 0.6/0.3 via at x=2, a 0.36/0.3 via at x=14, a PTH pad with a 0.15 ring at x=8, a `width` track on F.Cu (y=10) and B.Cu
    (y=15), and on both layers a pair of 0.3 mm tracks 0.12 mm apart (y=20)."""
    folder.mkdir()
    path = str(folder / "T.kicad_pcb")
    board = pcbnew.NewBoard(path)
    board.SetCopperLayerCount(layers)
    if rename:
        board.SetLayerName(pcbnew.F_Cu, "Top")
    for a, b in (((-5, -5), (30, -5)), ((30, -5), (30, 30)), ((30, 30), (-5, 30)), ((-5, 30), (-5, -5))):
        edge = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
        edge.SetStart(V(*a))
        edge.SetEnd(V(*b))
        edge.SetLayer(pcbnew.Edge_Cuts)
        board.Add(edge)
    for x, dia in ((2, 0.6), (14, 0.36)):
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(V(x, 2))
        via.SetWidth(MM(dia))
        via.SetDrill(MM(0.3))
        board.Add(via)
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference("J1")
    board.Add(fp)
    pad = pcbnew.PAD(fp)
    pad.SetNumber("1")
    pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
    pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    pad.SetSize(V(1.3, 1.3))
    pad.SetDrillSize(V(1.0, 1.0))
    pad.SetLayerSet(pcbnew.PAD.PTHMask())
    pad.SetPosition(V(8, 2))
    fp.Add(pad)
    for k, layer in enumerate((pcbnew.F_Cu, pcbnew.B_Cu)):
        track(board, 0, 10 + 5 * k, layer, width)
        for j, name in enumerate(("A", "B")):
            net = board.FindNet(f"{name}{k}")
            if net is None:
                net = pcbnew.NETINFO_ITEM(board, f"{name}{k}")
                board.Add(net)
            track(board, 10 * k, 20 + 0.42 * j, layer, 0.3).SetNet(net)
    pcbnew.SaveBoard(path, board)
    (folder / "T.kicad_pro").touch(exist_ok=True)
    names = ("Top" if rename else "F.Cu", "B.Cu")
    cu = ", ".join(f'"{n}" = {um}' for n, um in zip(names, copper))
    (folder / "cuprum.toml").write_text(f'[environment]\nfab = "{fab}"\ncopper_um = {{ {cu} }}\n')
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(project, board)
    netlist = load_netlist(project)
    ctx = make_context(project, RunInput(board, facts, netlist, infer(project, facts, netlist)))
    return next(c for c in all_checks() if c.id == "integrity.fab").run(ctx)


def hits(res, rule):
    """[(x, y)] of the violations of the rules whose name starts with `rule`."""
    return [(f.where["x"], f.where["y"]) for f in res.findings if re.search(rf"rule '{re.escape(rule)}", f.message)]


@need_cli
def test_jlcpcb_two_layers_with_one_heavy_side(tmp_path):
    res = fab_check(tmp_path / "t", (70, 35))
    assert [x for x, _ in hits(res, "fab: min annular ring (via)")] == [14]               # 0.15 ring passes, 0.03 fails
    assert [x for x, _ in hits(res, "fab: min annular ring (PTH pad)")] == [8]           # 0.15 ring, 2 oz asks 0.254
    assert [y for _, y in hits(res, "fab: min track width F.Cu")] == [10]                # 0.12 on 70 um fails
    assert not hits(res, "fab: min track width B.Cu")                                    # and passes on 35 um
    assert hits(res, "fab: min copper spacing F.Cu") and not hits(res, "fab: min copper spacing B.Cu")
    assert res.data["limits"]["layers"]["F.Cu"]["track_mm"] == 0.16 and res.data["limits"]["pth_ring_mm"] == 0.254
    assert any("copper F.Cu 70 um (2 oz)" in p["what"] and p["source"] == "declared" for p in res.findings[0].provenance)


@need_cli
def test_jlcpcb_one_ounce(tmp_path):
    res = fab_check(tmp_path / "t", (35, 35))
    assert len(hits(res, "fab: min annular ring (via)")) == 1 and len(hits(res, "fab: min annular ring (PTH pad)")) == 1
    assert not hits(res, "fab: min track width") and not hits(res, "fab: min copper spacing")
    res = fab_check(tmp_path / "narrow", (35, 35), width=0.095)
    assert len(hits(res, "fab: min track width")) == 2
    res = fab_check(tmp_path / "four", (35, 35), width=0.095, layers=4)                  # multilayer: 0.09, ring 0.15
    assert not hits(res, "fab: min track width") and not hits(res, "fab: min annular ring (PTH pad)")


@need_cli
def test_via_rule_matches_and_renamed_layer(tmp_path):
    res = fab_check(tmp_path / "t", (70, 35), fab="pcbway", rename=True)
    assert [x for x, _ in hits(res, "fab: min annular ring")] == [14]                    # the 0.15 rings pass
    assert [y for _, y in hits(res, "fab: min track width F.Cu")] == [10]
    res = fab_check(tmp_path / "g", (35, 35), fab="generic")
    assert len(hits(res, "fab: min track width")) == 2                                   # 0.12 < 0.15
