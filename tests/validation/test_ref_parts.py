"""Derating rules and the SOA line against manufacturer documents."""
import math

import pytest

from cuprum.checks.parts import category_share
from cuprum.checks.parts_semi import soa_current, soa_derating
from cuprum.checks.thermal_data import derate_factor
from cuprum.values import Value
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


VISHAY_TANTALUM = """Vishay technical note 40246 (MnO2 solid tantalum), page 2: the working voltage is the rated one up to 85 C and falls
linearly to 2/3 of it at 125 C. https://www.vishay.com/docs/40246/tantcapsvoltderautoindapp.pdf
KEMET T491 (MnO2), page 3, endurance: rated voltage at 85 C, 2/3 of it at 125 C. https://content.kemet.com/datasheets/KEM_T2005_T491.pdf"""


@pytest.mark.parametrize("t, share", [(25, 1), (85, 1), (105, 5 / 6), (125, 2 / 3)])
def test_tantalum_category_voltage(t, share):
    assert category_share(t) == pytest.approx(share), VISHAY_TANTALUM


@pytest.mark.parametrize("t, share", [(85, 1), (105, 1), (125, 0.67)])
def test_polymer_tantalum_category_voltage(t, share):
    """Kyocera AVX, "Conductive Polymer Capacitors: Basic Guidelines", pages 3 and 4: full rating up to 105 C, 67 % at 125 C.
    https://www.kyocera-avx.com/docs/techinfo/Tantalum-NiobiumCapacitors/PolymerGuidelines.pdf"""
    assert category_share(t, polymer=True) == pytest.approx(share, abs=0.004)


@pytest.mark.parametrize("ambient, value, severities", [(85, "22u", []), (125, "22u", ["error"]), (105, "22u polymer", [])])
def test_tantalum_check_derates_with_temperature(tmp_path, ambient, value, severities):
    """C8 across 12 V, rated 25 V: 50 % of the category voltage is 12.5 V at 85 C and 8.3 V at 125 C. The temperature
    is that of the board under C8, at the ambient when nothing heats it."""
    ctx = make_env(tmp_path, f"[environment]\nambient_c = {ambient}\n\n[nets.\"+12V\"]\nv_max = 12\n")[2]
    part = ctx.inferred.parts["C8"]
    part.footprint, part.value, part.rated_volts = "Capacitor_Tantalum_SMD:CP_EIA-7343-31_Kemet-D", value, Value(25, "field", "test")
    found = [f for f in check(ctx, "parts.capacitors").findings if f.where["refs"] == ["C8"]]
    assert [f.severity for f in found] == severities, VISHAY_TANTALUM
    for f in found:
        assert "category voltage, which is 16.7 V for MnO2 at 125 °C" in f.message, f.message
