"""The command line (cuprum/cli.py): the subcommands, their exit codes, the formats and the old forms (#71)."""
import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from boards_common import REPO, copy_board
from cuprum import export
from cuprum.__main__ import main
from cuprum.checks import Check, Result

SCRIPT = REPO / "cuprum.sh"


@pytest.fixture
def two_checks(monkeypatch):
    """Instead of the real checks: one that warns and one that fails, which also writes to stdout."""
    def noisy(ctx):
        print("noise from python")
        os.write(1, b"noise from a program\n")
        return Result("fail", "broken")
    checks = [Check("assembly.warn", "Assembly", "Warns", [], lambda ctx: Result("warn", "hm")),
              Check("assembly.bad", "Assembly", "Bad", [], noisy)]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.session"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: checks)


@pytest.fixture
def board(tmp_path):
    return str(copy_board(tmp_path, "strip"))


def test_exit_codes_follow_fail_on(two_checks, board, capfd):
    warn = ["run", board, "--only", "assembly.warn"]
    assert main(warn) == 0
    assert main(warn + ["--fail-on", "warn"]) == 1
    assert main(["run", board, "--fail-on", "fail"]) == 1
    out = capfd.readouterr().out
    assert "[WARN] Assembly · Warns — hm" in out and "Results: " in out and "noise" not in out


@pytest.mark.parametrize("fmt", ["json", "sarif", "junit"])
def test_a_machine_format_is_alone_on_stdout(two_checks, board, capfd, fmt):
    capfd.readouterr()
    assert main(["run", board, "--format", fmt]) == 1
    out, err = capfd.readouterr()
    assert "noise from python" in err and "noise from a program" in err and "Results: " in err
    if fmt == "junit":
        assert ET.fromstring(out.encode()).find("testsuite").get("failures") == "1"
    else:
        doc = json.loads(out)
        assert doc["version"] == "2.1.0" if fmt == "sarif" else doc["checks"][1]["status"] == "fail"


def test_output_goes_to_a_file(two_checks, board, tmp_path, capfd):
    target = tmp_path / "run.sarif"
    capfd.readouterr()
    assert main(["run", board, "--format", "sarif", "-o", str(target)]) == 1
    assert capfd.readouterr().out == "" and json.loads(target.read_text())["version"] == "2.1.0"
    assert main(["run", board, "--output", str(tmp_path / "no" / "x")]) == 2
    assert "cannot write" in capfd.readouterr().err


def test_the_old_form_keeps_its_exit_codes(two_checks, board, capfd):
    assert main([board, "--run", "--only", "assembly.warn"]) == 0
    assert main([board, "--run"]) == 1
    assert main(["/nonexistent", "--run"]) == 1
    assert main(["run", "/nonexistent"]) == 2


@pytest.mark.parametrize("args", [["run"], ["run", ".", "--format", "pdf"], ["run", ".", "--jobs", "0"],
                                  ["run", ".", "--mode", "slow"], ["snapshot", "."], ["resistance", ".", "J1.1"], ["list"]])
def test_wrong_usage_is_2(args, capsys):
    assert main(args) == 2
    assert capsys.readouterr().err


def test_what_cannot_be_done_is_2(board, tmp_path, capsys):
    for args, message in ((["run", board, "--only", "bogus"], "unknown check or group"),
                          (["snapshot", board, "-o", str(tmp_path / "x.zip")], "ends in .cuprum"),
                          (["report", board], "run the checks first"),
                          (["resistance", board, "J1.1", "J9.1"], "Cuprum: "),
                          (["validate", str(tmp_path / "none")], "Does not exist")):
        assert main(args) == 2, args
        assert message in capsys.readouterr().err, args


def test_list_validate_resistance_and_snapshot(board, tmp_path, capfd):
    capfd.readouterr()
    assert main(["list", board]) == 0
    assert "nets" in json.loads(capfd.readouterr().out)
    assert main(["validate", board]) == 0
    assert main(["resistance", board, "J1.1", "J2.1"]) == 0
    assert "mohm" in capfd.readouterr().out
    assert main(["resistance", board, "J1.1", "-3,4,F.Cu"]) == 2          # a point, not an option
    assert "No such command" not in capfd.readouterr().err
    saved = tmp_path / "Strip.cuprum"
    assert main(["snapshot", board, "-o", str(saved)]) == 0 and saved.is_file()
    assert main(["list", str(saved)]) == 0


def test_validate_with_errors_is_1(tmp_path, capsys):
    folder = str(copy_board(tmp_path, "strip", "[nets.nowhere]\nv_max = 1\n"))
    assert main(["validate", folder]) == 1
    assert "nowhere" in capsys.readouterr().out


def test_report(two_checks, board, tmp_path, capsys):
    assert main(["run", board]) == 1
    capsys.readouterr()
    assert main(["report", board]) == 0
    path = Path(capsys.readouterr().out.removeprefix("Report: ").strip())
    assert path.name == "report.html" and path.is_file()
    copy = tmp_path / "report.html"
    assert main(["report", board, "-o", str(copy)]) == 0 and copy.read_text() == path.read_text()


def test_export_writes_a_table_of_the_last_run(two_checks, board, tmp_path, capfd):
    assert main(["export", board, "findings"]) == 2                 # no run yet
    main(["run", board])
    capfd.readouterr()
    assert main(["export", board, "findings"]) == 0
    assert capfd.readouterr().out.startswith("run,check,group,severity,id,message")
    target = tmp_path / "found.csv"
    assert main(["export", board, "findings", "-o", str(target)]) == 0
    assert target.read_text(encoding="utf-8").startswith("run,check")
    assert main(["export", board, "vias"]) == 2                     # that check did not run
    assert "did not run" in capfd.readouterr().err
    assert main(["export", board, "nothing"]) == 2


def test_help_and_version(capsys):
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert all(word in out for word in ("open", "run", "snapshot", "report", "resistance", "list", "validate", "import-kipi"))
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and capsys.readouterr().out.startswith("Cuprum ")


def test_sarif_paths_are_relative_to_the_repository(tmp_path):
    board = tmp_path / "hw" / "rev a" / "B.kicad_pcb"
    board.parent.mkdir(parents=True)
    board.write_text("")
    assert export._artifact_path(board) == "B.kicad_pcb"
    (tmp_path / ".git").mkdir()
    assert export._artifact_path(board) == "hw/rev a/B.kicad_pcb"


# ---------------------------------------------------------------- cuprum.sh --docker, with a docker that only takes notes
FAKE = """#!/usr/bin/env python3
import json, os, sys
if sys.argv[1] == "run":
    with open(os.environ["NOTES"], "w") as f:
        json.dump(sys.argv[1:], f)
    print("THE DOCUMENT")
    sys.exit(int(os.environ.get("CODE", "0")))
"""


def docker(tmp_path, *args, code=0):
    """(exit code, stdout, the arguments Cuprum got in the container, those of docker)."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin" / "docker").write_text(FAKE)
    (tmp_path / "bin" / "docker").chmod(0o755)
    notes = tmp_path / "notes.json"
    notes.unlink(missing_ok=True)
    env = dict(os.environ, HOME=str(tmp_path / "home"), NOTES=str(notes), CODE=str(code), CUPRUM_PROJECTS="",
               PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    p = subprocess.run(["bash", str(SCRIPT), "--docker", *args], cwd=tmp_path / "work", env=env, capture_output=True,
                       text=True, timeout=60)
    ran = json.loads(notes.read_text()) if notes.exists() else []
    return p.returncode, p.stdout, ran[ran.index("cuprum:local") + 1:] if ran else None, ran


@pytest.mark.skipif(not SCRIPT.exists() or sys.platform == "win32", reason="needs cuprum.sh and bash")
def test_docker_wrapper_reads_the_subcommands(tmp_path):
    project = tmp_path / "work" / "Mini"
    project.mkdir(parents=True)
    p = str(project.resolve())

    code, out, got, ran = docker(tmp_path, "run", "Mini", "--format=sarif", "-o", "out.sarif", "--only", "drc", code=1)
    assert (code, out) == (1, "") and got == ["run", p, "--format", "sarif", "--only", "drc"] and "-p" not in ran
    assert (tmp_path / "work" / "out.sarif").read_text() == "THE DOCUMENT\n"
    code, _out, _got, _ran = docker(tmp_path, "run", "Mini", "-o", "broken.sarif", code=2)
    assert code == 2 and not (tmp_path / "work" / "broken.sarif").exists()
    got = docker(tmp_path, "run", "Mini", "--watch", "--format", "json", "-o", "Mini/w.json")[2]
    assert got == ["run", p, "--watch", "--format", "json", "-o", f"{p}/w.json"]       # written by each run, not at the end

    got = docker(tmp_path, "bug-report", "Mini", "--board")[2]                           # in the mounted folder
    assert got[:4] == ["bug-report", p, "--board", "-o"] and got[4].startswith(f"{tmp_path.resolve()}/work/cuprum-bug-report-")
    assert docker(tmp_path, "snapshot", "Mini", "-o", "Mini/m.cuprum")[2] == ["snapshot", p, "-o", f"{p}/m.cuprum"]
    assert docker(tmp_path, "resistance", "Mini", "J1.1", "J2.1")[2] == ["resistance", p, "J1.1", "J2.1"]
    assert docker(tmp_path, "import-kipi", "Mini", "Mini/a.yml")[2] == ["import-kipi", p, f"{p}/a.yml"]
    assert docker(tmp_path, "Mini", "--run")[2] == [p, "--run"]
    got, ran = docker(tmp_path, "open", "Mini", "--no-browser")[2:]
    assert got[:3] == ["open", p, "--no-browser"] and got[3] == "--port" and "-p" in ran
    got, ran = docker(tmp_path, "Mini", "--no-browser")[2:]
    assert got[:3] == [p, "--no-browser", "--port"] and "-p" in ran
