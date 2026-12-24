"""The IPC-2221 and Onderdonk formulas of solvers/width.py against published worked values and KiCad's calculator."""
import math

import pytest

from cuprum.solvers import width as W


@pytest.mark.parametrize("k, mm", [(0.048, 0.300), (0.024, 0.781)])
def test_ipc2221_worked_example(k, mm):
    """1 A, 10 C rise, 1 oz (35 um): 11.8 mil outside, 30.8 mil inside. https://atopile.io/learn/pcb-trace-width"""
    assert float(W.ipc_current(mm, 35, 10, k)) == pytest.approx(1.0, rel=0.003)


@pytest.mark.parametrize("seconds, amps_per_cmil", [(1, 0.14374), (10, 0.04547)])
def test_onderdonk_as_published(seconds, amps_per_cmil):
    """E. R. Stauffacher, General Electric Review 31(6), 1928, page 327, at 40 C ambient.
    https://www.ultracad.com/articles/reprints/stauffacher.pdf"""
    assert W.onderdonk_current(1 / 1973.5, 40, seconds) == pytest.approx(amps_per_cmil, rel=1e-3)


def test_onderdonk_worked_example():
    """0.5 mm x 35 um, 25 C, 1 s: 5.053 A. https://rftools.io/calculators/pcb/fusing-current/"""
    assert W.onderdonk_current(0.5 * 0.035, 25) == pytest.approx(5.053, rel=1e-3)


@pytest.mark.parametrize("ambient", [25, 40, 85])
def test_onderdonk_below_the_kicad_fusing_calculator(ambient):
    """KiCad 10.0 uses the energy balance with latent heat, not Onderdonk, so it says more: Onderdonk is the cautious one.
    https://gitlab.com/kicad/code/kicad/-/blob/10.0/pcb_calculator/calculator_panels/panel_fusing_current.cpp"""
    area, melt = 0.5 * 0.035e-6, 1083
    energy = 8940 * ((melt - ambient) * 385 + 205350)
    rho = lambda t: ((t + 273.15 - 293) * 0.00393 + 1) * 1.72e-8
    kicad = area * math.sqrt(energy / ((rho(ambient) + rho(melt)) / 2))
    assert 0.85 * kicad < W.onderdonk_current(area * 1e6, ambient) < 0.92 * kicad


@pytest.mark.parametrize("drill", [0.2, 0.3, 0.6, 1.0])
def test_via_below_the_kicad_via_calculator(drill):
    """KiCad takes the barrel as pi (d + t) t with the same k = 0.048; Cuprum takes pi d t, a little less.
    https://gitlab.com/kicad/code/kicad/-/blob/10.0/pcb_calculator/calculator_panels/panel_via_size.cpp"""
    kicad = 0.048 * 10 ** 0.44 * (math.pi * (drill + 0.025) * 0.025 / 0.0254 ** 2) ** 0.725
    assert 0.91 * kicad < W.via_ipc_current(drill, 10) < kicad
