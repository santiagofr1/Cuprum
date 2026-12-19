"""One version number, in cuprum/__init__.py, seen the same everywhere."""
import re
import subprocess
import sys

from boards_common import REPO, copy_board, load_env
from cuprum import __version__
from cuprum.version import version_line


def test_command_line():
    out = subprocess.run([sys.executable, "-m", "cuprum", "--version"], cwd=REPO, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and out.stdout.strip() == version_line() and out.stdout.startswith(f"Cuprum {__version__} (")


def test_results_and_report(tmp_path):
    from cuprum import report
    from cuprum.board_json import board_to_json
    from cuprum.config import merged
    from cuprum.runner import run_all
    project, inp, _ = load_env(copy_board(tmp_path, "stackup_ok"))
    results = run_all(project, inp, selected=["integrity.stackup"])
    assert results["version"] == __version__
    html = report.build(project.name, results, board_to_json(project, inp.board), merged(project, inp.facts, inp.netlist, inp.inferred))
    assert f'"version": "{__version__}"' in html or f'"version":"{__version__}"' in html


def test_changelog_has_this_version():
    text = (REPO / "CHANGELOG.md").read_text()
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    newest = next(v for v in re.findall(r"^## (\S+)", text, re.M) if v != "Unreleased")
    assert newest == __version__
    assert not re.search(r"#\d+|\bMerge\b", text)          # for the people who use it: no issue numbers, no merges
