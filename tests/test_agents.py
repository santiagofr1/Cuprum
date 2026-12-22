"""AGENTS.md and the `--list` and `--validate` options an agent fills cuprum.toml with (#57)."""
import json
import re
import tomllib

import pytest
from boards_common import REPO, copy_board
from pydantic import TypeAdapter

from cuprum import schema_doc
from cuprum.__main__ import main
from cuprum.model import settings

GUIDE = (REPO / "AGENTS.md").read_text(encoding="utf-8")
BLOCKS = re.findall(r"```toml\n(.*?)```", GUIDE, re.S)
EXAMPLE = re.search(r"<!-- example -->\n```toml\n(.*?)```", GUIDE, re.S).group(1)


def _files(folder):
    """Every file but .kicad_prl, the local settings kicad-cli leaves by any project it reads."""
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and p.suffix != ".kicad_prl"}


def _validate(folder, capsys):
    code = main([str(folder), "--validate"])
    return code, capsys.readouterr().out


def test_key_tables_are_up_to_date():
    assert schema_doc.update(GUIDE) == GUIDE, "run: python -m cuprum.schema_doc AGENTS.md"


def test_every_note_is_of_a_key_of_the_schema():
    for name, notes in schema_doc.WHERE.items():
        cls = getattr(settings, name)
        keys = cls.__annotations__ if name in ("Injection", "Accept") else settings.names(cls)
        assert set(notes) == set(keys), name


@pytest.mark.parametrize("block", BLOCKS)
def test_toml_of_the_guide_fits_the_schema(block):
    TypeAdapter(settings.Settings).validate_python(tomllib.loads(block))


def test_the_example_marks_every_value_as_proposed():
    data = tomllib.loads(EXAMPLE)
    tables = [data["environment"], data["corners"]]
    tables += [t for key in ("nets", "sources", "regulators", "loads", "parts") for t in data[key].values()]
    for table in tables:
        assert set(table["proposed"]) == set(table) - {"proposed"}


def test_the_example_validates_and_writes_nothing(tmp_path, capsys):
    folder = copy_board(tmp_path, "tree", EXAMPLE)
    before = _files(folder)
    code, out = _validate(folder, capsys)
    assert (code, out) == (0, "cuprum.toml: 0 errors\n")
    assert _files(folder) == before


@pytest.mark.slow
def test_the_example_runs(tmp_path, capsys):
    folder = copy_board(tmp_path, "tree", EXAMPLE)
    assert main([str(folder), "--run"]) == 0
    assert "[PASS] Voltage · Voltage budget" in capsys.readouterr().out


def test_list(tmp_path, capsys):
    folder = copy_board(tmp_path, "tree", "not even toml [")      # the list does not depend on the file
    before = _files(folder)
    assert main([str(folder), "--list"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["toml"] == "cuprum.toml" and data["schematic"] and data["layers"] == ["F.Cu", "B.Cu"]
    assert {"pad": "U1.2", "function": "IN"} in data["nets"]["+12V"]["pads"]
    assert data["nets"]["+5V"]["v_max"]["value"] == 5.0 and data["nets"]["+5V"]["v_max"]["why"]
    assert data["parts"]["U1"]["value"] == "MP2307DN" and "datasheet" in data["parts"]["U1"]
    assert data["regulators"]["U2"]["type"] == "linear"
    assert _files(folder) == before


def test_validate_reports_errors_by_path(tmp_path, capsys):
    folder = copy_board(tmp_path, "tree", """
[environment]
airflow = "windy"
[nets."+5V"]
v_max = -1
[nets."/NOPE"]
v_max = 1
[parts.R99]
power = 1
[loads.x]
supply = ["J2.1", "J3.1"]
[run]
jobs = 0
checks = ["no.such"]
[[accept]]
rule = "voltage.low"
[wrong]
""")
    before = _files(folder)          # an older file (no schema) is not migrated
    code, out = _validate(folder, capsys)
    assert code == 1
    for path in ('environment.airflow', 'nets."+5V".v_max', 'nets."/NOPE"', "parts.R99", "parts.R99.power", "loads.x.supply",
                 "loads.x.ground", "loads.x.amps", "run.jobs", "run.checks", "accept[0]", "wrong"):
        assert f"\n  {path}: " in out, path
    assert _files(folder) == before


def test_validate_reports_the_power_tree_and_what_is_not_computed(tmp_path, capsys):
    two = EXAMPLE + '\n[sources.other]\nsupply = ["J2.1"]\nground = ["J2.2"]\nvolts = 5\n'
    code, out = _validate(copy_board(tmp_path, "tree", two), capsys)
    assert code == 1 and "0 errors" in out and "Power tree errors:" in out
    code, out = _validate(copy_board(tmp_path / "empty", "tree", "schema = 1\n"), capsys)
    assert code == 0 and "Not computed:" in out and "current.density: " in out


@pytest.mark.parametrize("toml, message", [("[nets", "(file): "), ("schema = 99\n", "update Cuprum"), (None, "There is no cuprum.toml")])
def test_validate_a_file_that_cannot_be_read(tmp_path, capsys, toml, message):
    folder = copy_board(tmp_path, "tree", toml)
    if toml is None:
        (folder / "cuprum.toml").unlink()
    code, out = _validate(folder, capsys)
    assert code == 1 and message in out


@pytest.mark.parametrize("args", [["--list"], ["--validate"], [".", "--list", "--validate"], [".", "--validate", "--run"]])
def test_options_that_do_not_go_together(args, capsys):
    assert main(args) == 1
    assert "--list and --validate need a project" in capsys.readouterr().err
