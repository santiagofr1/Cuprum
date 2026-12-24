"""Cuprum against closed formulas, kicad-irdrop, a 3D finite element model, published boards, KiCad's DRC and ngspice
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
    # a row known to be outside its tolerance has to stay so: when the model changes, OUTSIDE in accuracy.py changes with it
    assert rows and all(r.ok != r.known for r in rows), table([r for r in rows if r.ok == r.known])


def test_the_drawn_test_boards_have_the_copper_areas_their_documents_declare():
    import reference_boards as rb
    for layouts, declared in ((rb.SOT223_TOP, rb.SOT223_AREA_IN2), (rb.SOT6_TOP, rb.SOT6_AREA_IN2)):
        for n, area in declared.items():
            drawn = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in layouts[n]) / rb.FAIRCHILD_PX ** 2
            assert drawn == pytest.approx(area, rel=0.05), n
