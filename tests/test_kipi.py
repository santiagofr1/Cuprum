"""`--import-kipi`: a KiPI setup into cuprum.toml (#58). The setups here are written for the test board `tree`."""
import json
import tomllib

import pytest
import yaml
from boards_common import copy_board, load_env

from cuprum.__main__ import main


def pins(ref, net, *numbers):
    return {"ref": ref, "net": net, "pins": list(numbers)}


def setup_of_tree():
    """The hand declared tree of the board, as KiPI would hold it."""
    return {
        "format_version": 2,
        "nets": ["+12V", "+5V", "+3V3", "GND", "/SW"],
        "vrms": [
            {"name": "input", "kind": "source", "voltage": 12.0, "efficiency": 0.9, "quiescent_a": 0.0, "output": pins("J1", "+12V", "1"),
             "ground": pins("J1", "GND", "2"), "bandwidth_khz": 50.0},
            {"name": "U1 5V buck", "kind": "smps", "voltage": 5.0, "efficiency": 0.9, "output": pins("L1", "+5V", "2"),
             "input": pins("U1", "+12V"), "ground": pins("U1", "GND")},
            {"name": "U2 3V3", "kind": "ldo", "voltage": 3.3, "quiescent_a": 0.005, "output": pins("U2", "+3V3"),
             "input": pins("U2", "+5V"), "ground": pins("U2", "GND")},
        ],
        "loads": [
            {"name": "logic5", "supply": pins("J2", "+5V", "1"), "ground": pins("J2", "GND", "2"), "current": 0.5},
            {"name": "logic3", "supply": pins("J3", "+3V3", "1"), "ground": pins("J3", "GND", "2"), "current": 0.3},
        ],
    }


# the copper of the board is not in its stackup and no KiPI setup says it: the hand declared file has the same
BASE = 'schema = 1\n\n[environment]\ncopper_um = { "F.Cu" = 70, "B.Cu" = 70 }\n'


def run_import(tmp_path, capsys, setup, toml=BASE):
    folder = tmp_path / "boards" / "tree"
    if not folder.exists():
        folder = copy_board(tmp_path, "tree", toml)
    source = folder / "tree.kipi-setup.yml"
    source.write_text(setup if isinstance(setup, str) else yaml.safe_dump(setup, sort_keys=False))
    code = main([str(folder), "--import-kipi", str(source)])
    out = capsys.readouterr()
    return folder, code, out.out + out.err


def read(folder):
    return tomllib.loads((folder / "cuprum.toml").read_text())


def cases(folder):
    return {c.name: {i.label: i.amps for i in c.injections} for c in load_env(folder)[2].cases()}


def test_the_currents_are_those_of_the_hand_declared_tree(tmp_path, capsys):
    hand = cases(copy_board(tmp_path / "hand", "tree"))
    folder, code, out = run_import(tmp_path, capsys, setup_of_tree())
    assert code == 0, out
    got = cases(folder)
    assert got.keys() == hand.keys()
    for name in hand:
        # the hand tree takes the 5 V of the buck from its feedback divider, 0.3 % off the round figure KiPI holds
        assert got[name] == pytest.approx(hand[name], rel=5e-3), name
    data = read(folder)
    assert set(data["regulators"]) == {"U1", "U2"} and data["regulators"]["U1"]["input"] == ["U1.2"]
    assert data["nets"]["+5V"]["kind"] == "power" and data["nets"]["GND"]["kind"] == "ground"
    for group in ("sources", "regulators", "loads", "nets"):
        for table in data[group].values():
            assert set(table["proposed"]) == set(table) - {"proposed"}
    assert 'amps = 0.5 # from KiPI' in (folder / "cuprum.toml").read_text()
    assert "in KiPI's scope but used by nothing imported: /SW" in out


def statuses(capsys, folder):
    main([str(folder), "--run", "--only", "current,voltage"])
    return [line.split(" \u2014 ")[0] for line in capsys.readouterr().out.splitlines() if line.startswith("[")]


@pytest.mark.slow
def test_the_imported_tree_runs_like_the_hand_declared_one(tmp_path, capsys):
    hand = statuses(capsys, copy_board(tmp_path / "hand", "tree"))
    folder, code, out = run_import(tmp_path, capsys, setup_of_tree())
    assert code == 0, out
    assert statuses(capsys, folder) == hand
    assert "[PASS] Current \u00b7 Power tree" in hand


def test_a_second_import_changes_nothing(tmp_path, capsys):
    folder, _code, _out = run_import(tmp_path, capsys, setup_of_tree())
    first = (folder / "cuprum.toml").read_bytes()
    _folder, code, out = run_import(tmp_path, capsys, setup_of_tree())
    assert code == 0 and (folder / "cuprum.toml").read_bytes() == first
    assert "0 values imported" in out and "Kept as declared" not in out


MINE = """# my board
schema = 1

# measured on the bench
[loads.logic5]
amps = 0.7    # not what the datasheet says

[loads.fan]
supply = ["J3.1"]
ground = ["J3.2"]
amps = 0.1

[environment]
ambient_c = 40
"""


def test_what_is_declared_is_kept(tmp_path, capsys):
    setup = setup_of_tree() | {"thermal": {"enabled": True, "ambient_c": 25.0, "airflow_m_s": 2.0}}
    folder, code, out = run_import(tmp_path, capsys, setup, MINE)
    assert code == 0, out
    text = (folder / "cuprum.toml").read_text()
    assert text.startswith("# my board\n") and "# measured on the bench\n[loads.logic5]\namps = 0.7    # not what" in text
    assert text.index("[loads.logic5]") < text.index("[loads.fan]") < text.index("[environment]")
    data = read(folder)
    assert data["loads"]["logic5"]["amps"] == 0.7 and "amps" not in data["loads"]["logic5"]["proposed"]
    assert data["loads"]["logic5"]["supply"] == ["J2.1"] and data["loads"]["fan"] == tomllib.loads(MINE)["loads"]["fan"]
    assert data["environment"] == {"ambient_c": 40, "airflow": "forced", "air_speed_ms": 2.0,
                                   "proposed": ["airflow", "air_speed_ms"]}
    assert "[loads.logic5] amps: kept 0.7, KiPI says 0.5" in out and "[environment] ambient_c: kept 40" in out
    assert "logic3" not in data["loads"] and "[loads.fan] of cuprum.toml already takes pads of its supply" in out


def test_tolerances_links_and_groups(tmp_path, capsys):
    setup = setup_of_tree()
    five, three = setup["loads"]
    five |= {"tol_min": -0.25, "tol_max": 0.25, "tol_pct": False, "tol_dv": True, "dc_tol_min": -1}
    three |= {"tol_min": 3.0, "tol_max": 3.5, "tol_pct": False, "tol_dv": False}
    setup["loads"].append({"name": "banks", "supply": pins("J3", "+3V3"), "ground": pins("J3", "GND"), "current": 9,
                           "groups": [{"name": "a", "pins": ["1"], "current": "1e-3"}]})
    setup["vrms"][2] |= {"acc_min": -1.0, "acc_max": 1.0, "sense": pins("J3", "+3V3", "1"), "dropout_v": 0.2}
    setup["links"] = [{"name": "bead", "side_a": pins("L1", "/SW", "1"), "side_b": pins("L1", "+5V", "2"), "resistance": 0.02,
                       "esl_h": 1e-9}]
    folder, _code, out = run_import(tmp_path, capsys, setup)
    data = read(folder)
    assert data["loads"]["logic5"]["tolerance_pct"] == 5.0
    assert data["loads"]["logic3"]["v_min"] == 3.0 and "tolerance_pct" not in data["loads"]["logic3"]
    assert data["loads"]["banks a"]["amps"] == 0.001 and data["loads"]["banks a"]["supply"] == ["J3.1"]
    assert data["regulators"]["U2"]["accuracy_pct"] == 1.0 and data["regulators"]["U2"]["sense"] == ["J3.1"]
    assert data["links"]["L1"]["a"] == ["L1.1"] and data["links"]["L1"]["ohms"] == 0.02
    for text in ("load logic5: dc_tol_min = -1", "load logic3: upper end", "VRM U2 3V3: dropout_v = 0.2", "link bead: esl_h"):
        assert text in out, text


def test_what_cannot_be_translated_is_reported(tmp_path, capsys):
    setup = {
        "vrms": [{"name": "neg", "voltage": -5, "output": pins("J1", "+12V", "1")},
                 {"name": "nowhere", "voltage": 5, "output": pins("J9", "+5V", "1")},
                 {"name": "bare", "voltage": 12, "output": pins("J1", "+12V", "1"), "colour": "red"}],
        "loads": [{"name": "back", "supply": pins("J2", "+5V"), "current": 1, "sources": True},
                  {"name": "wrong", "supply": pins("J2", "+5V", "7"), "current": 1}, "nonsense"],
        "links": [{"name": "choke", "side_a": pins("U1", "+12V"), "side_b": pins("L1", "+5V"), "resistance": 1}],
        "caps": [{"name": "c"}], "probes": [{"name": "p"}], "excluded_nets": ["+3V3"], "mystery": 1,
        "settings": {"max_edge_mm": 0.5},
    }
    folder, code, out = run_import(tmp_path, capsys, setup)
    for text in ("VRM neg: voltage -5", "J9 has no pad 1 on net +5V", "VRM bare: unknown key 'colour'", "load back: it feeds",
                 "J2 has no pad 7", "load #3", "link choke: its two sides", "caps: 1 not imported", "probes: 1",
                 "excluded_nets", "mystery: unknown section", "settings: KiPI's solver"):
        assert text in out, text
    assert code == 1 and "sources.bare.ground: Required" in out           # the source is written, --validate says what it lacks
    assert set(read(folder)["sources"]) == {"bare"} and "loads" not in read(folder)


@pytest.mark.parametrize("content, message", [
    ("!!python/object/apply:os.system ['true']", "could not read"),
    ("format_version: 3\nvrms: []", "reads up to 2"),
    ("just: this", "not a KiPI setup"),
])
def test_a_file_that_cannot_be_used_writes_nothing(tmp_path, capsys, content, message):
    folder, code, out = run_import(tmp_path, capsys, content)
    assert code == 1 and message in out
    assert (folder / "cuprum.toml").read_text() == BASE


def test_a_setup_saved_as_json_and_a_new_file(tmp_path, capsys):
    folder = copy_board(tmp_path, "tree")
    (folder / "cuprum.toml").unlink()
    _folder, code, out = run_import(tmp_path, capsys, json.dumps(setup_of_tree()))
    assert code == 0, out
    assert (folder / "cuprum.toml").read_text().startswith("# Cuprum settings for tree.")
