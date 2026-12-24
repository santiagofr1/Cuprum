"""current.reliefs on small boards of one shape each: the cases the generated boards (relief, relief_ok) do not show."""
import dataclasses
import json
import zipfile

import pytest

from boards_common import load_env, run_check
from cuprum.checks.reliefs import reliefs
from cuprum.ingest import load_board, snapshot
from cuprum.ingest.kicad_files import load
from pcb_text import edges, footprint, track, write_board

SPOKE, GAP, RISE = 0.3, 0.5, 10.0
FOUR = 4 * 0.048 * RISE ** 0.44 * (SPOKE / 0.0254 * 35 / 25.4) ** 0.725       # A of 4 spokes in 35 um, IPC-2221 outer layer


def zone(layer, x0, y0, x1, y1, net="/P", joins=""):
    return (f'(zone (net "{net}") (layer "{layer}") (hatch edge 0.5) (connect_pads {joins} (clearance 0.5)) (min_thickness 0.2) '
            f'(fill yes (thermal_gap {GAP}) (thermal_bridge_width {SPOKE}) (island_removal_mode 0)) '
            f'(polygon (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))))')


def smd(ref, x, y, extra="", net="/P", side="F", own=""):
    return footprint(ref, x, y, [f'(pad "1" smd rect (at 0 0) (size 3 3) (layers "{side}.Cu" "{side}.Mask") (net "{net}") {extra})'],
                     layer=f"{side}.Cu", extra=own)


def tht(ref, x, y, net="/P"):
    return footprint(ref, x, y, [f'(pad "1" thru_hole rect (at 0 0) (size 3 3) (drill 1.5) (layers "*.Cu" "*.Mask") (net "{net}"))'],
                     attr="through_hole")


def board(tmp_path, items, toml="", pro=None):
    path = write_board(tmp_path / "T.kicad_pcb", [*edges(0, 0, 50, 30), *items])
    if pro:
        path.with_suffix(".kicad_pro").write_text(json.dumps(pro))
    (tmp_path / "cuprum.toml").write_text("schema = 1\n" + toml)
    return path


def case(*injections, net="/P"):
    listed = ", ".join(f'{{ pad = "{p}.1", amps = {a} }}' for p, a in injections)
    return f'\n[[currents]]\nname = "feed"\nnet = "{net}"\ninjections = [ {listed} ]\n'


def check(tmp_path):
    return run_check(load_env(tmp_path)[2], "current.reliefs")


def by_rule(res, rule):
    return {f.data["components"][0]: f for f in res.findings if f.data["rule_id"] == f"relief.{rule}"}


def test_no_spoke_is_a_failure_and_a_track_makes_it_a_warning(tmp_path):
    """Another net passes in front of each spoke of J1, just outside the gap: the pour cannot reach any of them."""
    blockers = [track((x0, y0), (x1, y1), 0.2, "F.Cu", "/X") for x0, y0, x1, y1 in
                ((17.2, 14.6, 17.2, 15.4), (12.8, 14.6, 12.8, 15.4), (14.6, 17.2, 15.4, 17.2), (14.6, 12.8, 15.4, 12.8))]
    items = [zone("F.Cu", 5, 5, 45, 25), smd("J1", 15, 15), smd("J2", 35, 15), *blockers]
    board(tmp_path, items)
    res = check(tmp_path)
    found = by_rule(res, "starved")
    assert res.status == "fail" and list(found) == ["J1.1"] and found["J1.1"].severity == "error"
    assert "nothing else connects it" in found["J1.1"].message and found["J1.1"].data["spokes"] == 0
    board(tmp_path, [*items, track((15, 15), (20, 12), 0.4, "F.Cu", "/P")])
    res = check(tmp_path)
    found = by_rule(res, "starved")["J1.1"]
    assert res.status == "warn" and found.severity == "warning" and "1 track of 0.4 mm" in found.message


def test_the_minimum_of_spokes_is_the_projects(tmp_path):
    items = [zone("F.Cu", 5, 5, 45, 25), smd("J1", 15, 15)]
    board(tmp_path, items)
    assert not by_rule(check(tmp_path), "starved")
    board(tmp_path, items, pro={"board": {"design_settings": {"rules": {"min_resolved_spokes": 5}}}})
    assert by_rule(check(tmp_path), "starved")["J1.1"].data["min_spokes"] == 5


def test_a_through_hole_pad_adds_the_spokes_of_every_layer(tmp_path):
    items = [zone("F.Cu", 5, 5, 45, 25), zone("B.Cu", 5, 5, 45, 25), tht("J1", 15, 15), tht("J2", 35, 15)]
    board(tmp_path, items, case(("J1", 5), ("J2", -5)))
    res = check(tmp_path)
    row = res.data["rows"][0]
    assert res.status == "pass" and row["spokes"] == 8 and row["layers"] == ["B.Cu", "F.Cu"]
    assert row["allowed_amps"] == pytest.approx(2 * FOUR, rel=0.03)


def test_current_passing_through_a_hole_loads_the_spokes_of_each_layer(tmp_path):
    """From a plane on top to a plane below through J3, which no case names: all of it crosses its 4 spokes on either side."""
    solid = "(zone_connect 2)"
    items = [zone("F.Cu", 5, 5, 30, 25), zone("B.Cu", 20, 5, 45, 25), smd("J1", 10, 15, solid),
             smd("J2", 40, 15, solid, side="B"), tht("J3", 25, 15)]
    board(tmp_path, items, case(("J1", 8), ("J2", -8)))
    res = check(tmp_path)
    found = by_rule(res, "capacity")
    assert list(found) == ["J3.1"] and "passing through its hole" in found["J3.1"].message
    assert found["J3.1"].data["amps"] == pytest.approx(8, rel=0.01)
    assert found["J3.1"].data["allowed_amps"] == pytest.approx(FOUR, rel=0.03)


def test_pads_no_case_names_are_said_to_draw_nothing(tmp_path):
    items = [zone("F.Cu", 5, 5, 45, 25), smd("J1", 10, 15), smd("J2", 25, 15), smd("J3", 40, 15)]
    board(tmp_path, items, case(("J1", 2), ("J2", -2)))
    res = check(tmp_path)
    note, = [f for f in res.findings if f.data["rule_id"] == "relief.no_current"]
    assert note.severity == "info" and note.data["components"] == ["J3.1"] and "named by no current case" in note.message
    assert res.status == "pass" and [r["pad"] for r in res.data["rows"]] == ["J1.1", "J2.1"]


@pytest.mark.parametrize("joins,pad,own,found", [
    ("", "", "", 1), ("yes", "", "", 0), ("no", "", "", 0), ("thru_hole_only", "", "", 0),
    ("yes", "(zone_connect 1)", "", 1),             # the pad over the zone
    ("", "", "(zone_connect 2)", 0),                # its footprint over the zone
    ("", "(zone_connect 1)", "(zone_connect 2)", 1),  # and the pad over its footprint
])
def test_who_decides_how_a_pad_joins(tmp_path, joins, pad, own, found):
    path = board(tmp_path, [zone("F.Cu", 5, 5, 45, 25, joins=joins), smd("J1", 15, 15, pad, own=own), smd("J2", 35, 15, "(zone_connect 2)")])
    assert len(reliefs(load(path))[0]) == found


def test_a_snapshot_of_before_does_not_guess_how_pads_join(tmp_path):
    loaded = load(board(tmp_path, [zone("F.Cu", 5, 5, 45, 25), smd("J1", 15, 15)]))
    old = dataclasses.replace(loaded, zones=tuple(dataclasses.replace(z, connect=None) for z in loaded.zones))
    assert reliefs(old) == ([], ["J1.1"])

    from cuprum.schematic import Netlist
    target = tmp_path / "new.cuprum"
    snapshot.save(target, loaded, Netlist({}, {}))
    assert load_board(target).zones[0].connect == "thermal"
    with zipfile.ZipFile(target) as z:                      # as version 1 wrote it: without the new fields
        entries = {n: z.read(n) for n in z.namelist()}
    model = json.loads(entries["model.json"])
    del model["min_spokes"]
    for zone_ in model["zones"]:
        for key in ("connect", "gap", "spoke_width", "outline"):
            del zone_[key]
    entries.update({"model.json": json.dumps(model).encode(), "snapshot.json": b'{"format": 1}'})
    with zipfile.ZipFile(target, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    assert load_board(target).zones[0].connect is None and reliefs(load_board(target))[1] == ["J1.1"]
