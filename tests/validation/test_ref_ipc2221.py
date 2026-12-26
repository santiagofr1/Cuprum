"""IPC-2221C Table 6-1 as checks/voltage_clear.py has it, against two public reproductions of the table of the December 2023
revision: the page of the standard itself, printed with the permission of IPC, and a table typed by another author. The
official standard is paid.

  https://blogs.sw.siemens.com/electronic-systems-design/2025/04/29/pcb-high-voltage-spacing-what-every-engineer-should-know/
  https://resources.altium.com/p/using-an-ipc-2221-calculator-for-high-voltage-design
Both give the same numbers, typed once below."""
import pytest

from cuprum.checks import voltage_clear as V

#      up to   B1    B2    B3    B4     B5     A6    A7    A8
TABLE = [(15, 0.05, 0.1, 0.1, 0.075, 0.075, 0.13, 0.13, 0.13),
         (30, 0.05, 0.1, 0.1, 0.075, 0.075, 0.13, 0.25, 0.25),
         (50, 0.1, 0.64, 0.64, 0.3, 0.13, 0.13, 0.4, 0.8),
         (100, 0.1, 0.64, 1.5, 0.3, 0.13, 0.13, 0.5, 1.0),
         (150, 0.2, 0.64, 3.2, 0.8, 0.4, 0.4, 0.8, 1.6),
         (170, 0.2, 1.25, 3.2, 0.8, 0.4, 0.4, 0.8, 1.6),
         (250, 0.2, 1.25, 6.4, 0.8, 0.4, 0.4, 0.8, 1.6),
         (300, 0.2, 1.25, 12.5, 0.8, 0.4, 0.4, 0.8, 1.6),
         (500, 0.25, 2.5, 12.5, 1.6, 0.8, 0.8, 1.5, 3.0)]
PER_VOLT = (0.0025, 0.005, 0.025, 0.00305, 0.00305, 0.00305, 0.00305, 0.0061)
COLUMNS = ("B1", "B2", "B3", "B4", "B5", "A6", "A7", "A8")


@pytest.mark.parametrize("index, column", list(enumerate(COLUMNS)))
def test_column(index, column):
    values, per_volt = V.TABLES[column]
    assert V.BINS == [row[0] for row in TABLE]
    assert values == [row[index + 1] for row in TABLE]
    assert per_volt == PER_VOLT[index]
    assert V.required_mm(1000, column) == pytest.approx(TABLE[-1][index + 1] + 500 * PER_VOLT[index])
