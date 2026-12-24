"""Vias under a thermal pad are only asked for when another layer has copper of its net to take the heat."""
from types import SimpleNamespace

import pytest
from shapely.geometry import Polygon, box

from cuprum.checks import thermal
from cuprum.model.board import BoardModel, Footprint, Layer, Pad, Track
from cuprum.values import Value


def board_with_tab(back_copper_at=None, width=3):
    """A part with a large SMD pad on F.Cu and two small ones; optionally a wide track of its net on B.Cu."""
    pads = tuple(Pad("U1", number, "/OUT" if number == "2" else "", "smd", x, 50, (size, size), (0, 0),
                     {"F.Cu": box(x - size / 2, 50 - size / 2, x + size / 2, 50 + size / 2)})
                 for number, x, size in (("2", 50, 4.0), ("1", 44, 1.0), ("3", 56, 1.0)))
    tracks = () if back_copper_at is None else (Track("/OUT", "B.Cu", (45, back_copper_at), (55, back_copper_at), width),)
    return BoardModel((Layer("F.Cu", "F.Cu"), Layer("B.Cu", "B.Cu")), {"/OUT": 1}, {}, (40, 40, 60, 60), Polygon(), tracks,
                      footprints=(Footprint("U1", "AMS1117", "", "F", 50, 50, True, pads),))


def run(board, monkeypatch):
    row = {"ref": "U1", "heatsink": False, "power": Value(0.6, "declared", ""), "value": "AMS1117"}
    monkeypatch.setattr(thermal, "outcome", lambda ctx, name: SimpleNamespace(rows=[row]))
    monkeypatch.setattr(thermal, "_prov", lambda ctx, r: [])
    ctx = SimpleNamespace(board=board, judges_part=lambda *refs: True, scenarios=lambda: ["main"], stack=SimpleNamespace(names=["F.Cu", "B.Cu"]))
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
