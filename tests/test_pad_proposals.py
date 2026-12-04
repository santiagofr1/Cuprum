"""Pads proposed for a current case, on the real boards."""
import pytest

from phase5_common import BOARDS
from test_phase3 import copy_project, load_env

pytestmark = pytest.mark.skipif(not (BOARDS / "Potencia" / "Potencia.kicad_pcb").exists(), reason="boards not found")


@pytest.fixture(scope="module")
def proposals(tmp_path_factory):
    from cuprum.config import merged
    project, inp, _ctx = load_env(copy_project(tmp_path_factory.mktemp("pads"), toml=None))
    out = merged(project, inp.facts, inp.netlist, inp.inferred)["pad_proposals"]
    return {net: {p["pad"]: p["dir"] for p in pads} for net, pads in out.items()}


def test_load_net_goes_from_the_connector_to_the_mosfets(proposals):
    assert proposals["/V_Load"] == {"J1.2": 1, "Q1.2": -1, "Q2.2": -1}     # no TVS, no resistors


@pytest.mark.parametrize("net,pads", [("/SP1", {"Q1.3": 1, "R5.1": -1}), ("/SP2", {"Q2.3": 1, "R41.1": -1}),
                                      ("Net-(U16-SW)", {"U16.3": 1, "L1.1": -1}), ("Net-(D10-A)", {"J2.2": 1, "D10.2": -1}),
                                      ("+5VA", {"FB1.2": 1, "U5.3": -1})])
def test_nets_with_two_power_pads_are_complete(proposals, net, pads):
    assert proposals[net] == pads


def test_a_regulator_output_feeds_its_net(proposals):
    assert proposals["+5V"]["L1.2"] == 1 and proposals["+5V"]["J10.1"] == -1


def test_ground_returns_through_the_connectors(proposals):
    gnd = proposals["GND"]
    assert gnd["J1.3"] == -1 and gnd["R5.2"] == 1 and gnd["R41.2"] == 1
    assert not any(pad.startswith(("D", "C", "U", "J9.", "J10.")) for pad in gnd)
