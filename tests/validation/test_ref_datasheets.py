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


@pytest.mark.xfail(strict=True, reason="the package of the part is not used: the worst of all packages is taken (29.8 K/W of "
                   "TO-252 for an LM1117 in SOT-223, 10.4)")
def test_lm1117_sot223_thermal_resistance():
    assert got(LM1117, "theta_jb") == 10.4
