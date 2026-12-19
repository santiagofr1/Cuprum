"""What the reader of board files does around the geometry: syntax, errors, filling zones on a copy."""
import subprocess

import pytest

from boards_common import BOARDS
from cuprum.ingest import load_board
from cuprum.ingest.kicad_files import kicad_cli
from cuprum.ingest.kicad_files.sexpr import child, flag, number, parse
from pcb_text import edges, track, write_board


@pytest.fixture(autouse=True)
def nothing_kept(monkeypatch):
    """Other tests of the same process may have read the same boards."""
    monkeypatch.setattr(kicad_cli, "_filled", {})


def test_syntax():
    root = parse('(a "two words" (b 1.5) (c yes) (d no) (e) bare (f "say \\"hi\\" \\\\ there\\nnext (not a list)"))')
    assert root[:2] == ["a", "two words"] and number(root, "b") == 1.5 and number(root, "x", 7) == 7
    assert [flag(root, n) for n in ("c", "d", "e", "bare", "other")] == [True, False, True, True, False]
    assert child(root, "f")[1] == 'say "hi" \\ there\nnext (not a list)'
    for bad in ("(a (b)", "", "word", ")"):
        with pytest.raises(ValueError):
            parse(bad)


@pytest.mark.parametrize("text", ["", "nonsense", "(kicad_pcb (version 20260206)", "(kicad_sch (version 20260206))"])
def test_a_file_that_is_not_a_board(tmp_path, text):
    path = tmp_path / "T.kicad_pcb"
    path.write_text(text)
    with pytest.raises(RuntimeError) as e:
        load_board(path)
    assert str(tmp_path) not in str(e.value)


def test_zones_are_filled_once_on_a_copy(monkeypatch, tmp_path):
    source = BOARDS / "heat" / "heat.kicad_pcb"
    path = tmp_path / source.name
    path.write_bytes(source.read_bytes())
    runs = []
    real = subprocess.run
    monkeypatch.setattr(kicad_cli.subprocess, "run", lambda cmd, **kw: runs.append(cmd) or real(cmd, **kw))
    board = load_board(path)
    assert any(not g.is_empty for z in board.zones for g in z.filled.values())
    assert load_board(path).content_hash == board.content_hash and len(runs) == 1
    assert path.read_bytes() == source.read_bytes() and [p.name for p in tmp_path.iterdir()] == [path.name]
    path.with_suffix(".kicad_dru").write_text("(version 1)\n")          # the rules change the clearance of the zones
    load_board(path)
    assert len(runs) == 2


def test_a_board_without_zones_needs_no_kicad(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    path = write_board(tmp_path / "T.kicad_pcb", [*edges(0, 0, 9, 9), track((1, 1), (5, 1), 0.3, "F.Cu", "A")])
    assert load_board(path).copper("A", "F.Cu").area > 1
    with pytest.raises(RuntimeError, match="kicad-cli was not found"):
        load_board(BOARDS / "plane" / "plane.kicad_pcb")
