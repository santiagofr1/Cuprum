"""Derating rules and the SOA line against manufacturer documents."""
import math

import pytest

from cuprum.checks.parts_semi import soa_current, soa_derating
from cuprum.checks.thermal_data import derate_factor
from phase5_common import TOML5, check, make_env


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


TI_SOA = """TI SLUAAO2 (March 2023), page 4: CSD17570Q5B, 7.3 A at 12 V and a case of 25 C; with the case at 100 C and Tj max
150 C, 7.3 A x (150 - 100) / (150 - 25) = 2.9 A. https://www.ti.com/lit/pdf/SLUAAO2"""


@pytest.mark.parametrize("case, amps", [(25, 7.3), (100, 2.9), (150, 0)])
def test_soa_temperature_derating(case, amps):
    """TI SLUAAO2 page 4; Toshiba, "Derating of the MOSFET Safe Operating Area" (2018-07-26), page 4: 40 % of the DC line
    is left at 100 C for a 150 C part. https://toshiba.semicon-storage.com/info/docget.jsp?did=59471"""
    assert 7.3 * soa_derating(case, 150) == pytest.approx(amps, abs=0.025)
    assert soa_derating(100, 150) == pytest.approx(0.4)


@pytest.mark.parametrize("ambient, allowed, severity", [(25, 7.3, "info"), (100, 2.9, "error")])
def test_soa_check_of_the_ti_example(tmp_path, ambient, allowed, severity):
    """The same through the check: an ideal heatsink (0 K/W) puts the case at the ambient. 7.25 A at 12 V through Q1."""
    toml = TOML5.replace("ambient_c = 30", f"ambient_c = {ambient}").replace("v_max = 60", "v_max = 12") \
        .replace("[parts.Q1]\nheatsink = true\n", "[parts.Q1]\nheatsink = true\npower_w = 12\nt_max_c = 150\n"
                 "theta_cs = 0\nsoa = [[12, 7.3]]\n") + '\n[nets."/SP1"]\nv_max = 0\n\n[heatsinks.Q1]\ntheta_sa = 0\n'
    res = check(make_env(tmp_path, toml)[2], "parts.soa")
    row = next(r for r in res.data["rows"] if r["ref"] == "Q1")
    assert (row["v"], row["t_case"]) == (12, ambient), TI_SOA
    assert row["allowed"] == pytest.approx(allowed, abs=0.025), TI_SOA
    assert next(f for f in res.findings if f.where["refs"] == ["Q1"]).severity == severity
