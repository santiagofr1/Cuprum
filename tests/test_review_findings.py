"""Defects found reviewing Cuprum on Potencia: missing and understated voltages, the low side of Kelvin sense, voltage
across parts, history identity, kicad-happy false positives, repeated ERC messages, track angles and stackup."""
import io
import subprocess
import tarfile

import pytest

from cuprum.checks import all_checks, history, kicad_happy
from cuprum.checks.parts import volts_across
from phase5_common import BOARDS
from test_phase3 import TOML, copy_project, load_env

REV = "af691a7"  # revision of the boards that was reviewed


@pytest.fixture(scope="module")
def boards(tmp_path_factory):
    tar = subprocess.run(["git", "-C", str(BOARDS), "archive", REV, "Potencia", "Libreria"], capture_output=True)
    if tar.returncode:
        pytest.skip(f"revision {REV} of {BOARDS} not available")
    out = tmp_path_factory.mktemp("reviewed")
    with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as archive:
        archive.extractall(out, filter="data")
    return out

LOW = TOML + """
[nets."/SENSE_P"]
v_max = 3.3

[nets."Net-(C19-Pad1)"]
v_max = 3.3

[nets."Net-(Q1-G)"]
v_max = 3.3

[nets."Net-(C32-Pad2)"]
v_max = 3.3

[nets."Net-(C4-Pad2)"]
v_max = 3.3

[[accept]]
rule = "GP-001"
net = "Net-(Q1-G)"
reason = "the gate is referenced to V_Load"
"""


def run(ctx, check_id):
    check = next(c for c in all_checks() if c.id == check_id)
    return check.run_without(ctx) if ctx.missing(check.needs) else check.run(ctx)


@pytest.fixture(scope="module")
def bare(boards):
    return load_env(copy_project(boards / "bare", toml=None, boards=boards))


@pytest.fixture(scope="module")
def low(boards):
    return load_env(copy_project(boards / "low", toml=LOW, boards=boards))


def test_clearance_does_not_pass_without_the_voltages(bare):
    res = run(bare[2], "voltage.clearance")
    assert res.status != "pass" and "/V_Load" in res.summary


def test_voltages_through_resistors_and_a_warning_when_declared_lower(low):
    ctx = low[2]
    for net, volts in (("/SENSE_P", 60), ("Net-(C19-Pad1)", 60), ("Net-(Q1-G)", 12)):
        assert ctx.v_low(net)["value"] == volts, net
    assert ctx.v_low("/REF25") is None                      # a TL431 clamps it
    res = run(ctx, "voltage.clearance")
    warned = [f.message for f in res.findings if f.severity == "warning"]
    assert any(m.startswith("/SENSE_P is declared at 3.3 V but can reach 60 V") for m in warned)
    assert res.status == "fail" and any("/SENSE_P" in f.message and "Net-(D2-K)" in f.message
                                        for f in res.findings if f.severity == "error")


def test_kelvin_counts_the_low_side(low):
    res = run(low[2], "voltage.kelvin")
    worst = {}
    for r in res.data["rows"]:
        if r["low_mv"] is not None:
            worst[r["shunt"]] = max(worst.get(r["shunt"], 0), abs(r["error_mv"]) / r["drop_mv"])
    assert worst["R41"] > 0.01 and worst["R5"] < 0.005 and res.status == "fail"


def test_voltage_across_parts_that_do_not_move_together(low):
    ctx = low[2]
    for ref in ("D4", "C32", "C4"):
        assert volts_across(ctx, ref)[0] == pytest.approx(12), ref
    assert volts_across(ctx, "D10")[0] > 0
    ctx._nets["/FAN_SW"]["moves_with"] = "+12V"
    try:
        assert volts_across(ctx, "D4")[0] == 0
    finally:
        ctx._nets["/FAN_SW"]["moves_with"] = None


def test_history_knows_a_rule_finding_by_its_nets():
    old = {"message": "GP-001 major gap: 48 % coverage", "where": {}, "data": {"rule_id": "GP-001", "nets": ["N"]}}
    new = {"message": "GP-001 significant gap: 54 % coverage", "where": {}, "data": {"rule_id": "GP-001", "nets": ["N"]}}
    assert history.finding_key("c", old) == history.finding_key("c", new)
    assert history.finding_key("c", old) != history.finding_key("c", {**new, "data": {"rule_id": "GP-001", "nets": ["M"]}})


def test_kicad_happy_filters_and_accepted_findings(low):
    ctx = low[2]
    tl431 = next(r for r, c in ctx.netlist.components.items() if c.value.startswith("TL431"))
    assert kicad_happy.false_positive(ctx, {"rule_id": "RP-001", "nets": ["SDA"]})
    assert not kicad_happy.false_positive(ctx, {"rule_id": "RP-001", "nets": ["Net-(U16-SW)"]})
    assert kicad_happy.false_positive(ctx, {"rule_id": "DC-002", "components": [tl431]})
    assert not kicad_happy.false_positive(ctx, {"rule_id": "DC-002", "components": ["U1"]})
    gate = {"rule_id": "GP-001", "nets": ["Net-(Q1-G)"]}
    assert kicad_happy.accepted_reason(ctx, gate) == "the gate is referenced to V_Load"
    assert kicad_happy.accepted_reason(ctx, {**gate, "nets": ["SDA"]}) is None


def test_accept_entries_survive_a_save(low, tmp_path):
    from cuprum import config
    declared = low[2].declared
    config.save_toml(tmp_path / "cuprum.toml", declared, "Potencia")
    assert config.load_toml(tmp_path / "cuprum.toml").accepted == declared.accepted != []


def test_erc_messages_of_a_multi_unit_symbol_are_grouped(low):
    res = run(low[2], "integrity.erc")
    messages = [(f.message, tuple(f.where.get("refs", []))) for f in res.findings]
    assert len(messages) == len(set(messages))
    assert any("reported 3 times" in m for m, _ in messages)


def test_track_angles_and_stackup(low):
    ctx = low[2]
    angles = run(ctx, "integrity.angles")
    assert angles.status == "warn" and all("x" in f.where for f in angles.findings)
    assert len(angles.findings) == sum(angles.data.values()) and angles.data["overlap"] > 0
    print("\nreviewed revision:", angles.summary)
    stack = run(ctx, "integrity.stackup")
    assert stack.status == "warn" and "no stackup" in stack.findings[0].message


def test_an_understated_voltage_can_be_accepted_with_a_reason(boards):
    entry = '\n[[accept]]\nrule = "voltage.low"\nnet = "/SENSE_P"\nreason = "clamped off board"\n'
    ctx = load_env(copy_project(boards / "accepted", toml=LOW + entry, boards=boards))[2]
    res = run(ctx, "voltage.clearance")
    mine = [f for f in res.findings if "/SENSE_P is declared" in f.message]
    assert [f.severity for f in mine] == ["info"] and mine[0].message.startswith("accepted (clamped off board): ")
    assert not any(f.severity == "error" and "/SENSE_P" in f.message for f in res.findings)     # judged as declared
    assert any(f.severity == "warning" and f.message.startswith("Net-(C19-Pad1) is declared") for f in res.findings)


def test_fab_rules_say_when_the_copper_weight_is_assumed(bare, low):
    assert "copper weight assumed" in run(bare[2], "integrity.fab").summary
    assert "copper weight assumed" not in run(low[2], "integrity.fab").summary          # declared as 70 um
