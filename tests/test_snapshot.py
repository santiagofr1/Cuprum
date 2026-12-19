"""A board saved as a snapshot opens and runs with the same results, with no KiCad at all."""
import json
import subprocess
import sys
import zipfile

import pytest

from boards_common import REPO, load_env
from phase5_common import TOML5, copy_load
from cuprum.__main__ import main
from cuprum.board import board_facts
from cuprum.board_json import board_to_json
from cuprum.ingest import load_board
from cuprum.ingest.snapshot import save
from cuprum.project import find_project
from cuprum.runner import check_plan, run_all
from cuprum.schematic import load_netlist

KICAD_ONLY = {"integrity.drc", "integrity.erc", "integrity.fab", "circuit.spice", "emc.kicad_happy"}


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    """The folder of Load, and another one with only its snapshot and its toml."""
    folder = copy_load(tmp_path_factory.mktemp("kicad") / "Load", TOML5)
    other = tmp_path_factory.mktemp("snapshot")
    assert main([str(folder), "--snapshot", str(other / "Load.cuprum")]) == 0
    (other / "cuprum.toml").write_text(TOML5)
    return folder, other


def test_same_board_and_netlist(pair):
    project, inp, _ctx = load_env(pair[0])
    snap = find_project(pair[1] / "Load.cuprum")
    board = load_board(snap.pcb)
    assert board.content_hash == inp.board.content_hash
    assert board_facts(board) == inp.facts and load_netlist(snap) == inp.netlist
    assert json.dumps(board_to_json(snap, board)) == json.dumps(board_to_json(project, inp.board))


def test_saving_twice_gives_the_same_file(pair, tmp_path):
    snap = pair[1] / "Load.cuprum"
    save(tmp_path / "again.cuprum", load_board(snap), load_netlist(find_project(snap)))
    assert (tmp_path / "again.cuprum").read_bytes() == snap.read_bytes()


NO_KICAD = """
import sys
class No:
    def find_spec(self, name, path=None, target=None):
        if name == "pcbnew": raise ImportError("no KiCad here")
sys.meta_path.insert(0, No())
from cuprum.__main__ import main
sys.exit(main([sys.argv[1], "--run"]))
"""


def test_runs_without_kicad(pair, tmp_path):
    """Neither the Python library nor kicad-cli: every check that does not need the KiCad files gives the same result."""
    r = subprocess.run([sys.executable, "-c", NO_KICAD, str(pair[1] / "Load.cuprum")], cwd=REPO, capture_output=True, text=True,
                       env={"PATH": str(tmp_path), "HOME": str(tmp_path)}, timeout=200)
    assert r.returncode in (0, 1) and not r.stderr, r.stderr
    rows = {c["id"]: c for c in json.loads((pair[1] / "cuprum-results" / "latest.json").read_text())["checks"]}
    project, inp, _ctx = load_env(pair[0])
    same = [i for i in rows if i not in KICAD_ONLY | {"history.changes", "assembly.courtyards", "circuit.sims"}]
    assert len(same) > 20
    real = {c["id"]: c for c in run_all(project, inp, selected=same)["checks"]}
    for cid in same:
        assert (rows[cid]["status"], rows[cid]["summary"]) == (real[cid]["status"], real[cid]["summary"]), cid
    for cid in KICAD_ONLY:
        assert rows[cid]["status"] == "skipped" and "snapshot" in rows[cid]["summary"], cid


def test_the_plan_says_what_a_snapshot_cannot_run(pair):
    project, inp, _ctx = load_env(pair[1] / "Load.cuprum")
    missing = {c["id"] for c in check_plan(project, inp) if any(m["need"] == "kicad_files" for m in c["missing"])}
    assert missing == KICAD_ONLY


def test_bad_files_give_a_clear_message(pair, tmp_path):
    bad = tmp_path / "bad.cuprum"
    bad.write_bytes(b"not a zip")
    with pytest.raises(RuntimeError, match="bad.cuprum is not a Cuprum snapshot"):
        load_board(bad)
    good = zipfile.ZipFile(pair[1] / "Load.cuprum")
    for change, message in (({"snapshot.json": b'{"format": 99}'}, "another version of Cuprum"), ({"model.json": b"{}"}, "damaged"),
                            ({"geometry.bin": b"\x05\x00\x00\x00xx"}, "damaged"), ({"geometry.bin": b"\x02\x00\x00\x00xx"}, "damaged")):
        with zipfile.ZipFile(bad, "w") as z:
            for n in good.namelist():
                z.writestr(n, change.get(n, good.read(n)))
        with pytest.raises(RuntimeError, match=message):
            load_board(bad)
    assert main([str(bad), "--run"]) == 1


def test_the_command_checks_its_arguments(pair, capsys):
    assert main([str(pair[0]), "--snapshot", "x.zip"]) == 1 and "ends in .cuprum" in capsys.readouterr().err
    assert main(["--snapshot", "x.cuprum"]) == 1
