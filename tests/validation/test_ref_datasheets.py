"""datasheets.pick on values read from real datasheets (2026-12), typed in the schema of the kicad-happy `datasheets` skill.
Only the numbers are here; the page is that of the PDF."""
import pytest

from cuprum import datasheets


def spec(unit, page, *, low=None, typ=None, high=None, condition=None):
    return {"min": low, "typ": typ, "max": high, "unit": unit, "condition": condition,
            "evidence": {"page": page, "confidence": "high", "method": "table"}}


def got(data, key, heatsinked=False):
    found, _ = datasheets.pick(data, key, heatsinked)
    return found and found[0]


def test_ao3400a():
    """https://www.aosmd.com/pdfs/datasheet/AO3400A.pdf"""
    data = {"base": {}, "transistor": {"transistor_type": "mosfet_n", "vds_max": [spec("V", 2, low=30)],
            "power_dissipation": [spec("W", 1, high=1.4, condition="TA=25°C"), spec("W", 1, high=0.9, condition="TA=70°C")],
            "tj_max": [spec("°C", 1, low=-55, high=150)]}}
    assert (got(data, "v_rated"), got(data, "p_rated_w"), got(data, "t_max_c")) == (30, 0.9, 150)


def test_1n4148():
    """https://www.vishay.com/docs/81857/1n4148.pdf"""
    data = {"base": {}, "diode": {"diode_type": "switching",
            "vr_max": [spec("V", 1, high=100, condition="VRRM"), spec("V", 1, high=75, condition="VR")],
            "power_dissipation": [spec("W", 1, high=0.44, condition="TL=45°C"), spec("W", 1, high=0.5, condition="TL<=25°C")],
            "tj_max": [spec("°C", 1, high=175)]}}
    assert (got(data, "v_rated"), got(data, "p_rated_w"), got(data, "t_max_c")) == (75, 0.44, 175)


# LM1117, page 4, "Thermal Information": one column per package. https://www.ti.com/lit/ds/symlink/lm1117.pdf
LM1117 = {"base": {"absolute_max": {"VIN_max": [spec("V", 4, high=20)], "TJ_max": [spec("°C", 4, high=150)]},
                   "thermal": {"theta_jb": [spec("°C/W", 4, typ=v, condition=p) for p, v in
                                            (("SOT-223", 10.4), ("TO-220", 5.3), ("TO-252", 29.8), ("WSON", 16.5),
                                             ("TO-263", 24.2))]}},
          "regulator": {"topology": "ldo"}}


def test_lm1117_ratings():
    assert (got(LM1117, "v_rated"), got(LM1117, "t_max_c")) == (20, 150)


@pytest.mark.parametrize("footprint, value", [("Package_TO_SOT_SMD:SOT-223-3_TabPin2", 10.4),
                                              ("Package_TO_SOT_THT:TO-220-3_Vertical", 5.3),
                                              ("Package_TO_SOT_SMD:TO-252-2", 29.8), ("Package_TO_SOT_SMD:TO-263-3_TabPin2", 24.2),
                                              ("Package_SON:WSON-8-1EP_4x4mm_P0.8mm", 16.5)])
def test_lm1117_thermal_resistance_of_the_package_of_the_part(footprint, value):
    found, _ = datasheets.pick(LM1117, "theta_jb", False, footprint)
    assert (found[0], found[3]) == (value, "")


@pytest.mark.parametrize("footprint", ["", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "Package_TO_SOT_SMD:SOT-23-5"])
def test_lm1117_an_unknown_package_keeps_the_highest_and_says_so(footprint):
    found, _ = datasheets.pick(LM1117, "theta_jb", False, footprint)
    assert found[0] == 29.8 and "package of the part not matched" in found[3]


def test_packages_named_alike_are_told_apart():
    assert datasheets.packages("SOT-23 (5)") == {("SOT23", 5)} != datasheets.packages("SOT-23")
    assert datasheets.packages("TO-220F") != datasheets.packages("TO-220")
    assert datasheets.packages("KVU (TO-252) / DPAK") == {("TO252", None)}
    assert datasheets.packages("TA=25°C, JEDEC 2s2p") == set()
