"""Creepage and clearance (IEC 60664-1): the table lookups and their rules, the paths over shapes drawn by hand and what
the check does when it cannot evaluate. The boards with hand computed numbers are in test_boards.py."""
import math
import sys
from pathlib import Path

import pytest
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parent / "boards"))

from boards_common import BOARDS, copy_board, load_env, run_check  # noqa: E402
from cuprum import config, iec60664 as T, surface_path as S  # noqa: E402
from cuprum.settings_patch import merge  # noqa: E402

BOARD = box(0, 0, 40, 30)


# ---------------------------------------------------------------------------------------------- tables
def test_tables_are_whole():
    assert all(len(row) == len(T.RMS_V) for row in T.CREEPAGE.values())
    assert all(len(row) == len(T.KV) for row in (*T.IMPULSE.values(), T.PEAK))
    for row in (*T.CREEPAGE.values(), *T.IMPULSE.values(), T.PEAK):
        assert list(row) == sorted(row)


@pytest.mark.parametrize("volts, pd, group, mm", [
    (250, 2, "IIIa", 2.5), (250, 2, "IIIb", 2.5), (250, 2, "I", 1.25), (250, 2, "II", 1.8), (250, 1, None, 0.56),
    (400, 3, "IIIa", 6.3), (1000, 3, "I", 12.5),
    (225, 2, "IIIa", 2.25),             # half way between the 200 V and 250 V rows
    (3, 2, "IIIa", 0.4),                # below the first row
])
def test_creepage_lookup(volts, pd, group, mm):
    assert T.creepage_mm(volts, pd, group)[0] == pytest.approx(mm)


@pytest.mark.parametrize("volts, pd, group", [(1001, 2, "IIIa"), (100, 4, "I"), (100, 2, None), (100, 2, "III")])
def test_creepage_not_implemented(volts, pd, group):
    with pytest.raises(T.NotImplementedRange):
        T.creepage_mm(volts, pd, group)


def test_creepage_rules():
    mm, steps = T.required_creepage_mm("reinforced", 2, "IIIa", 250)
    assert mm == 5 and "x 2 for reinforced" in steps
    assert T.required_creepage_mm("functional", 2, "IIIa", 250)[0] == T.required_creepage_mm("basic", 2, "IIIa", 250)[0] == 2.5
    mm, steps = T.required_creepage_mm("basic", 1, "I", 50, clearance=1.5)
    assert mm == 1.5 and "raised to the required clearance" in steps


@pytest.mark.parametrize("kind, volts, mains, mm", [
    ("basic", 230, 230, 2.5),             # IEC 60664-1 Table F.4: 230 V -> the 250 V row (#160)
    ("reinforced", 230, 230, 5.0),
    ("basic", 12, 230, 2.5),              # fed from the mains: never below the rationalized voltage of the mains
    ("basic", 415, 230, 4.15),            # above the rationalized 400 V: the working voltage
    ("basic", 325, 230, 3.2 + 0.8 * 5 / 80),
    ("functional", 230, 230, 2.3),        # functional insulation: the working voltage
    ("basic", 230, None, 2.3),            # not on the mains
])
def test_rationalized_mains_voltage(kind, volts, mains, mm):
    got, steps = T.required_creepage_mm(kind, 2, "IIIa", volts, mains_v=mains)
    assert got == pytest.approx(mm)


def test_rationalized_mains_voltage_in_the_check(tmp_path):
    res = check(tmp_path, toml(working_v_rms="working_v_rms = 230"))
    assert res.data["rows"][0]["required_creepage_mm"] == pytest.approx(5)
    assert any("rationalized to 250 V" in f.message for f in res.findings)


def test_material_iiib_above_630_v_warns(tmp_path):
    text = toml(material_group='material_group = "IIIb"', pollution_degree="pollution_degree = 3",
                working_v_rms="working_v_rms = 700", working_v_peak="working_v_peak = 990")
    res = check(tmp_path, text)
    assert res.status != "pass"
    assert any(f.data["rule_id"] == "insulation.material" and f.severity == "warning" for f in res.findings)


@pytest.mark.parametrize("kind, pd, altitude, impulse, peak, mm", [
    ("basic", 2, 2000, 2500, 354, 1.5),
    ("reinforced", 2, 2000, 2500, 354, 3.0),            # 4000 V, the next preferred value
    ("basic", 2, 2000, 3500, 354, 2.5),                 # between 3 kV (2.0) and 4 kV (3.0)
    ("reinforced", 2, 2000, 1000, 100, 0.6),            # not a preferred value: 1600 V, between 1.5 (0.5) and 2.0 kV (1.0)
    ("basic", 2, 2000, 330, 50, 0.2),                   # the smallest of pollution degree 2
    ("basic", 3, 2000, 330, 50, 0.8),                   # and of 3
    ("basic", 2, 2000, 330, 2000, 1.27),                # the peak voltage asks more than the impulse
    ("basic", 2, 3000, 2500, 354, 1.5 * 1.14),
    ("basic", 2, 2001, 2500, 354, 1.5 * 1.14),          # no interpolation between altitudes
])
def test_clearance(kind, pd, altitude, impulse, peak, mm):
    assert T.clearance_mm(kind, pd, altitude, impulse, peak)[0] == pytest.approx(mm, abs=1e-6)


@pytest.mark.parametrize("kind, mains, impulse, mm, governs", [
    ("basic", 230, 1500, 1.27 + (2.022325 - 2.0) * 1.06, "temporary"),       # 1430 V r.m.s., between the 2.0 and 2.5 kV rows
    ("basic", 120, 1500, 0.76 + (1.866762 - 1.5) * 1.02, "temporary"),     # 1320 V r.m.s.
    ("basic", 230, 2500, 1.5, "impulse"),
    ("reinforced", 230, 1500, 2.4 + (3.23572 - 3.0) * 1.4, "temporary"),     # 160 %, not twice
    ("reinforced", 230, 2500, 3.0, "impulse"),
    ("functional", 230, 1500, 0.5, "impulse"),
    ("basic", None, 1500, 0.5, "impulse"),                                   # not on the mains
])
def test_temporary_overvoltage(kind, mains, impulse, mm, governs):
    got, steps = T.clearance_mm(kind, 2, 2000, impulse, 325, mains)
    assert got == pytest.approx(mm, abs=2e-3) and governs in steps[0]


def test_temporary_overvoltage_in_the_check(tmp_path):
    base = toml(overvoltage_category='overvoltage_category = "I"')
    res = check(tmp_path, base)
    assert any("governed by the temporary overvoltage" in f.message for f in res.findings)
    on = res.data["rows"][0]["required_clearance_mm"]
    res = check(tmp_path, base.replace("[barriers.mains]", "[barriers.mains]\noff_mains = true"))
    assert res.data["rows"][0]["required_clearance_mm"] < on


def test_other_lookups():
    assert T.mains_impulse_v(230, "II")[0] == 2500 and T.mains_impulse_v(150, "III")[0] == 2500
    assert T.mains_impulse_v(151, "III")[0] == 4000
    assert T.reinforced_impulse_v(6000)[0] == 8000
    for call in (lambda: T.reinforced_impulse_v(12000), lambda: T.altitude_factor(20001), lambda: T.mains_impulse_v(1200, "I")):
        with pytest.raises(T.NotImplementedRange):
            call()
    assert [T.groove_mm(pd) for pd in (1, 2, 3)] == [0.25, 1.0, 1.5]
    assert T.groove_mm(2, 1.5) == 0.5 and T.groove_mm(2, 3.0) == 1.0


# ---------------------------------------------------------------------------------------------- paths
def path(a, b, outline=BOARD, groove=1.0, floating=None, holes=(), barrels=(), limit=60.0, thickness=1.6):
    a, b = (x if isinstance(x, dict) else {"F": x} for x in (a, b))
    air = S.air_of(outline, holes)
    wall = None if groove is None else S.blocking(air, groove)
    return S.shortest(a, b, floating or {}, air, wall, thickness, limit, barrels)


A, B = box(10, 10, 12, 20), box(16, 10, 18, 20)          # 4 mm apart


def slotted(width, y0=8, y1=22):
    return BOARD.difference(box(14 - width / 2, y0, 14 + width / 2, y1))


def test_straight():
    found = path(A, B)
    assert found.length == pytest.approx(4) and len(found.hops) == 1 and not found.floating
    assert found.middle[0] == pytest.approx(14)
    assert path(A, B, limit=3.9) is None


def test_slot():
    around = 2 * math.hypot(14 - 0.6 - 12, 2) + 1.2
    assert path(A, B, slotted(1.2)).length == pytest.approx(around, abs=1e-3)
    assert path(A, B, slotted(1.0)).length == pytest.approx(2 * math.hypot(1.5, 2) + 1, abs=1e-3)      # as wide as the groove
    assert path(A, B, slotted(0.8)).length == pytest.approx(4)                                          # narrower: bridged
    assert path(A, B, slotted(1.2), groove=None).length == pytest.approx(4)                             # through the air


def test_slot_that_hides_the_closest_points():
    """The slot stops short of the far end of two long pieces of copper: the path goes straight there."""
    found = path(box(10, 5, 11, 25), box(16, 5, 17, 25), BOARD.difference(box(13, 2, 14.5, 20)))
    assert found.length == pytest.approx(5)
    found = path(box(10, 5, 11, 25), box(16, 5, 17, 25), BOARD.difference(box(13, 8, 14.5, 28)))
    assert found.length == pytest.approx(5)


def test_notch_from_the_edge():
    outline = BOARD.difference(box(13, -1, 15, 22))
    assert path(A, B, outline).length == pytest.approx(math.hypot(1, 2) + 2 + math.hypot(1, 2), abs=1e-3)


def test_floating_copper_adds_nothing():
    between = {"F": [(box(13, 12, 14.5, 14), "/X")]}
    found = path(A, B, floating=between)
    assert found.length == pytest.approx(2.5) and found.floating == {"/X"}
    found = path(A, B, slotted(1.2), floating={"F": [(box(12.4, 7, 13, 9), "/X")]})       # beside the end of a slot
    assert found.floating == {"/X"} and found.length < 2 * math.hypot(1.4, 2) + 1.2


def test_over_the_edge_to_the_other_face():
    a, b = {"F": box(2, 10, 5, 13)}, {"B": box(2, 10, 5, 13)}
    for groove in (1.0, None):
        found = path(a, b, groove=groove)
        assert found.length == pytest.approx(2 + 1.6 + 2, abs=1e-3)
        assert {face for _p, _q, face in found.hops} == {"F", "B"}
    # a slot nearer than the edge: down its wall
    a, b = {"F": box(10, 10, 12, 20)}, {"B": box(10, 10, 12, 20)}
    assert path(a, b, BOARD.difference(box(13, 8, 15, 22))).length == pytest.approx(1 + 1.6 + 1, abs=1e-3)


def test_floating_barrel_joins_the_faces():
    a, b = {"F": box(10, 10, 12, 12)}, {"B": box(20, 10, 22, 12)}
    floating = {face: [(box(14, 10, 18, 12), "/X")] for face in ("F", "B")}
    found = path(a, b, floating=floating, barrels=[(16, 11)])
    assert found.length == pytest.approx(2 + 2, abs=1e-3)


def test_non_plated_hole():
    hole = box(13, 11, 15, 19)
    assert path(box(10, 14, 12, 16), box(16, 14, 18, 16), holes=[hole]).length > 6


# ---------------------------------------------------------------------------------------------- the check
def toml(**changes):
    """The settings of the creepage board with some lines replaced or removed."""
    text = (BOARDS / "creepage" / "cuprum.toml").read_text()
    for key, line in changes.items():
        old = next(x for x in text.splitlines() if x.startswith(f"{key} ="))
        text = text.replace(old + "\n", "" if line is None else line + "\n")
    return text


def check(tmp_path, text):
    folder = tmp_path / str(len(list(tmp_path.iterdir())))
    return run_check(load_env(copy_board(folder, "creepage", text))[2], "voltage.creepage")


def test_no_barrier_is_nothing_to_do(tmp_path):
    res = check(tmp_path, "schema = 1\n")
    assert res.status == "info" and "nothing to check" in res.summary and not res.findings


@pytest.mark.parametrize("missing, distance", [("pollution_degree", "clearance"), ("material_group", "creepage"),
                                               ("altitude_m", "clearance"), ("mains_v", "clearance")])
def test_missing_settings_give_no_pass(tmp_path, missing, distance):
    res = check(tmp_path, toml(**{missing: None}))
    assert res.status != "pass" and res.data["rows"][0][f"{distance}_mm"] is None
    assert any(missing in f.message and "not evaluated" in f.message for f in res.findings)


def test_working_voltages_from_the_nets(tmp_path):
    bare = toml(working_v_rms=None, working_v_peak=None)
    res = check(tmp_path, bare)
    assert res.status == "warn" and res.data["rows"][0]["creepage_mm"] is None
    res = check(tmp_path, bare + '\n[nets."/L"]\nv_max = 250\n\n[nets."/SELV"]\nv_max = 12\n')
    row = res.data["rows"][0]
    assert (row["rms_v"], row["peak_v"]) == (250, 250)         # from 250 V down to the 0 V /SELV can fall to
    creep = next(f for f in res.findings if f.data["rule_id"] == "insulation.creepage")
    assert any("difference of the net voltages" in p["what"] and p["source"] == "inferred" for p in creep.provenance)


def test_out_of_the_tables_gives_no_pass(tmp_path):
    res = check(tmp_path, toml(working_v_rms="working_v_rms = 1200", working_v_peak="working_v_peak = 1700"))
    assert res.status == "warn" and any("not implemented" in f.message for f in res.findings)


def test_solid_insulation_is_not_passed(tmp_path):
    """Copper of one side under copper of the other: only board material between them."""
    from cuprum.model.board import Drawing
    from dataclasses import replace
    ctx = load_env(copy_board(tmp_path, "creepage"))[2]
    board = ctx.raw.board
    under = Drawing("/L", "B.Cu", box(20, 14, 22, 16))
    ctx.raw.board = replace(board, drawings=(*board.drawings, under))
    res = run_check(ctx, "voltage.creepage")
    assert any(f.data["rule_id"] == "insulation.solid" and f.severity == "warning" for f in res.findings)


def test_open_outline_gives_no_pass(tmp_path):
    """The reader took the rectangle around the board: its slots may be lost."""
    from dataclasses import replace
    ctx = load_env(copy_board(tmp_path, "creepage_ok"))[2]
    assert ctx.raw.board.outline_closed
    ctx.raw.board = replace(ctx.raw.board, outline_closed=False)
    res = run_check(ctx, "voltage.creepage")
    assert res.status == "warn" and any(f.data["rule_id"] == "insulation.outline" and "does not close" in f.message
                                        for f in res.findings)


# ---------------------------------------------------------------------------------------------- the settings
def test_validation():
    ctx = config.Ctx(["/L", "/N", "SELV"], ["F.Cu", "B.Cu"], lambda pad: None, lambda *a: False)
    good = {"insulation": {"pollution_degree": 2, "material_group": "IIIa"},
            "barriers": {"m": {"a": ["/L", "/N"], "b": ["SELV"], "insulation": "basic"}}}
    declared, errors = config.validate(good, ctx)
    assert not errors and declared.barriers["m"].a == ["/L", "/N"] and declared.to_dict()["barriers"] == good["barriers"]
    low = {"barriers": {"m": dict(good["barriers"]["m"], working_v_rms=250, working_v_peak=200)}}
    assert [e["path"] for e in config.validate(low, ctx)[1]] == ["barriers.m.working_v_peak"]
    bad = {"insulation": {"pollution_degree": 4}, "barriers": {"m": {"a": ["/L"], "b": ["/L", "/Z"]}}}
    _, errors = config.validate(bad, ctx)
    assert {e["path"] for e in errors} == {"insulation.pollution_degree", "barriers.m.b", "barriers.m.insulation"}


def test_patch():
    body, errors = merge({}, {"insulation": {"altitude_m": 2000},
                              "barriers": {"m": {"a": ["/L"], "b": ["G"], "insulation": "basic"}}}, proposed=True)
    assert not errors and body["insulation"]["proposed"] == ["altitude_m"]
    assert body["barriers"]["m"]["proposed"] == ["a", "b", "insulation"]
