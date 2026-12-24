"""Thermal reliefs: the spokes that were filled around each pad, whether enough of them arrived, and whether they carry
the current of the pad.

The spokes are measured on the filled copper, not taken from the settings: in a band inside the gap around the pad every
separate piece of copper of its net that goes from the pad outwards is one bridge, and its width is its area over the
depth of the band. A bridge of pour is a spoke; a track over the gap connects the pad too."""
from dataclasses import dataclass, field

from shapely.geometry import Point, box
from shapely.ops import unary_union

from ..solvers import dc
from ..solvers import width as W

from . import Check, Finding, Result, filters, fmt, register, worst_status
from .context import Context

WARN_RATIO = 0.8
INNER_MM = 0.02                 # the band starts this far from the pad ...
DEPTH = 0.8                     # ... and ends at this part of the gap, before the pour
SOLID_PART = 0.7                # pour over more of the band than this: there is no relief there
OBLIQUE = 1.45                  # a spoke that crosses the band at a slant measures wider, up to this: it is as set
MIN_BRIDGE_MM = 0.03            # narrower pieces are slivers of the fill
CARRIES_A = 1e-3
SHORT = "IPC-2221 is for long conductors, so on a spoke as short as the gap it is conservative"
KINDS = ("power", "ground", "switching")


@dataclass
class Bridge:
    layer: str
    width: float
    spoke: bool                 # of the pour; otherwise a track (or drawn copper)


@dataclass
class Relief:
    """One pad number of one part (all its pads of that number) that a pour joins with thermal relief on some layer."""
    id: str
    ref: str
    net: str
    x: float
    y: float
    plated: bool
    gaps: dict                              # layer with a relief -> gap, mm
    solid: bool = False                     # it is also joined without relief
    bridges: list = field(default_factory=list)
    vias: list = field(default_factory=list)       # drills of the vias in the pad

    @property
    def spokes(self):
        return [b for b in self.bridges if b.spoke]

    @property
    def gap(self):
        return min(self.gaps.values())


def _polygons(geom):
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


def _connect(pad, zone):
    """thermal, solid or none; None when the board does not say."""
    mode = pad.connect or zone.connect
    if mode == "tht":
        return "thermal" if pad.plated_hole else "solid"
    return mode


class _Board:
    def __init__(self, board):
        self.board = board
        self.zones, self._pour, self._tracks = {}, {}, {}
        for z in board.zones:
            for layer, g in z.filled.items():
                if z.net and not g.is_empty:
                    self.zones.setdefault((z.net, layer), []).append(z)
        for t in board.tracks:
            self._tracks.setdefault((t.net, t.layer), []).append((t, t.shape()))

    def pour(self, net, layer):
        if (net, layer) not in self._pour:
            self._pour[net, layer] = unary_union([z.filled[layer] for z in self.zones.get((net, layer), ())])
        return self._pour[net, layer]

    def relief(self, pads):
        """The Relief of the pads of one number, None when no pour joins them with thermal relief, "unknown" when a pour
        is there and how it joins them is not known."""
        first = pads[0]
        shapes = {layer: unary_union([p.shapes[layer] for p in pads if layer in p.shapes])
                  for layer in self.board.layer_names if any(layer in p.shapes for p in pads)}
        gaps, solid = {}, False
        for layer, shape in shapes.items():
            for zone in self.zones.get((first.net, layer), ()):
                mode = _connect(first, zone)
                if mode == "none" or not (zone.outline.is_empty or zone.outline.intersects(shape)):
                    continue
                gap = zone.gap if first.gap is None else first.gap
                reach = shape.buffer((gap if mode == "thermal" else 0.0) + 0.1)
                if not zone.filled[layer].intersects(reach):
                    continue
                if mode is None:
                    return "unknown"
                if mode == "solid" or gap * DEPTH <= 2 * INNER_MM or self._flooded(shape, gap, self.pour(first.net, layer)):
                    solid = True
                else:
                    gaps[layer] = min(gap, gaps.get(layer, gap))
        if not gaps:
            return None
        out = Relief(first.id, first.ref, first.net, first.x, first.y, any(p.plated_hole for p in pads), gaps, solid)
        widths = [z.spoke_width for layer in gaps for z in self.zones[first.net, layer]]
        set_width = first.spoke_width if first.spoke_width is not None else max(widths)
        for layer, shape in shapes.items():
            out.bridges += self._bridges(first.net, layer, shape, out.gaps.get(layer, out.gap), set_width)
        inside = unary_union(list(shapes.values()))
        out.vias = [v.drill for v in self.board.vias if v.net == first.net and inside.intersects(Point(v.x, v.y))]
        return out

    @staticmethod
    def _band(shape, gap):
        return shape.buffer(gap * DEPTH, 16).difference(shape.buffer(INNER_MM, 16))

    def _flooded(self, shape, gap, pour):
        band = self._band(shape, gap)
        return pour.intersection(band).area > SOLID_PART * band.area

    def _bridges(self, net, layer, shape, gap, set_width):
        x0, y0, x1, y1 = shape.bounds
        window = box(x0 - gap - 0.5, y0 - gap - 0.5, x1 + gap + 0.5, y1 + gap + 0.5)
        copper = self.board.copper(net, layer, pads=False, vias=False).intersection(window)
        if copper.is_empty:
            return []
        pour = self.pour(net, layer).intersection(window)
        band = self._band(shape, gap)
        near, far = shape.buffer(INNER_MM + 0.01, 16), shape.buffer(gap * DEPTH - 0.01, 16)
        crosses = lambda g: g.intersects(near) and not g.within(far)
        depth = gap * DEPTH - INNER_MM
        out = []
        for piece in _polygons(copper.intersection(band)):
            if not crosses(piece):
                continue
            width = piece.area / depth
            spoke = any(crosses(g) for g in _polygons(piece.intersection(pour)))
            tracks = [t.width for t, g in self._tracks.get((net, layer), ()) if g.intersection(piece).area > 0.5 * MIN_BRIDGE_MM * depth]
            if not spoke and tracks:
                width = min(width, max(tracks))
            elif spoke and not tracks and set_width < width <= OBLIQUE * set_width:
                width = set_width
            if width >= MIN_BRIDGE_MM:
                out.append(Bridge(layer, float(width), spoke))
        return out


def reliefs(board):
    """([Relief], [pad ids a pour is around without saying how it joins them]) of every pad number with a net."""
    geometry = _Board(board)
    groups = {}
    for p in board.pads():
        if p.number and p.net and p.kind != "npth" and any((p.net, layer) in geometry.zones for layer in p.shapes):
            groups.setdefault((p.id, p.net), []).append(p)
    found, unknown = [], []
    for (pad_id, _net), pads in sorted(groups.items()):
        r = geometry.relief(pads)
        if r == "unknown":
            unknown.append(pad_id)
        elif r:
            found.append(r)
    return found, unknown


# ---------------------------------------------------------------- what the spokes carry
def _capacity(ctx, relief, layers=None):
    """(A that the bridges and the vias of a pad carry by IPC-2221, ohm of the bridges across the gap; None without any).
    `layers`: only the copper of these."""
    dt = ctx.env("copper_rise_c")
    amps, siemens = 0.0, 0.0
    for b in relief.bridges:
        if layers is None or b.layer in layers:
            um = ctx.stack.copper_um[b.layer]
            amps += float(W.ipc_current(b.width, um, dt, ctx.k_ipc(b.layer)))
            gap = relief.gaps.get(b.layer, relief.gap)
            siemens += um * 1e-6 * b.width / (dc.RHO_CU * ctx.stack.rho_factor * gap)
    if layers is None:
        amps += sum(W.via_ipc_current(d, dt) for d in relief.vias)
    return amps, 1 / siemens if siemens else None


def _through(ctx, case, pad_id):
    """{layer: A} that a plated hole the case does not name takes from the copper of one layer and gives to another."""
    try:
        res = ctx.dc(case)
    except ValueError:
        return {}
    names, out = ctx.stack.names, {}
    for v in res.vias:
        if v["kind"] == "pad" and v["label"] == pad_id:
            flows = [0.0, *v["segments"], 0.0]
            for k, layer in enumerate(v["layers"]):
                out[layer] = max(out.get(layer, 0.0), abs(flows[k + 1] - flows[k]))
    return out


def _currents(ctx, found):
    """{pad id: (A, case, {layer: A} or None)}: the most each pad takes in a scenario. Pads named by the cases take what
    these say (None: all layers together); a plated hole they do not name, what the solver passes through it."""
    cases, out = ctx.cases(), {}
    for scenario in {c.scenario for c in cases}:
        named = {}
        for case in (c for c in cases if c.scenario == scenario):
            for inj in case.injections:
                if inj.pads:
                    amps, _case = named.get((inj.label, case.net), (0.0, case))
                    named[inj.label, case.net] = (amps + inj.amps, case)
        for r in found:
            if (r.id, r.net) in named:
                amps, case = named[r.id, r.net]
                best = (abs(amps), case, None)
            elif r.plated:
                best = (0.0, None, None)
                for case in (c for c in cases if c.scenario == scenario and c.net == r.net):
                    per = _through(ctx, case, r.id)
                    if per and max(per.values()) > best[0]:
                        best = (max(per.values()), case, per)
            else:
                continue
            if best[0] > CARRIES_A and best[0] > out.get((r.id, r.net), (0.0,))[0]:
                out[r.id, r.net] = best
    return out


def _say_bridges(bridges):
    spokes, tracks = [b for b in bridges if b.spoke], [b for b in bridges if not b.spoke]
    out = []
    for items, what in ((spokes, "spoke"), (tracks, "track")):
        if items:
            low, high = fmt(min(b.width for b in items), 2), fmt(max(b.width for b in items), 2)
            out.append(f"{len(items)} {what}{'s' if len(items) > 1 else ''} of {low if low == high else f'{low} to {high}'} mm")
    return " and ".join(out) or "nothing"


def _where(r, layer=None):
    return {"x": round(r.x, 3), "y": round(r.y, 3), "layer": layer or next(iter(r.gaps)), "net": r.net, "refs": [r.ref]}


def _starved(ctx, r, least):
    n = len(r.spokes)
    if r.solid or n >= least:
        return None
    other = [b for b in r.bridges if not b.spoke]
    layers = " and ".join(r.gaps)
    if not (n or other or r.vias):
        text = f"{r.id} ({r.net}): no spoke of its thermal relief in {layers} reaches the pour and nothing else connects it"
    else:
        also = [_say_bridges(other)] if other else []
        also += [f"{len(r.vias)} via{'s' if len(r.vias) > 1 else ''} in the pad"] if r.vias else []
        text = (f"{r.id} ({r.net}): starved thermal relief in {layers}, {n} spoke{'' if n == 1 else 's'} where the project asks for "
                f"{least}" + (f"; also connected by {' and '.join(also)}" if also else ""))
    return Finding("warning" if n or other or r.vias else "error", text, _where(r),
                   [ctx.prov(f"at least {least} spokes, from the project settings", "declared")],
                   {"rule_id": "relief.starved", "components": [r.id], "spokes": n, "min_spokes": least})


def _loaded(ctx, r, amps, case, per_layer):
    """(row, finding or None) of a pad with a known current."""
    if per_layer:           # the layers are in series: each takes its own share and has to carry it alone
        share = []
        for layer, a in per_layer.items():
            cap, ohms = _capacity(ctx, r, [layer])
            if layer in r.gaps and cap and a > CARRIES_A:
                share.append((a / cap, a, cap, ohms, layer))
        if not share:
            return None, None
        ratio, amps, cap, ohms, layer = max(share)
        bridges = [b for b in r.bridges if b.layer == layer]
    else:
        cap, ohms = _capacity(ctx, r)
        if not cap:
            return None, None
        ratio, layer, bridges = amps / cap, None, r.bridges
    drop = None if ohms is None else amps * ohms * 1e3
    row = {"pad": r.id, "net": r.net, "layers": [layer] if layer else sorted({b.layer for b in bridges}), "spokes": len(r.spokes),
           "widths_mm": [round(b.width, 3) for b in bridges], "amps": amps, "allowed_amps": cap, "ratio": ratio,
           "ohms": ohms, "drop_mv": drop, "case": case.name}
    if r.solid and not per_layer or ratio <= WARN_RATIO:
        return row, None
    added = "" if ohms is None else f"; they add {fmt(ohms * 1e3, 3)} mohm, {fmt(drop, 3)} mV"
    how = ", as the power tree shares it (equally between the pads of a terminal)" if case.why else ""
    through = " passing through its hole" if per_layer else ""
    text = (f"{r.id} ({r.net}): {fmt(amps, 3)} A{through} over {_say_bridges(bridges)}{f' in {layer}' if layer else ''}, which IPC-2221 "
            f"allows {fmt(cap, 3)} A at +{fmt(ctx.env('copper_rise_c'))} C ({fmt(ratio, 3)} x, case '{case.name}'{how}){added}. "
            f"{SHORT}. Connect the pad solid or widen its spokes")
    prov = ctx.case_prov(case, layer) + [ctx.env_prov("copper_rise_c", "allowed copper rise")]
    return row, Finding("error" if ratio > 1 else "warning", text, _where(r, layer), prov,
                        {"rule_id": "relief.capacity", "components": [r.id], **{k: row[k] for k in ("amps", "allowed_amps", "ratio", "ohms", "drop_mv")}})


def _no_current(ctx, found, currents):
    """One note per net whose pads with relief have no current to compare: the weakest of them and what it carries."""
    cased = {c.net for c in ctx.cases()}
    out = []
    for net in sorted({r.net for r in found}):
        if net not in cased and ctx.kind(net) not in KINDS:
            continue
        left = [(_capacity(ctx, r)[0], r.id, r) for r in found if r.net == net and not r.solid and (r.id, r.net) not in currents]
        left = [x for x in left if x[0]]
        if not left:
            continue
        cap, _id, r = min(left)
        many = f"{len(left)} pad{'s' if len(left) > 1 else ''} with thermal relief"
        if net in cased:
            why = f"{net}: {many} named by no current case, taken to draw no current of {'their' if len(left) > 1 else 'its'} own"
        else:
            why = f"{net}: no current is declared, so what its {many} take{'' if len(left) > 1 else 's'} is not known and nothing is compared"
        text = (f"{why}. The weakest, {r.id} ({_say_bridges(r.bridges)}), carries about {fmt(cap, 3)} A at "
                f"+{fmt(ctx.env('copper_rise_c'))} C. {SHORT}")
        prov = [ctx.copper_prov(layer) for layer in r.gaps] + [ctx.env_prov("copper_rise_c", "allowed copper rise")]
        out.append(Finding("info", text, _where(r), prov, {"rule_id": "relief.no_current", "components": [r.id], "allowed_amps": cap}))
    return out


def _reliefs(ctx: Context):
    ctx.progress("Measuring the thermal reliefs")
    found, unknown = reliefs(ctx.board)
    found = [r for r in found if ctx.judges_pin(r.ref, r.net)]
    if unknown and not found:
        return Result("skipped", "this snapshot was saved by an older Cuprum and does not say how its pours join the pads: save it again")
    if not found:
        return Result("info", "no pad is joined to a pour with thermal relief", data={"rows": []})
    least = ctx.board.min_spokes
    findings, rows = [], []
    starved = [f for f in (_starved(ctx, r, least) for r in found) if f]
    currents = _currents(ctx, found)
    for r in found:
        if (r.id, r.net) not in currents:
            continue
        ctx.stop()
        row, finding = _loaded(ctx, r, *currents[r.id, r.net])
        if row:
            rows.append(row)
        if finding:
            findings.append(finding)
    findings.sort(key=lambda f: (-round(f.data["ratio"], 3), f.data["components"]))
    findings = starved + findings + _no_current(ctx, found, currents)
    rows.sort(key=lambda r: (-round(r["ratio"], 3), r["pad"]))
    summary = f"{len(found)} thermal relief{'' if len(found) == 1 else 's'}, {len(starved)} starved; "
    if rows:
        summary += (f"{len(rows)} with a known current, worst {fmt(rows[0]['ratio'], 3)} x its spokes and tracks "
                    f"({rows[0]['pad']}; conservative on short spokes)")
    else:
        summary += "none with a known current"
    return Result(worst_status(findings), summary, findings, [], {"rows": rows, "reliefs": len(found)})


def _poured_pins(ctx):
    """The pads a pour of their net may join: those reliefs() measures."""
    poured = {(z.net, layer) for z in ctx.board.zones for layer, g in z.filled.items() if z.net and not g.is_empty}
    return [(p.ref, p.net, p.number) for p in ctx.board.pads()
            if p.number and p.net and p.kind != "npth" and any((p.net, layer) in poured for layer in p.shapes)]


register(Check("current.reliefs", "Current", "Thermal reliefs", [], _reliefs, corners=True, scope=filters.pins(_poured_pins),
               inputs=("board", "settings.stackup", "settings.environment", "settings.nets", "settings.currents", "dc")))
