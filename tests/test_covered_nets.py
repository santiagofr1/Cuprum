"""Which nets the routing checks cover (checks/signals.py)."""
from types import SimpleNamespace

from cuprum.checks.signals import covered


def test_an_open_pin_with_a_clock_name_is_not_a_net_to_check():
    names = ["/SPI_CLK", "unconnected-(U1-CLK-Pad3)"]
    ctx = SimpleNamespace(cache={}, facts={"nets": names}, net=lambda _n: None, kind=lambda _n: "signal")
    assert list(covered(ctx)) == ["/SPI_CLK"]
