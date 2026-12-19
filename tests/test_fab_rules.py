"""Fab rules by via/pad and copper weight: the tables, and kicad-cli DRC on small synthetic boards."""
import re
import shutil

import pytest

from pcb_text import edges, footprint, track, via, write_board

from cuprum import fab_rules
from cuprum.board import board_facts
from cuprum.checks import all_checks
from cuprum.ingest import load_board
from cuprum.infer import infer
from cuprum.project import find_project
from cuprum.runner import RunInput, make_context
from cuprum.schematic import load_netlist

need_cli = pytest.mark.skipif(not shutil.which("kicad-cli"), reason="kicad-cli not found")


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


def fab_check(folder, copper, width=0.12, layers=2, fab="jlcpcb", rename=False):
    """A board with a 0.6/0.3 via at x=2, a 0.36/0.3 via at x=14, a PTH pad with a 0.15 ring at x=8, a `width` track on F.Cu (y=10) and B.Cu
    (y=15), and on both layers a pair of 0.3 mm tracks 0.12 mm apart (y=20)."""
    folder.mkdir()
    items = [*edges(-5, -5, 30, 30), via(2, 2, 0.6, 0.3), via(14, 2, 0.36, 0.3),
             footprint("J1", 8, 2, ['(pad "1" thru_hole circle (at 0 0) (size 1.3 1.3) (drill 1) (layers "*.Cu" "*.Mask"))'], "through_hole")]
    for k, layer in enumerate(("F.Cu", "B.Cu")):
        items.append(track((0, 10 + 5 * k), (5, 10 + 5 * k), width, layer))
        items += [track((10 * k, 20 + 0.42 * j), (10 * k + 5, 20 + 0.42 * j), 0.3, layer, f"{name}{k}") for j, name in enumerate("AB")]
    write_board(folder / "T.kicad_pcb", items, layers, {"F.Cu": "Top"} if rename else None)
    names = ("Top" if rename else "F.Cu", "B.Cu")
    cu = ", ".join(f'"{n}" = {um}' for n, um in zip(names, copper))
    (folder / "cuprum.toml").write_text(f'[environment]\nfab = "{fab}"\ncopper_um = {{ {cu} }}\n')
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(board)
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
