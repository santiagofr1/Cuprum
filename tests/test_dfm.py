"""Manufacturing checks on small synthetic boards: each defect with a healthy twin, numbers worked out from the dimensions."""
import dataclasses
import json
from math import radians, sin, tan
import shutil

import pytest
from shapely.geometry import box

from pcb_text import edges, footprint, line, rect, track, via, write_board

from cuprum import fab_rules
from cuprum.board import board_facts
from cuprum.checks import all_checks
from cuprum.checks.dfm import acid_traps
from cuprum.infer import infer
from cuprum.ingest import load_board
from cuprum.model.board import Zone
from cuprum.project import find_project
from cuprum.runner import RunInput, make_context
from cuprum.schematic import load_netlist

need_cli = pytest.mark.skipif(not shutil.which("kicad-cli"), reason="kicad-cli not found")


def context(folder, items, fab="jlcpcb", um=35, layers=2, severities=None):
    folder.mkdir()
    path = write_board(folder / "T.kicad_pcb", [*edges(-5, -5, 40, 30), *items], layers)
    if severities:
        path.with_suffix(".kicad_pro").write_text(json.dumps({"board": {"design_settings": {"rule_severities": severities}}}))
    (folder / "cuprum.toml").write_text(f'[environment]\nfab = "{fab}"\ncopper_um = {{ "F.Cu" = {um}, "B.Cu" = {um} }}\n')
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(board)
    netlist = load_netlist(project)
    return make_context(project, RunInput(board, facts, netlist, infer(project, facts, netlist)))


def run(ctx, check):
    return next(c for c in all_checks() if c.id == check).run(ctx)


def pad(ref, x, y, net, w=1.0, h=1.0):
    return footprint(ref, x, y, [f'(pad "1" smd rect (at 0 0) (size {w} {h}) (layers "F.Cu" "F.Mask") (net "{net}"))'])


# ---------------------------------------------------------------- solder mask bridges
def pair(gap, nets=("A", "B")):
    """Two 1 x 1 mm pads with `gap` between their openings (no mask margin)."""
    return [pad("R1", 10, 10, nets[0]), pad("R2", round(11 + gap, 4), 10, nets[1])]


@pytest.mark.parametrize("gap,severity", [(0.08, "warning"), (0.12, "info"), (0.2, None), (0.0, None)],
                         ids=["too narrow", "only for green", "wide", "touching is DRC's"])
def test_mask_bridge(tmp_path, gap, severity):
    res = run(context(tmp_path / "t", pair(gap)), "integrity.mask_bridges")
    if severity is None:
        assert res.status == "pass" and not res.findings
        return
    (f,) = res.findings
    assert f.severity == severity and res.status == ("warn" if severity == "warning" else "pass")
    assert f.data["gap_mm"] == pytest.approx(gap, abs=1e-4) and f.data["components"] == ["R1", "R2"]
    assert f.where["x"] == pytest.approx(10.5 + gap / 2, abs=1e-3) and 9.5 <= f.where["y"] <= 10.5


def test_mask_bridge_of_one_net_does_not_count(tmp_path):
    assert not run(context(tmp_path / "t", pair(0.05, ("A", "A"))), "integrity.mask_bridges").findings


@pytest.mark.parametrize("fab,um,gap,found", [("jlcpcb", 70, 0.15, True), ("jlcpcb", 35, 0.15, False),
                                              ("pcbway", 70, 0.12, True), ("pcbway", 35, 0.12, False),
                                              ("generic", 35, 0.1008, True), ("jlcpcb", 35, 0.1008, True)])
def test_mask_bridge_by_fab_and_copper(tmp_path, fab, um, gap, found):
    """jlcpcb: 0.10 / 0.13 black, 0.20 from 2 oz; pcbway 0.1016 / 0.1143, 0.127; generic 0.1016 / 0.13, 0.20."""
    res = run(context(tmp_path / "t", pair(gap), fab, um), "integrity.mask_bridges")
    assert bool(res.findings) == found


# ---------------------------------------------------------------- slivers
def spiked(width):
    """A 2 x 1 mm piece of drawn copper with a 2 mm tongue `width` wide."""
    return [rect((10, 10), (12, 11), "F.Cu"), rect((12, 10.5 - width / 2), (14, 10.5 + width / 2), "F.Cu")]


def test_sliver(tmp_path):
    res = run(context(tmp_path / "t", spiked(0.06)), "integrity.slivers")
    (f,) = res.findings
    assert res.status == "warn" and f.data["min_mm"] == 0.10 and f.where["layer"] == "F.Cu"
    assert "the longest 2 mm" in f.message and 12 < f.where["x"] < 14 and f.where["y"] == pytest.approx(10.5, abs=0.03)
    res = run(context(tmp_path / "ok", spiked(0.3)), "integrity.slivers")
    assert res.status == "pass" and not res.findings


def test_corners_and_narrow_tracks_are_not_slivers(tmp_path):
    items = [rect((10, 10), (12, 11), "F.Cu"), track((20, 10), (25, 10), 0.06, "F.Cu", "A"),
             track((20, 15), (25, 15), 0.4, "F.Cu", "A"), via(25, 15, 0.6, 0.3, "A")]
    assert not run(context(tmp_path / "t", items), "integrity.slivers").findings


# ---------------------------------------------------------------- acid traps
def leaving(dx, dy):
    """A 0.2 mm track from the middle of a 2 x 1 mm pad towards (dx, dy)."""
    return [pad("J1", 10, 10, "A", 2, 1), track((10, 10), (10 + dx, 10 + dy), 0.2, "F.Cu", "A")]


def test_acid_trap_where_a_track_leaves_a_pad_at_40_degrees(tmp_path):
    ctx = context(tmp_path / "t", leaving(3, 2.517))           # atan(2.517 / 3) = 40 degrees from the pad's edge
    res = run(ctx, "integrity.acid_traps")
    (f,) = res.findings
    assert res.status == "warn" and f.data["angle_deg"] == pytest.approx(40, abs=0.5) and f.data["places"] == 1
    # the lower edge of the track, 0.1 mm from its middle, meets the edge of the pad at y = 10.5
    assert f.where["y"] == pytest.approx(10.5, abs=0.002)
    a = radians(40)
    assert f.where["x"] == pytest.approx(10 + 0.5 / tan(a) + 0.1 / sin(a), abs=0.01)
    # a pour of the net over the wedge leaves no trap
    filled = dataclasses.replace(ctx.board, zones=(Zone("A", {"F.Cu": box(8, 9, 14, 13)}),))
    assert not acid_traps(filled)


@pytest.mark.parametrize("degrees,severity", [(40, "warning"), (43, "warning"), (45, "info"), (60, "info"), (75, "info")])
def test_acid_trap_warns_only_below_45_degrees(tmp_path, degrees, severity):
    """Leaving a pad at 45 degrees is how boards are routed: it is listed, but it is no warning."""
    res = run(context(tmp_path / "t", leaving(3, round(3 * tan(radians(degrees)), 6))), "integrity.acid_traps")
    (f,) = res.findings
    assert f.severity == severity and res.status == ("warn" if severity == "warning" else "pass")
    assert f.data["angle_deg"] == pytest.approx(degrees, abs=0.5) and f.data["sharp"] == (severity == "warning")
    assert res.data == {"traps": 1, "sharp": int(severity == "warning")}


@pytest.mark.parametrize("dx,dy", [(0, 3), (3, 0), (0.3, 3)], ids=["down", "right", "a little off square"])
def test_square_entry_is_no_trap(tmp_path, dx, dy):
    assert not run(context(tmp_path / "t", leaving(dx, dy)), "integrity.acid_traps").findings


def test_tracks_that_meet_in_the_open_are_the_angle_checks(tmp_path):
    items = [track((10, 10), (20, 10), 0.3, "F.Cu", "A"), track((20, 10), (16, 14), 0.3, "F.Cu", "A"),
             track((10, 20), (20, 20), 0.3, "F.Cu", "A"), track((20, 20), (24, 24), 0.3, "F.Cu", "A")]
    ctx = context(tmp_path / "t", items)
    assert not run(ctx, "integrity.acid_traps").findings and run(ctx, "integrity.angles").data["acute"] == 1


# ---------------------------------------------------------------- hole to copper and silkscreen, by KiCad's DRC
def silk(gap):
    """A 0.15 mm silkscreen line `gap` under a 2 x 2 mm pad: pad edge at y = 11, line centred gap + 0.075 below."""
    y = round(11 + gap + 0.075, 4)
    return [pad("P1", 10, 10, "A", 2, 2), line((8, y), (12, y), "F.SilkS", 0.15)]


def of_type(res, kind):
    return [f for f in res.findings if f.data.get("type") == kind]


@need_cli
@pytest.mark.parametrize("fab,gap,found", [("jlcpcb", 0.1, True), ("jlcpcb", 0.2, False), ("generic", 0.1, True)])
def test_silkscreen_near_a_pad(tmp_path, fab, gap, found):
    res = run(context(tmp_path / "t", silk(gap), fab, severities={"silk_over_copper": "ignore"}), "integrity.fab")
    hits = of_type(res, "silk_over_copper")
    assert len(hits) == found                       # also when the project ignores silkscreen
    if found:
        assert hits[0].where["refs"] == ["P1"] and "0.1 mm from one" in hits[0].message and "0.15 mm" in hits[0].message


def near_holes(gap):
    """Three 0.2 mm tracks, each `gap` from the hole of a plated pad, of a via and of an unplated hole."""
    drill, out = 0.8, []
    for x, hole in ((5, "pth"), (15, "via"), (25, "npth")):
        y = round(10 + 0.1 + gap + drill / 2, 4)
        out.append(track((x - 4, 10), (x + 4, 10), 0.2, "F.Cu", "B"))
        if hole == "via":
            out.append(via(x, y, 0.9, drill, "A"))
        else:
            kind, size, net = ("thru_hole", 0.9, '(net "A")') if hole == "pth" else ("np_thru_hole", 0.8, "")
            out.append(footprint(f"H{x}", x, y, [f'(pad "{1 if net else ""}" {kind} circle (at 0 0) (size {size} {size}) '
                                                 f'(drill {drill}) (layers "*.Cu" "*.Mask") {net})'], "through_hole"))
    return out


@need_cli
def test_jlcpcb_hole_to_track(tmp_path):
    """0.25 mm: under the 0.28 of a plated pad, over the 0.2 of a via and of an unplated hole."""
    res = run(context(tmp_path / "t", near_holes(0.25)), "integrity.fab")
    assert len(of_type(res, "hole_clearance")) == 1
    assert "PTH hole to track" in of_type(res, "hole_clearance")[0].message
    assert len(of_type(run(context(tmp_path / "close", near_holes(0.15)), "integrity.fab"), "hole_clearance")) == 3
    assert not of_type(run(context(tmp_path / "ok", near_holes(0.3)), "integrity.fab"), "hole_clearance")


@need_cli
def test_what_pcbway_does_not_publish_is_said(tmp_path):
    res = run(context(tmp_path / "t", [track((0, 0), (5, 0), 0.3, "F.Cu", "A")], "pcbway"), "integrity.fab")
    assert res.status == "info" and "not checked" in res.summary and "hole to copper on any layer" in res.summary
    assert "silkscreen" in res.summary and res.data["unchecked"]
    assert fab_rules.limits("pcbway", {"F.Cu": 35, "B.Cu": 35}, 4).get("inner_hole_mm") == 0.1778
    assert not fab_rules.unchecked("jlcpcb", 2) and not fab_rules.unchecked("generic", 4)
