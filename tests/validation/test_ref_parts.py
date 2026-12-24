"""Derating rules and the SOA line against manufacturer documents."""
import math

import pytest

from cuprum.checks.parts_semi import soa_current
from cuprum.checks.thermal_data import derate_factor


@pytest.mark.parametrize("ambient, share", [(25, 1), (70, 1), (112.5, 0.5), (155, 0)])
def test_resistor_derating(ambient, share):
    """Vishay D/CRCW e3 (thick film), doc. 20035, derating curve on page 6: flat to 70 C, linear to 0 at 155 C.
    https://www.vishay.com/docs/20035/dcrcwe3.pdf"""
    assert derate_factor(ambient) == pytest.approx(share)


@pytest.mark.parametrize("vds", [8, 12, 15, 20, 25])
def test_soa_interpolation(vds):
    """Infineon, "Linear Mode Operation and Safe Operating Diagram of Power MOSFETs", page 11: the limit line between
    (8 V, 105 A) and (25 V, 12 A) is log I = -1.904 log V + 3.740.
    https://www.infineon.com/assets/row/public/documents/24/42/infineon-applicationnote-linear-mode-operation-safe-operation-diagram-mosfets-applicationnotes-en.pdf"""
    assert soa_current([(8, 105), (25, 12)], vds) == pytest.approx(10 ** (-1.904 * math.log10(vds) + 3.740), rel=0.005)
