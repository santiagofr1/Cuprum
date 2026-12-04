"""Vias under a thermal pad are only asked for when another layer has copper of its net to take the heat."""
import sys
from types import SimpleNamespace

import pytest

sys.path.append("/usr/lib/python3/dist-packages")
pcbnew = pytest.importorskip("pcbnew")

from cuprum.checks import thermal  # noqa: E402
from cuprum.values import Value  # noqa: E402

at = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))


def board_with_tab(back_copper_at=None, width=3):
    """A part with a large SMD pad on F.Cu and two small ones; optionally a wide track of its net on B.Cu."""
    board = pcbnew.BOARD()
    net = pcbnew.NETINFO_ITEM(board, "/OUT")
    board.Add(net)
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference("U1")
    for number, x, size in (("2", 50, 4.0), ("1", 44, 1.0), ("3", 56, 1.0)):
        pad = pcbnew.PAD(fp)
        pad.SetNumber(number)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        pad.SetSize(pcbnew.VECTOR2I(pcbnew.FromMM(size), pcbnew.FromMM(size)))
        layers = pcbnew.LSET()
        layers.AddLayer(pcbnew.F_Cu)
        pad.SetLayerSet(layers)
        pad.SetPosition(at(x, 50))
        if number == "2":
            pad.SetNet(net)
        fp.Add(pad)
    board.Add(fp)
    if back_copper_at is not None:
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(at(45, back_copper_at))
        t.SetEnd(at(55, back_copper_at))
        t.SetWidth(pcbnew.FromMM(width))
        t.SetLayer(pcbnew.B_Cu)
        t.SetNet(net)
        board.Add(t)
    return board


def run(board, monkeypatch):
    row = {"ref": "U1", "heatsink": False, "power": Value(0.6, "declared", ""), "value": "AMS1117"}
    monkeypatch.setattr(thermal, "outcome", lambda ctx, name: SimpleNamespace(rows=[row]))
    monkeypatch.setattr(thermal, "_prov", lambda ctx, r: [])
    ctx = SimpleNamespace(board=board, scenarios=lambda: ["main"], stack=SimpleNamespace(names=["F.Cu", "B.Cu"]))
    return thermal._vias(ctx)


@pytest.mark.parametrize("back,width", [(None, 3), (70, 3), (50, 0.5)],
                         ids=["no copper", "copper far away", "a thin track passing under"])
def test_no_vias_asked_without_copper_to_take_the_heat(monkeypatch, back, width):
    res = run(board_with_tab(back, width), monkeypatch)
    assert res.status == "pass" and res.findings[0].severity == "info"
    assert "more copper area on F.Cu" in res.findings[0].message


def test_vias_asked_when_the_other_side_has_copper(monkeypatch):
    res = run(board_with_tab(50), monkeypatch)
    assert res.status == "warn" and res.findings[0].data == {"vias": 0, "needed": 3}
