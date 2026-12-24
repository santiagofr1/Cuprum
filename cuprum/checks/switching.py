"""Switching converter layout: input-capacitor hot loop (area enclosed by the copper path) and switch node proximity."""
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import nearest_points

from . import Check, Finding, Result, filters, fmt, register
from .netpath import get_graph, window
from .parts import part_where
from .voltage_clear import _layer_geoms

LOOP_WARN_MM2 = 50.0
LOOP_FAIL_MM2 = 150.0
NODE_AREA_WARN_MM2 = 100.0
NEAR_MM = 5.0
WINDOW_MM = 12.0
MAX_INFO = 8


def switching_regulators(ctx):
    return [r for r in ctx.inferred.regulators.values() if r.type == "switching"]


def _pads(ctx, ref, pred):
    return [p for p in ctx.facts["pads"] if p["ref"] == ref and pred(p)]


def _input_caps(ctx, reg):
    """[(cap ref, vin pad id, gnd pad id, gnd net)] of capacitors between the regulator input net and a ground net."""
    out = []
    for ref, part in ctx.inferred.parts.items():
        if part.role != "capacitor":
            continue
        pads = [p for p in ctx.facts["pads"] if p["ref"] == ref]
        vin = [p for p in pads if p["net"] == reg.vin_net]
        gnd = [p for p in pads if ctx.kind(p["net"]) == "ground"]
        if vin and gnd:
            out.append((ref, vin[0]["id"], gnd[0]["id"], gnd[0]["net"]))
    return out


def _svg(points, color="#ffb020"):
    pts = " ".join(f"{x:.3f},{y:.3f}" for x, y in points)
    return (f'<polygon points="{pts}" fill="{color}" fill-opacity="0.28" stroke="none"/>'
            f'<polyline points="{pts} {points[0][0]:.3f},{points[0][1]:.3f}" fill="none" stroke="{color}" '
            f'stroke-width="0.18" stroke-linejoin="round" stroke-linecap="round"/>')


def _simplify(pts):
    return list(LineString(pts).simplify(0.02).coords) if len(pts) > 2 else pts


def hot_loop(ctx, reg, only_cap=None):
    """(Finding, overlay or None, row) for one switching regulator; `only_cap` forces the input capacitor (tests)."""
    ref = reg.ref
    vin_pads = _pads(ctx, ref, lambda p: p["net"] == reg.vin_net)
    gnd_pads = _pads(ctx, ref, lambda p: ctx.kind(p["net"]) == "ground")
    caps = [c for c in _input_caps(ctx, reg) if only_cap in (None, c[0])]
    where = part_where(ctx, ref)
    prov = [ctx.prov(f"input net of {ref}: {reg.vin_net}", "inferred")]
    if not (vin_pads and gnd_pads and caps):
        why = "no input capacitor found" if not caps else f"{ref} has no pad on {reg.vin_net} and on a ground net"
        return Finding("info", f"{why} for {ref}", where, prov), None, {"regulator": ref, "cap": None}
    box = window([(p["x"], p["y"]) for p in vin_pads + gnd_pads], WINDOW_MM)
    ctx.progress(f"Hot loop of {ref}: copper path to the input capacitor")
    gin = get_graph(ctx, reg.vin_net, box)
    pin_nodes = gin.nodes([q for p in vin_pads for q in ctx.pads(p["id"])])
    d = gin.dist(pin_nodes)
    best = None
    for cap, vin_id, gnd_id, gnd_net in caps:
        nodes = gin.nodes(ctx.pads(vin_id))
        if len(nodes) and np.isfinite(d[nodes]).any() and (best is None or d[nodes].min() < best[0]):
            best = (float(d[nodes].min()), cap, vin_id, gnd_id, gnd_net, nodes)
    if best is None:
        return Finding("info", f"no input capacitor found for {ref}: no capacitor between {reg.vin_net} and ground "
                       f"is connected to its input pin by copper within {WINDOW_MM:g} mm", where, prov), None, \
            {"regulator": ref, "cap": None}
    _, cap, _vin_id, gnd_id, gnd_net, cap_vin_nodes = best
    leg1 = gin.path(cap_vin_nodes, pin_nodes)
    gg = get_graph(ctx, gnd_net, box)
    reg_gnd = [q for p in gnd_pads if p["net"] == gnd_net for q in ctx.pads(p["id"])]
    leg2 = gg.path(gg.nodes(reg_gnd), gg.nodes(ctx.pads(gnd_id))) if reg_gnd else None
    prov.append(ctx.prov(f"input capacitor {cap}", "inferred"))
    if leg1 is None or leg2 is None:
        return Finding("info", f"hot loop of {ref} not measured: no copper path between {cap} and "
                       f"{'its input pin' if leg1 is None else 'its ground pin'}", where, prov), None, \
            {"regulator": ref, "cap": cap}
    pts = _simplify(leg1[1]) + _simplify(leg2[1])
    area = Polygon(pts).buffer(0).area if len(pts) >= 3 else 0.0
    length = leg1[0] + leg2[0]
    sev = "error" if area > LOOP_FAIL_MM2 else "warning" if area > LOOP_WARN_MM2 else "info"
    cx, cy = Polygon(pts).buffer(0).centroid.coords[0] if area > 0 else pts[0]
    msg = (f"hot loop of {ref} through {cap}: {fmt(area, 3)} mm² enclosed by {fmt(length, 3)} mm of copper "
           f"(input leg {fmt(leg1[0], 3)} mm, ground leg {fmt(leg2[0], 3)} mm); aim for below {LOOP_WARN_MM2:g} mm²")
    overlay = {"id": f"hotloop:{ref}", "title": f"Hot loop {ref}", "kind": "svg", "layer": "", "case": ref,
               "svg": _svg(pts), "points": [[round(x, 3), round(y, 3)] for x, y in pts], "bbox": list(Polygon(pts).bounds)}
    row = {"regulator": ref, "cap": cap, "area_mm2": area, "length_mm": length, "vin_leg_mm": leg1[0], "gnd_leg_mm": leg2[0]}
    return Finding(sev, msg, {"x": round(cx, 3), "y": round(cy, 3), "layer": where.get("layer"), "refs": [ref, cap]},
                   prov, {"area_mm2": area}), overlay, row


def _hot_loop(ctx):
    regs = [r for r in switching_regulators(ctx) if ctx.judges_part(r.ref)]
    if not regs:
        return Result("info", "no switching regulator found")
    findings, overlays, rows = [], [], []
    for reg in regs:
        f, o, row = hot_loop(ctx, reg)
        findings.append(f)
        rows.append(row)
        if o:
            overlays.append(o)
    worst = max((r.get("area_mm2", 0) for r in rows), default=0)
    measured = [r for r in rows if r.get("area_mm2") is not None]
    if not measured:
        return Result("info", "; ".join(f.message for f in findings), findings, overlays, {"loops": rows})
    status = "fail" if worst > LOOP_FAIL_MM2 else "warn" if worst > LOOP_WARN_MM2 else "pass"
    summary = ", ".join(f"{r['regulator']} {fmt(r['area_mm2'], 3)} mm² (via {r['cap']})" for r in measured)
    return Result(status, f"{summary}; warn above {LOOP_WARN_MM2:g} mm², fail above {LOOP_FAIL_MM2:g} mm²",
                  findings, overlays, {"loops": rows})


def _proximity(ctx):
    nets = ctx.merged["nets"]
    sw = [n["name"] for n in nets if n["kind"]["value"] == "switching"]
    analog = [n["name"] for n in nets if n["kind"]["value"] == "analog"]
    if not sw:
        return Result("info", "no switching net found")
    geoms = _layer_geoms(ctx)
    findings, rows, areas = [], [], []
    for s in sw:
        for layer, per in geoms.items():
            if s in per and per[s].area > 0 and ctx.judges_net(s):
                areas.append({"net": s, "layer": layer, "area_mm2": per[s].area})
        for a in analog:
            if not ctx.judges_net(s, a):
                continue
            best = None
            for l1, p1 in geoms.items():
                for l2, p2 in geoms.items():
                    if s in p1 and a in p2:
                        d = p1[s].distance(p2[a])
                        if best is None or d < best[0]:
                            best = (d, l1, l2, p1[s], p2[a])
            if best:
                rows.append({"switching": s, "analog": a, "distance_mm": best[0], "layers": [best[1], best[2]]})
                if best[0] < NEAR_MM:
                    pa, pb = nearest_points(best[3], best[4])
                    findings.append(Finding(
                        "warning", f"{a} is {fmt(best[0], 3)} mm from the switch node {s} ({best[2]} to {best[1]}); keep analog "
                        f"nets at least {NEAR_MM:g} mm away", {"x": round((pa.x + pb.x) / 2, 3), "y": round((pa.y + pb.y) / 2, 3),
                                                              "layer": best[1], "net": a, "refs": [s, a]},
                        [ctx.prov(f"kind of {a}", ctx.net(a)["kind"]["source"]), ctx.prov(f"kind of {s}", ctx.net(s)["kind"]["source"])],
                        {"distance_mm": best[0]}))
    rows.sort(key=lambda r: r["distance_mm"])
    near = len([f for f in findings])
    if rows and not near:
        listing = ", ".join(f"{r['analog']} {fmt(r['distance_mm'], 3)} mm" for r in rows[:MAX_INFO])
        findings.append(Finding("info", f"closest analog nets to the switch node: {listing}", {}, [ctx.prov("net kinds", "inferred")]))
    for a in areas:
        if a["area_mm2"] > NODE_AREA_WARN_MM2:
            findings.append(Finding("warning", f"switch node {a['net']} has {fmt(a['area_mm2'], 3)} mm² of copper in {a['layer']}: "
                                    f"more area radiates more electric field (warn above {NODE_AREA_WARN_MM2:g} mm²)",
                                    {"layer": a["layer"], "net": a["net"]}, [ctx.prov(f"copper of {a['net']}", "inferred")]))
    if areas:
        findings.append(Finding("info", "switch node copper: " + ", ".join(f"{a['net']} {a['layer']} {fmt(a['area_mm2'], 3)} mm²"
                                                                            for a in areas), {}, []))
    warn = any(f.severity == "warning" for f in findings)
    closest = f"; closest analog net {rows[0]['analog']} at {fmt(rows[0]['distance_mm'], 3)} mm" if rows else "; no analog nets"
    return Result("warn" if warn else "pass", f"{len(sw)} switch nodes, {near} analog nets closer than {NEAR_MM:g} mm{closest}",
                  findings, [], {"rows": rows, "areas": areas})


def _regulator_refs(ctx):
    return [r.ref for r in switching_regulators(ctx)]


def _noisy_and_quiet_nets(ctx):
    return [n["name"] for n in ctx.merged["nets"] if n["kind"]["value"] in ("switching", "analog")]


register(
    Check("switching.hotloop", "Switching", "Hot loop", ["schematic"], _hot_loop, inputs=("board", "inferred", "settings.nets", "settings.stackup"),
          scope=filters.parts(_regulator_refs)),
    Check("switching.proximity", "Switching", "Switch node proximity", ["schematic"], _proximity, inputs=("board", "inferred", "settings.nets", "settings.stackup"),
          scope=filters.nets(_noisy_and_quiet_nets)),
)
