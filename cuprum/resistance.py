"""Point to point resistance: 1 A between two ends of a net, solved like a current case (docs/DESIGN.md).

An end is a pad "REF.NUM" or a point "x,y,layer" (mm, the layer as the board names it). The first end is held at 0 V over its
copper and the 1 A enters evenly over the second one, so the resistance is the mean voltage there.
"""
import numpy as np
from shapely.geometry import Point
from shapely.ops import unary_union

from .checks.maps import POTENTIAL_STOPS, colorize, png_base64
from .config import load_declared, merged
from .solvers import dc

AMPS = 1.0
DENSITY_TOP = 99.0          # percentile the colour scale of the density ends at: the corners of a pad would hide the rest


def parse_end(board, text):
    """{label, net, pads, point, x, y, areas: {layer: copper where the current enters or leaves}} of an end."""
    text = str(text).strip()
    if "," in text:
        return _point(board, text)
    pads = [p for p in board.pads() if p.id == text and p.shapes]
    if not pads:
        raise ValueError(f"Unknown pad '{text}': give a pad as REF.NUM or a point as x,y,layer")
    net = next((p.net for p in pads if p.net), "")
    if not net:
        raise ValueError(f"Pad {text} is not on any net")
    pads = [p for p in pads if p.net == net]
    areas = {n: unary_union([p.shapes[n] for p in pads if n in p.shapes]) for n in board.layer_names}
    return dict(label=text, net=net, pads=pads, point=None, x=pads[0].x, y=pads[0].y,
                areas={n: a for n, a in areas.items() if not a.is_empty})


def _point(board, text):
    parts = [t.strip() for t in text.split(",")]
    try:
        x, y = float(parts[0]), float(parts[1])
        layer = parts[2]
        if len(parts) != 3 or not np.isfinite([x, y]).all():
            raise ValueError
    except (ValueError, IndexError):
        raise ValueError(f"'{text}' is not a point: write it as x,y,layer, in mm") from None
    if layer not in board.layer_names:
        raise ValueError(f"Unknown layer '{layer}' in '{text}': the copper layers are {', '.join(board.layer_names)}")
    at = Point(x, y)
    net = next((n for n, copper in board.copper_by_net(layer).items() if copper.buffer(1e-6).contains(at)), None)
    if net is None:
        raise ValueError(f"The point {text} is not on the copper of any net")
    return dict(label=f"({x:g}; {y:g}) {layer}", net=net, pads=[], point=(x, y, layer), x=x, y=y,
                areas={layer: at.buffer(dc.POINT_RADIUS_MM, 8).intersection(board.copper(net, layer))})


def solve(board, stack, a, b, triangles=True):
    """(end a, end b, DCResult of 1 A from b to a, ohms). Raises ValueError with a message for the user."""
    a, b = parse_end(board, a), parse_end(board, b)
    if a["net"] != b["net"]:
        raise ValueError(f"{a['label']} is on net {a['net']} and {b['label']} on net {b['net']}: both ends must be on the same net")
    if any(n in b["areas"] and area.intersects(b["areas"][n]) for n, area in a["areas"].items()):
        raise ValueError(f"{a['label']} and {b['label']} are the same point or overlap: there is no copper between them to measure")
    injections = [dc.Injection(e["label"], amps, e["pads"], e["point"]) for e, amps in ((a, -AMPS), (b, AMPS))]
    res = dc.solve(board, a["net"], injections, stack, triangles=triangles)
    far = next((d for d in res.drops if not d["ref"]), None)
    if far is None:
        raise ValueError(f"{a['label']} and {b['label']} are not connected by copper on net {a['net']}")
    return a, b, res, far["mv"] / 1000 / AMPS


def maps(res):
    """The current density and the voltage of the solve, a picture per layer with copper in it, bottom layer first."""
    live = [n for n in reversed(res.stack.names) if res.live[n].any()]
    fields = (("density", "Current density", "A/mm at 1 A", res.Js, POTENTIAL_STOPS),       # no red: nothing here is over a limit
              ("potential", "Voltage", "mV at 1 A", {n: res.V[n] * 1000 for n in live}, POTENTIAL_STOPS))
    bbox = [round(float(v), 4) for v in res.image_bbox()]
    out = []
    for kind, title, label, values, stops in fields:
        every = np.concatenate([values[n][res.live[n]] for n in live])
        low = 0.0 if kind == "density" else float(every.min())
        high = float(np.percentile(every, DENSITY_TOP)) if kind == "density" else float(every.max())
        for n in live:
            out.append(dict(id=kind, title=title, layer=n, bbox=bbox,
                            png_base64=png_base64(colorize(values[n], res.live[n], low, high, stops)),
                            colorbar=dict(min=low, max=high, label=label, unit=label.split()[0],
                                          stops=[[p, c] for p, c in stops])))
    return out


def of_project(project, board, facts, netlist, inferred, a, b):
    """solve() with the copper thickness and the mesh setting the checks use (nominal values)."""
    declared = load_declared(project)
    layers = merged(project, facts, netlist, inferred, declared)["stackup"]
    stack = dc.Stack.from_board(board, {s["layer"]: s["copper_um"]["value"] for s in layers}, facts["stackup"])
    return solve(board, stack, a, b, triangles=declared.run.get("mesh") != "grid")


def answer(a, b, res, ohms, maps_too=True):
    """What a client gets."""
    end = lambda e: {k: e[k] for k in ("label", "x", "y")}
    return {"net": a["net"], "a": end(a), "b": end(b), "ohms": ohms, "maps": maps(res) if maps_too else []}
