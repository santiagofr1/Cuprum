"""Cuprum against closed formulas, kicad-irdrop and a 3D finite element model (tests/validation/accuracy.py)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "validation"))

from accuracy import GROUPS, table  # noqa: E402


@pytest.mark.parametrize("group", list(GROUPS))
def test_accuracy(tmp_path, group):
    rows = list(GROUPS[group](tmp_path))
    print("\n" + table(rows))
    assert rows and all(r.ok for r in rows), table([r for r in rows if not r.ok])
