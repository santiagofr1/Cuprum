"""A long thin SMD contact of a connector is no evidence that a data line is power (it left HDMI, Ethernet and USB pairs
out of `emc.pairs`)."""
import pytest

from cuprum.infer import infer
from cuprum.schematic import Netlist


def kinds(nets, drill=0, narrow=0.3, size=2.6, tracks=None):
    pads = [{"id": f"J1.{i}", "ref": "J1", "num": str(i), "net": n, "drill": drill, "size": size, "narrow": narrow} for i, n in enumerate(nets)]
    board = {"nets": list(nets), "pads": pads, "footprints": {"J1": {"fpid": "Connector:HDMI", "value": "HDMI"}},
             "tracks": tracks or {}, "layers": [], "stackup": {"copper_um": {}}}
    return {n: i.kind for n, i in infer(None, board, Netlist()).nets.items()}


@pytest.mark.parametrize("nets", [("/HDMI.D0_P", "/HDMI.D0_N"), ("/ETH.TRD0_P", "/ETH.TRD0_N"), ("/D+", "/D-"),
                                  ("/USB_DP", "/USB_DM")])
def test_data_lines_on_thin_contacts_are_not_power(nets):
    for kind in kinds(nets).values():
        assert kind.value != "power"
        assert "not read as power" in kind.why and "0.3 mm" in kind.why


@pytest.mark.parametrize("nets,pad", [
    (("/BATT+", "/BATT-"), {}),                                    # a bare +/- pair carries power
    (("/VIN", "/OUT"), {}),
    (("/VOUT_P",), {}),                                             # no other end: not a pair
    (("/D+", "/D-"), {"drill": 1.3, "narrow": 3, "size": 3}),       # through hole, as before
    (("/D+", "/D-"), {"narrow": 3, "size": 3}),                     # a wide SMD pad
])
def test_power_connector_pads_still_say_power(nets, pad):
    assert {k.value for k in kinds(nets, **pad).values()} == {"power"}


def test_wide_tracks_still_say_power():
    out = kinds(("/D+", "/D-"), tracks={"/D+": {"len": 10, "wide": 9}})
    assert out["/D+"].value == "power" and "wide tracks" in out["/D+"].why
