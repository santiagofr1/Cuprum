"""Cuprum against closed formulas, kicad-irdrop, a 3D finite element model, KiCad's DRC and ngspice
(tests/validation/accuracy.py)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "validation"))

from accuracy import GROUPS, table  # noqa: E402


@pytest.mark.parametrize("group", list(GROUPS))
def test_accuracy(tmp_path, group):
    if group == "dc_irdrop":
        pytest.importorskip("pcbnew_reference", reason="kicad-irdrop reads the board with pcbnew", exc_type=ImportError)
    rows = list(GROUPS[group](tmp_path))
    print("\n" + table(rows))
    assert rows and all(r.ok for r in rows), table([r for r in rows if not r.ok])
