"""Reference plane of the tracks of the covered nets (signals.py): gaps they cross, how close they run to its edge, and
layer changes without a way for the return current to change plane too.

The reference of a net on a layer is the nearest copper layer of the stackup with a poured plane (a filled zone of a ground
or power net) under at least half of its tracks, else under the most of them. Holes of a plane smaller than ANTIPAD_MM are
antipads and artifacts of the fill, not gaps."""
import math

from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import linemerge, unary_union

from . import Finding, Result, fmt
from .signals import NONE_TEXT, covered, covered_text, kind_prov

ANTIPAD_MM = 3.0        # a hole in a plane smaller than this both ways is gone around
SLIT_MM = 0.05          # planes are closed over slits twice this wide: artifacts of the fill
MIN_GAP_MM = 0.5        # less of a track than this without plane under it is not a gap
VIA_AROUND_MM = 1.0     # around the own vias and through-hole pads of a net, past their copper, the plane is theirs to open
EDGE_RUN_MM = 2.0       # a track near the edge of the plane for less than this only passes by
NEAR_VIA_MM = 1.5       # how far from a via the plane it changes from is looked for


def _polygons(geom):
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


def _lines(geom, least):
    """The line pieces of `geom` of at least `least` mm."""
    parts = [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "LineString" and not g.is_empty]
    if len(parts) > 1:
        merged = linemerge(MultiLineString(parts))
        parts = list(getattr(merged, "geoms", [merged]))
    return [g for g in parts if g.length >= least]


def _small(ring):
    x0, y0, x1, y1 = ring.bounds
    return max(x1 - x0, y1 - y0) < ANTIPAD_MM


def _solid(geom):
    """A plane without its antipads and fill artifacts."""
    geom = geom.buffer(SLIT_MM, 4).buffer(-SLIT_MM, 4)
    return unary_union([Polygon(p.exterior, [r for r in p.interiors if not _small(r)]) for p in _polygons(geom)])


def plane_nets(ctx):
    return {n["name"] for n in ctx.merged["nets"] if n["kind"]["value"] in ("ground", "power")}


def planes(ctx):
    """({layer: plane}, {(layer, net): plane}) of the filled zones of ground and power nets."""
    if "planes" not in ctx.cache:
        nets = plane_nets(ctx)
        by = {}
        for z in ctx.board.zones:
            if z.net in nets:
                for layer, g in z.filled.items():
                    by.setdefault((layer, z.net), []).append(g)
        own = {k: _solid(unary_union(v)) for k, v in by.items()}
        layers = {}
        for layer in ctx.stack.names:
            found = [unary_union(v) for (name, _n), v in by.items() if name == layer]
            if found:
                layers[layer] = _solid(unary_union(found))
        ctx.cache["planes"] = (layers, own)
    return ctx.cache["planes"]


def _distance(ctx, a, b):
    i, j = sorted((ctx.stack.names.index(a), ctx.stack.names.index(b)))
    return sum(ctx.stack.gaps_mm[i:j])


def routes(ctx):
    """{(net, layer): (lines, width of the widest track, reference layer or None)} of the covered nets."""
    if "routes" not in ctx.cache:
        nets = covered(ctx)
        by = {}
        for t in ctx.board.tracks:
            if t.net in nets:
                by.setdefault((t.net, t.layer), []).append(t)
        layers = planes(ctx)[0]
        out = {}
        for (net, layer), tracks in sorted(by.items()):
            ctx.progress(f"Reference plane of {net} on {layer}")
            lines = _lines(MultiLineString([LineString(t.points) for t in tracks]), 1e-6)
            whole = MultiLineString(lines)
            others = sorted((n for n in layers if n != layer),
                            key=lambda n: (_distance(ctx, layer, n), ctx.stack.names.index(n)))
            share = {n: whole.intersection(layers[n]).length / max(whole.length, 1e-9) for n in others}
            ref = next((n for n in others if share[n] >= 0.5), None)
            if ref is None and any(share.values()):
                ref = max(others, key=share.get)
            out[net, layer] = (lines, max(t.width for t in tracks), ref)
        ctx.cache["routes"] = out
    return ctx.cache["routes"]


def _holes_of(ctx, net):
    """The copper around which a plane opens for the net itself: its vias and through-hole pads."""
    if ("antipads", net) not in ctx.cache:
        discs = [Point(v.x, v.y).buffer(max(v.diameter.values()) / 2 + VIA_AROUND_MM, 16)
                 for v in ctx.board.vias if v.net == net]
        discs += [Point(p.x, p.y).buffer(max(p.size) / 2 + VIA_AROUND_MM, 16)
                  for p in ctx.board.pads() if p.net == net and max(p.drill) > 0]
        ctx.cache["antipads", net] = unary_union(discs)
    return ctx.cache["antipads", net]


def _gaps(ctx, net, layer):
    """[piece of line] of the tracks of a net on a layer without their reference plane under them."""
    if ("gaps", net, layer) not in ctx.cache:
        lines, _width, ref = routes(ctx)[net, layer]
        out = []
        for line in lines:
            bare = line if ref is None else line.difference(planes(ctx)[0][ref])
            out += _lines(bare.difference(_holes_of(ctx, net)), MIN_GAP_MM)
        ctx.cache["gaps", net, layer] = out
    return ctx.cache["gaps", net, layer]


def _mid(piece):
    p = piece.interpolate(0.5, normalized=True)
    return round(p.x, 3), round(p.y, 3)


def _where(net, layer, at):
    return {"x": at[0], "y": at[1], "layer": layer, "net": net}


def _judged(ctx):
    """covered() without what the filter of the running check leaves out."""
    return {n: why for n, why in covered(ctx).items() if ctx.judges_net(n)}


def _intro(ctx, what):
    nets = _judged(ctx)
    return nets, f"{what} of {len(nets)} nets checked: {covered_text(nets)}"


def _ground_pour(ctx):
    nets = {n["name"] for n in ctx.merged["nets"] if n["kind"]["value"] == "ground"}
    return any(z.net in nets for z in ctx.board.zones)


def _nothing(ctx):
    """The result when there is nothing to check against a plane, else None."""
    if not _ground_pour(ctx):
        return Result("info", "the board has no ground pour: the reference plane was not checked")
    if not covered(ctx) or not routes(ctx):
        return Result("info", NONE_TEXT)
    return None


def return_path(ctx):
    """Tracks over a gap of their reference plane."""
    if early := _nothing(ctx):
        return early
    findings, count, total, unplaned = [], 0, 0.0, 0
    for (net, layer), (lines, _width, ref) in routes(ctx).items():
        if not ctx.judges_net(net):
            continue
        gaps = sorted(_gaps(ctx, net, layer), key=lambda g: (-g.length, _mid(g)))
        if not gaps:
            continue
        length = sum(g.length for g in gaps)
        at = _mid(gaps[0])
        count, total = count + len(gaps), total + length
        whole = MultiLineString(lines)
        share = 0.0 if ref is None else whole.intersection(planes(ctx)[0][ref]).length / max(whole.length, 1e-9)
        unplaned += share < 0.5
        if ref is None:
            text = (f"{net} on {layer}: {fmt(length, 3)} mm of track with no reference plane on any other layer "
                    f"(longest at {fmt(at[0], 4)}, {fmt(at[1], 4)}): its return current has no path under it")
        elif share < 0.5:
            text = (f"{net} on {layer}: {fmt(length, 3)} mm of track with no reference plane under it, the longest "
                    f"{fmt(gaps[0].length, 3)} mm at ({fmt(at[0], 4)}, {fmt(at[1], 4)}). There is no reference plane under most of it "
                    f"(the best, {ref}, covers {fmt(100 * share, 2)} %): pour one on the layer next to it")
        else:
            text = (f"{net} on {layer} crosses {len(gaps)} gap(s) of its reference plane on {ref}, {fmt(length, 3)} mm in total, "
                    f"the longest {fmt(gaps[0].length, 3)} mm at ({fmt(at[0], 4)}, {fmt(at[1], 4)}): its return current has to detour")
        findings.append(Finding("warning", text, _where(net, layer, at),
                                [kind_prov(ctx, net), ctx.prov("planes: filled zones of ground and power nets", "inferred")],
                                {"rule_id": f"plane_gap.{layer}", "nets": [net], "reference": ref, "gaps": len(gaps),
                                 "cause": "no_plane" if share < 0.5 else "gap",
                                 "length_mm": length, "longest_mm": gaps[0].length, "at": [list(_mid(g)) for g in gaps[:20]]}))
    findings.sort(key=lambda f: -f.data["length_mm"])
    nets, text = _intro(ctx, "tracks")
    why = f"; {unplaned} of them without a reference plane under most of their tracks" if unplaned else ""
    summary = (f"{count} gaps over {fmt(total, 3)} mm in the reference plane under the {text}{why}" if findings
               else f"no track leaves its reference plane: {text}")
    return Result("warn" if findings else "pass", summary + " (heuristic, never fails)", findings, [],
                  {"gaps": count, "gap_mm": total, "nets": nets})


def plane_edge(ctx):
    """Tracks over their plane but closer to its edge than [environment] plane_edge_mm."""
    if early := _nothing(ctx):
        return early
    margin = ctx.env("plane_edge_mm")
    findings, total, inner = [], 0.0, {}
    for (net, layer), (lines, width, ref) in routes(ctx).items():
        if ref is None or margin <= 0 or not ctx.judges_net(net):
            continue
        ctx.progress(f"Plane edge near {net} on {layer}")
        plane = planes(ctx)[0][ref]
        key = (ref, round(margin + width / 2, 4))
        if key not in inner:
            inner[key] = plane.buffer(-key[1], 8)
        # where the track crosses a gap it nears the edge too: that is the return path's to report
        skip = unary_union([_holes_of(ctx, net)] + [g.buffer(margin + width, 8) for g in _gaps(ctx, net, layer)])
        near = []
        for line in lines:
            near += _lines(line.intersection(plane).difference(inner[key]).difference(skip), EDGE_RUN_MM)
        if not near:
            continue
        near.sort(key=lambda g: (-g.length, _mid(g)))
        length, at = sum(g.length for g in near), _mid(near[0])
        total += length
        text = (f"{net} on {layer} runs {fmt(length, 3)} mm closer than {fmt(margin)} mm to the edge of its reference plane on "
                f"{ref} ({len(near)} stretch(es), the longest at {fmt(at[0], 4)}, {fmt(at[1], 4)})")
        findings.append(Finding("warning", text, _where(net, layer, at),
                                [kind_prov(ctx, net), ctx.env_prov("plane_edge_mm", "distance to the plane edge, mm:")],
                                {"rule_id": f"plane_edge.{layer}", "nets": [net], "reference": ref, "length_mm": length,
                                 "min_mm": margin, "at": [list(_mid(g)) for g in near[:20]]}))
    findings.sort(key=lambda f: -f.data["length_mm"])
    nets, text = _intro(ctx, "tracks")
    summary = (f"{fmt(total, 3)} mm of track closer than {fmt(margin)} mm to a plane edge: {text}" if findings
               else f"no track stays closer than {fmt(margin)} mm to a plane edge: {text}")
    return Result("warn" if findings else "pass", summary, findings, [], {"length_mm": total, "nets": nets})


# ---- layer changes ----
def _used_layers(ctx, via):
    """The layers on which a track of the net of `via` ends on it."""
    out = []
    for t in ctx.board.tracks:
        if t.net == via.net and t.layer in via.layers and t.layer not in out:
            reach = via.diameter[t.layer] / 2
            if any(math.dist(end, (via.x, via.y)) <= reach for end in (t.start, t.end)):
                out.append(t.layer)
    return sorted(out, key=ctx.stack.names.index)


def _net_at(ctx, layer, point):
    """The plane net of a layer at (or around) a point, or None."""
    found = [(g.distance(point), net) for (name, net), g in planes(ctx)[1].items() if name == layer]
    near = min(found, default=None)
    return near[1] if near and near[0] <= NEAR_VIA_MM else None


def _through(ctx, net, layers):
    """[(x, y)] of the vias and plated through-hole pads of a net that join all of `layers`."""
    out = [(v.x, v.y) for v in ctx.board.vias if v.net == net and set(layers) <= set(v.layers)]
    return out + [(p.x, p.y) for p in ctx.board.pads() if p.net == net and p.plated_hole and set(layers) <= set(p.layers)]


def _bridges(ctx, a, b):
    """[((x, y), ...) pads] of the capacitors with one pad on net `a` and the other on `b`."""
    out = []
    for fp in ctx.board.footprints:
        if fp.ref[:1] != "C" or not fp.ref[1:2].isdigit():
            continue
        if {a, b} <= {p.net for p in fp.pads}:
            out.append([(p.x, p.y) for p in fp.pads if p.net in (a, b)])
    return out


def _nearest_stitch(ctx, via, ref_a, ref_b):
    """(distance to the nearest way of the return current between the two planes or None, what was looked for)."""
    here = Point(via.x, via.y)
    a, b = _net_at(ctx, ref_a, here), _net_at(ctx, ref_b, here)
    if a is None or b is None:
        return None, None                   # no plane here: the return path check says so
    at = (via.x, via.y)
    if a == b:
        found = [math.dist(at, p) for p in _through(ctx, a, (ref_a, ref_b))]
        return min(found, default=math.inf), f"via of {a} between {ref_a} and {ref_b}"
    # the farther pad of a capacitor is how far the current has to go to use it
    found = [max(math.dist(at, p) for p in pads) for pads in _bridges(ctx, a, b)]
    return min(found, default=math.inf), f"capacitor between {a} and {b}"


def layer_change(ctx):
    """Vias of the covered nets where the reference plane changes with no via or capacitor nearby to carry the return."""
    if early := _nothing(ctx):
        return early
    reach = ctx.env("stitch_mm")
    nets = _judged(ctx)
    bad, checked = {}, 0
    for via in ctx.board.vias:
        if via.net not in nets:
            continue
        ctx.stop()
        refs = []
        for layer in _used_layers(ctx, via):
            if (via.net, layer) in routes(ctx):
                ref = routes(ctx)[via.net, layer][2]
                if ref and ref not in refs:
                    refs.append(ref)
        if len(refs) < 2:
            continue
        checked += 1
        for other in refs[1:]:
            dist, what = _nearest_stitch(ctx, via, refs[0], other)
            if dist is not None and dist > reach:
                bad.setdefault(via.net, []).append((dist, round(via.x, 3), round(via.y, 3), refs[0], other, what))
                break
    findings = []
    for net, hits in sorted(bad.items()):
        dist, x, y, a, b, what = max(hits, key=lambda h: (h[0], h[1], h[2]))
        nearest = f"the nearest is {fmt(dist, 3)} mm away" if math.isfinite(dist) else "there is none on the board"
        text = (f"{net}: {len(hits)} layer change(s) move its return current between the planes of {a} and {b} with no "
                f"stitching via or capacitor within {fmt(reach)} mm. Worst at ({fmt(x, 4)}, {fmt(y, 4)}): it takes a {what}, "
                f"{nearest}")
        findings.append(Finding("warning", text, {"x": x, "y": y, "net": net},
                                [kind_prov(ctx, net), ctx.env_prov("stitch_mm", "distance to a stitching via, mm:")],
                                {"rule_id": "layer_change", "nets": [net], "places": len(hits), "max_mm": reach,
                                 "at": [[h[1], h[2]] for h in hits[:20]]}))
    total = sum(len(h) for h in bad.values())
    text = f"{len(nets)} nets checked: {covered_text(nets)}"
    summary = (f"{total} of {checked} reference plane changes have no return via or capacitor within {fmt(reach)} mm; {text}"
               if findings else f"{checked} reference plane changes, each with its return path within {fmt(reach)} mm; {text}")
    return Result("warn" if findings else "pass", summary, findings, [], {"changes": checked, "without": total, "nets": nets})
