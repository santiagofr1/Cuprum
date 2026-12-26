"""IPC-2221B Table 6-1 as checks/voltage_clear.py has it, against KiCad's calculator and two public reproductions that show
every column. The official standard is paid and was not read; IPC-2221C (2023) supersedes revision B.

  KiCad 10.0, pcb_calculator/calculator_panels/panel_electrical_spacing_ipc2221.cpp
    https://gitlab.com/kicad/code/kicad/-/blob/10.0/pcb_calculator/calculator_panels/panel_electrical_spacing_ipc2221.cpp
  https://www.ema-eda.com/ema-resources/blog/pcb-clearance-and-creepage-distance-table/
  https://www.protoexpress.com/blog/importance-pcb-line-spacing-creepage-clearance/
The three give the same numbers, typed once below."""
import pytest

from cuprum.checks import voltage_clear as V

#      up to   B1     B2    B4    A5    A6    A7
TABLE = [(15, 0.05, 0.1, 0.05, 0.13, 0.13, 0.13),
         (30, 0.05, 0.1, 0.05, 0.13, 0.25, 0.13),
         (50, 0.1, 0.6, 0.13, 0.13, 0.4, 0.13),
         (100, 0.1, 0.6, 0.13, 0.13, 0.5, 0.13),
         (150, 0.2, 0.6, 0.4, 0.4, 0.8, 0.4),
         (170, 0.2, 1.25, 0.4, 0.4, 0.8, 0.4),
         (250, 0.2, 1.25, 0.4, 0.4, 0.8, 0.4),
         (300, 0.2, 1.25, 0.4, 0.4, 0.8, 0.8),
         (500, 0.25, 2.5, 0.8, 0.8, 1.5, 0.8)]
# B3 (uncoated above 3050 m), from the same calculator and the second and third pages
B3 = [0.1, 0.1, 0.6, 1.5, 3.2, 3.2, 6.4, 12.5, 12.5]
PER_VOLT = (0.0025, 0.005, 0.00305, 0.00305, 0.00305, 0.00305)
COLUMNS = ("B1", "B2", "B4", "A5", "A6", "A7")


@pytest.mark.parametrize("index, column", list(enumerate(COLUMNS)))
def test_column(index, column):
    values, per_volt = V.TABLES[column]
    assert V.BINS == [row[0] for row in TABLE]
    assert values == [row[index + 1] for row in TABLE]
    assert per_volt == PER_VOLT[index]
    assert V.required_mm(1000, column) == pytest.approx(TABLE[-1][index + 1] + 500 * PER_VOLT[index])


def test_column_b3():
    assert V.TABLES["B3"] == (B3, 0.025)
    assert V.required_mm(1000, "B3") == pytest.approx(12.5 + 500 * 0.025)
