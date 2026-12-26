"""Mechanics checks (#85): heights against the enclosure and a heatsink area, and copper around mounting holes and screws."""
import json
import struct

import pytest

from boards_common import load_env, run_check
from mini_board import write_mini
from cuprum.checks import mechanics
from cuprum.config_validate import Ctx, validate
from cuprum.ingest.kicad_files import models

HOLE = '''  (footprint "MountingHole:MountingHole_3.2mm" (layer "F.Cu") (at 10 4)
    (property "Reference" "H1" (at 0 -3 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
    (property "Value" "H" (at 0 3 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))
    (pad "" np_thru_hole circle (at 0 0) (size 3 3) (drill 3) (layers "*.Cu" "*.Mask"))
  )
'''
# J1 at (10, 10) and R1 at (30, 10); /A runs at y = 8 and GND at y = 12; H1 is at (10, 4), 3.5 mm from the edge of /A's track
# (the pad J1.1 of /A is 1.5 mm square at (10, 8): its top edge is at y = 7.25, 3.25 mm from the centre of the hole)


@pytest.fixture
def env(tmp_path):
    pro = write_mini(tmp_path / "mini")
    board = pro.with_suffix(".kicad_pcb")
    board.write_text(board.read_text().rstrip().removesuffix(")") + HOLE + ")\n")

    def run(cid, toml):
        (pro.parent / "cuprum.toml").write_text(toml)
        return run_check(load_env(pro.parent)[2], cid)
    return run


def messages(res, severity):
    return [f.message for f in res.findings if f.severity == severity]


def test_heights_without_zones_are_not_a_pass(env):
    assert env("mechanics.height", "").status == "skipped"
    assert env("mechanics.heatsink", "").status == "skipped"


def test_tall_part_in_a_zone_and_unknown_height(env):
    zone = '[enclosure.lid]\nside = "front"\nmax_height_mm = 5\narea = [5, 0, 20, 20]\n'
    res = env("mechanics.height", zone + "[parts.J1]\nheight_mm = 8\n")
    assert res.status == "fail" and messages(res, "error")[0].startswith("J1 is 8 mm tall")
    res = env("mechanics.height", zone + '[parts.J1]\nheight_mm = 5\nproposed = ["height_mm"]\n')
    assert res.status == "pass" and res.data["rows"][0]["height_mm"] == 5
    res = env("mechanics.height", zone)                       # J1 has no field, no height and no model
    assert res.status == "warn" and res.data["unknown"] == ["J1"] and "J1" in messages(res, "warning")[0]
    res = env("mechanics.height", zone.replace('"front"', '"back"'))     # nothing on the back
    assert res.status == "pass" and not res.data["rows"]


def test_heatsink_area_leaves_out_the_parts_mounted_on_it(env):
    sink = '[heatsinks.fin]\narea = [0, 0, 40, 20]\nclear_height_mm = 2\n[parts.J1]\nheight_mm = 10\n'
    res = env("mechanics.heatsink", sink + "[parts.R1]\nheight_mm = 3\n")
    assert res.status == "fail" and {f.where["refs"][0] for f in res.findings if f.severity == "error"} == {"J1", "R1"}
    res = env("mechanics.heatsink", sink + 'heatsink = true\nsink = "fin"\n[parts.R1]\nheight_mm = 1\n')
    assert res.status == "pass" and [r["ref"] for r in res.data["rows"]] == ["R1"]
    res = env("mechanics.heatsink", '[heatsinks.fin]\narea = [0, 0, 40, 20]\n')
    assert res.status == "warn" and "not declared" in messages(res, "warning")[0]


def test_field_heights():
    assert mechanics.field_height({"Cuprum_Height": " 4,5 mm"}) == (4.5, None)
    assert mechanics.field_height({"Cuprum_Height": "12"}) == (12.0, None)
    assert mechanics.field_height({"Cuprum_Height": "0.5in"}) == (None, "0.5in")
    assert mechanics.field_height({}) == (None, None)


def test_screw_head_against_copper_by_voltage(env):
    nets = '[nets."/A"]\nv_max = 60\n'
    res = env("mechanics.screws", nets)
    assert res.status == "warn" and "screw head of H1 is not declared" in messages(res, "warning")[0]
    # a 6.4 mm head leaves 3.25 - 3.2 = 0.05 mm to the pad of /A: 60 V needs 0.64 mm (B2)
    res = env("mechanics.screws", nets + "[mounting]\nhead_mm = 6.4\n")
    row = next(r for r in res.data["rows"] if r["net"] == "/A")
    assert res.status == "fail" and row["required_mm"] == 0.64 and row["distance_mm"] == pytest.approx(0.05, abs=1e-3)
    assert not any(r["net"] == "GND" for r in res.data["rows"])           # at the potential of the screws
    assert env("mechanics.screws", nets + "[mounting]\nhead_mm = 5\n").status == "pass"
    assert env("mechanics.screws", nets + "[mounting]\nhead_mm = 6.4\n[holes.H1]\nhead_mm = 0\n").status == "pass"
    res = env("mechanics.screws", nets + "[mounting]\nhead_mm = 6.4\nchassis_v = 60\n")    # now GND is what differs
    assert {r["net"] for r in res.data["rows"]} == {"/A", "GND"}          # /A can fall to 0 V, GND stays there


def glb(tmp_path, doc):
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    path = tmp_path / "a.glb"
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(body)) + struct.pack("<I4s", len(body), b"JSON") + body)
    return path


def test_heights_are_read_from_the_bounds_of_the_3d_export(tmp_path):
    def box(low, high):
        return {"min": [0, low, 0], "max": [1, high, 1]}
    doc = {"scene": 0, "scenes": [{"nodes": [0]}],
           "accessors": [box(0, 0.0016), box(-0.001, 0.005), box(0, 0.003)],
           "meshes": [{"name": "x_PCB", "primitives": [{"attributes": {"POSITION": 0}}]},
                      {"primitives": [{"attributes": {"POSITION": 1}}]}, {"primitives": [{"attributes": {"POSITION": 2}}]}],
           "nodes": [{"children": [1, 3, 5]},
                     {"name": "U1", "translation": [0, 0.0016, 0], "children": [2]}, {"name": "=>1", "mesh": 1},
                     # turned over on the back
                     {"name": "U2", "rotation": [1, 0, 0, 0], "children": [4]}, {"name": "=>2", "mesh": 2},
                     {"name": "=>3", "mesh": 0}]}
    assert models.heights(glb(tmp_path, doc), {"U1": "F", "U2": "B", "U3": "F"}) == {"U1": 5.0, "U2": 3.0}
    assert models.failed("Could not add 3D model for J1.\nFile not found: x\n") == {"J1"}


def test_validation_of_the_new_tables():
    ctx = Ctx([], ["F.Cu", "B.Cu"], lambda p: None, None)
    bad = {"enclosure": {"lid": {"side": "top"}}, "mounting": {"head_mm": -1}, "holes": {"H1": {"x": 1}},
           "heatsinks": {"fin": {"area": [0, 0, 1]}}}
    _declared, errors = validate(bad, ctx)
    assert {e["path"] for e in errors} == {"enclosure.lid.side", "enclosure.lid.max_height_mm", "mounting.head_mm", "holes.H1.x",
                                           "heatsinks.fin.area"}


def test_screw_head_above_3050_m_takes_b3(env):
    """60 V: 0.64 mm by B2, 1.5 mm by B3 (#164)."""
    text = '[nets."/A"]\nv_max = 60\n[mounting]\nhead_mm = 6.4\n[insulation]\naltitude_m = 4000\n'
    res = env("mechanics.screws", text)
    assert next(r for r in res.data["rows"] if r["net"] == "/A")["required_mm"] == 1.5
