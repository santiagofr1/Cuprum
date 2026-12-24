"""cuprum/iec60664.py against two public sources that were not used to fill each other: KiCad's IEC 60664 calculator and the
committee draft IEC 109/166/CD (references/iec60664.json). The published IEC 60664-1:2020 is paid and was not read."""
import json
import math
from pathlib import Path

import pytest

from cuprum import iec60664 as T

REF = json.loads((Path(__file__).parent / "references" / "iec60664.json").read_text())
KICAD, DRAFT = REF["kicad"], REF["committee_draft"]
COLUMNS = {"1": (1, None), "2-I": (2, "I"), "2-II": (2, "II"), "2-III": (2, "III"), "3-I": (3, "I"), "3-II": (3, "II"),
           "3-III": (3, "III")}


@pytest.mark.parametrize("column", list(COLUMNS))
def test_creepage_against_kicad(column):
    assert list(T.CREEPAGE[COLUMNS[column]]) == KICAD["creepage"][column]


def test_creepage_against_the_committee_draft():
    rows = DRAFT["creepage_general_columns_by_volts"]
    assert len(rows) == len(T.RMS_V)
    for volts, values in rows.items():
        i = T.RMS_V.index(float(volts))
        assert [T.CREEPAGE[c][i] for c in COLUMNS.values()] == values, volts


@pytest.mark.parametrize("pollution", [1, 2, 3])
def test_impulse_clearance_against_kicad(pollution):
    assert list(T.IMPULSE[pollution]) == KICAD["impulse"][str(pollution)]


def test_peak_clearance_against_both():
    assert list(T.PEAK) == KICAD["peak"]
    assert {float(k): v for k, v in DRAFT["peak_case_a_by_kv"].items()} == dict(zip(T.KV, T.PEAK))


def test_mains_and_altitude_against_kicad():
    assert [list(r) for r in T.MAINS] == KICAD["mains"]
    assert [list(r) for r in T.ALTITUDE] == KICAD["altitude"]


@pytest.mark.xfail(strict=True, reason="clearance ignores the mains temporary overvoltage, Un + 1200 V r.m.s. (IEC 109/166/CD "
                   "5.2.2.4, page 24; 4.2.3, page 17; values in 5.4.3.2)")
@pytest.mark.parametrize("mains, category", [(230, "I"), (120, "II")])
def test_basic_clearance_withstands_the_temporary_overvoltage(mains, category):
    impulse, _ = T.mains_impulse_v(mains, category)
    got, _ = T.clearance_mm("basic", 2, 2000, impulse, math.sqrt(2) * mains)
    needed, _ = T.peak_clearance_mm(math.sqrt(2) * (mains + 1200))        # Table F.8a, page 67
    assert got >= needed - 1e-9
