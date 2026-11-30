"""EMC screening: return path under fast tracks and distance from IC power pins to their decoupling capacitors."""
import re

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge, unary_union

from ..geometry import _arc_points, _xy
from ..infer import HIGHSPEED, SIGNAL_BUS, last_component
from . import Check, Finding, Result, fmt, register
from .netpath import get_graph, window
from .parts import part_where
from .voltage_clear import _layer_geoms

SAMPLE_MM = 0.5
GROUND_NEAR_MM = 0.3
MIN_GAP_MM = 1.0
MAX_LISTED = 30
FAST_NAME = re.compile(r"CLK|CLOCK|SPI|USB|XTAL", re.I)
DECOUPLE_WARN_MM = 3.0
DECOUPLE_RADIUS_MM = 15.0
IC_LIB = re.compile(r"MCU|STM32|ESP32|ATMEGA|PIC\d|REGULATOR|AMPLIFIER|OPAMP|OP_AMP|MP\d{3}|LM\d|TL\d|OPA\d", re.I)


def _is_fast(ctx, net):
    kind = ctx.kind(net)
    last = last_component(net)
    return kind in ("highspeed", "switching") or (kind == "signal" and
                                                 (SIGNAL_BUS.match(last) or HIGHSPEED.search(last) or FAST_NAME.search(last)))


def _adjacent(ctx, layer):
    names = ctx.stack.names
    i = names.index(layer)
    return names[i + 1] if i + 1 < len(names) else names[i - 1] if i > 0 else None


def _runs(flags):
    """[(first, last)] index ranges of consecutive True values."""
    out, start = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def _fast_lines(ctx):
    """{(net, layer name): merged line geometry} of the tracks of fast nets."""
    by = {}
    names = dict(zip(ctx.stack.ids, ctx.stack.names))
    for t in ctx.board.GetTracks():
        if t.GetClass() == "PCB_VIA" or t.GetLayer() not in names or not _is_fast(ctx, t.GetNetname()):
            continue
        pts = _arc_points(t) if t.GetClass() == "PCB_ARC" else [_xy(t.GetStart()), _xy(t.GetEnd())]
        by.setdefault((t.GetNetname(), names[t.GetLayer()]), []).append(LineString(pts))
    return {k: linemerge(MultiLineString(v)) for k, v in by.items()}


def _return_path(ctx):
    nets = {n["name"] for n in ctx.merged["nets"] if n["kind"]["value"] == "ground"}
    has_pour = any(not z.GetIsRuleArea() and z.GetNetname() in nets for z in ctx.board.Zones())
    if not has_pour:
        return Result("info", "the board has no ground pour: the return path was not checked")
    lines = _fast_lines(ctx)
    if not lines:
        return Result("info", "no fast, switching or clock tracks found")
    geoms = _layer_geoms(ctx)
    ground = {}
    for layer, per in geoms.items():
        parts = [g for n, g in per.items() if n in nets]
        ground[layer] = unary_union(parts).buffer(GROUND_NEAR_MM) if parts else None
    findings, total = [], 0.0
    for (net, layer), geom in sorted(lines.items()):
        adj = _adjacent(ctx, layer)
        ctx.progress(f"Return path of {net} in {layer}")
        ref_geom = ground.get(adj)
        for line in (geom.geoms if hasattr(geom, "geoms") else [geom]):
            n = max(int(line.length / SAMPLE_MM), 1) + 1
            pts = [line.interpolate(min(i * SAMPLE_MM, line.length)) for i in range(n)]
            xs, ys = np.array([p.x for p in pts]), np.array([p.y for p in pts])
            covered = shapely.contains_xy(ref_geom, xs, ys) if ref_geom is not None else np.zeros(len(pts), bool)
            for a, b in _runs(~covered):
                length = (b - a) * SAMPLE_MM + SAMPLE_MM
                if length <= MIN_GAP_MM:
                    continue
                total += length
                m = (a + b) // 2
                findings.append(Finding(
                    "warning", f"{net} runs {fmt(length, 3)} mm in {layer} without ground copper under it on {adj} "
                    f"(near {fmt(xs[m], 4)}, {fmt(ys[m], 4)}): its return current has to detour",
                    {"x": round(float(xs[m]), 3), "y": round(float(ys[m]), 3), "layer": layer, "net": net},
                    [ctx.prov(f"kind of {net}", ctx.net(net)["kind"]["source"]), ctx.prov("ground nets", "inferred")],
                    {"length_mm": length, "adjacent": adj}))
    shown = findings[:MAX_LISTED]
    if len(findings) > MAX_LISTED:
        shown.append(Finding("info", f"... and {len(findings) - MAX_LISTED} more gaps"))
    summary = (f"{len(findings)} gaps over {fmt(total, 3)} mm in the reference plane under {len(lines)} fast tracks"
               if findings else f"every fast track has ground copper within {GROUND_NEAR_MM:g} mm under it")
    return Result("warn" if findings else "pass", summary + " (heuristic, never fails)", shown, [],
                  {"gaps": len(findings), "gap_mm": total})


# ---- decoupling ----
def _is_ic(ctx, ref):
    p = ctx.inferred.parts.get(ref)
    comp = ctx.netlist.components.get(ref)
    return bool(p and (p.role == "ic" or ref in ctx.inferred.regulators or IC_LIB.search(f"{p.lib} {p.value}")) or
                (comp and IC_LIB.search(comp.part)))


def _decoupling(ctx):
    caps_on = {}
    for ref, part in ctx.inferred.parts.items():
        if part.role == "capacitor":
            for p in ctx.facts["pads"]:
                if p["ref"] == ref and p["net"]:
                    caps_on.setdefault(p["net"], {}).setdefault(ref, []).append(p["id"])
    findings, rows = [], []
    for ref in sorted(ctx.netlist.components):
        if not _is_ic(ctx, ref):
            continue
        reg = ctx.inferred.regulators.get(ref)
        for pin, (net, _fn, ptype) in sorted(ctx.netlist.pins_of(ref).items()):
            if ptype != "power_in" or ctx.kind(net) != "power" or not (ctx.v_max(net) or 0) > 0:
                continue
            if reg and net == reg.vout_net:
                continue
            pads = [p for p in ctx.facts["pads"] if p["id"] == f"{ref}.{pin}"]
            if not pads:
                continue
            ctx.progress(f"Decoupling of {ref} pin {pin}")
            g = get_graph(ctx, net, window([(pads[0]["x"], pads[0]["y"])], DECOUPLE_RADIUS_MM + 1.0))
            d = g.dist(g.nodes(ctx.pads(pads[0]["id"])), DECOUPLE_RADIUS_MM)
            best = None
            for cap, ids in caps_on.get(net, {}).items():
                nodes = g.nodes([q for i in ids for q in ctx.pads(i)])
                if len(nodes) and np.isfinite(d[nodes]).any() and (best is None or d[nodes].min() < best[0]):
                    best = (float(d[nodes].min()), cap)
            where = part_where(ctx, ref) | {"x": pads[0]["x"], "y": pads[0]["y"], "net": net}
            prov = [ctx.prov(f"power pin {ref}.{pin} on {net}", "inferred"), ctx.v_prov(net)]
            if best is None:
                rows.append({"ref": ref, "pin": pin, "net": net, "cap": None, "distance_mm": None})
                findings.append(Finding("warning", f"{ref} pin {pin} ({net}): no decoupling capacitor within "
                                        f"{DECOUPLE_RADIUS_MM:g} mm along copper", where, prov))
                continue
            rows.append({"ref": ref, "pin": pin, "net": net, "cap": best[1], "distance_mm": best[0]})
            if best[0] > DECOUPLE_WARN_MM:
                findings.append(Finding("warning", f"{ref} pin {pin} ({net}): nearest capacitor {best[1]} is {fmt(best[0], 3)} mm away "
                                        f"along copper; aim for {DECOUPLE_WARN_MM:g} mm or less", where, prov, {"distance_mm": best[0]}))
    if not rows:
        return Result("info", "no IC power pins on power nets with a known voltage")
    far = [r for r in rows if r["distance_mm"] is None or r["distance_mm"] > DECOUPLE_WARN_MM]
    listing = ", ".join(f"{r['ref']}.{r['pin']} {r['cap']} {fmt(r['distance_mm'], 3)} mm" for r in rows if r["cap"])
    findings.append(Finding("info", "distance along copper to the nearest capacitor: " + (listing or "none found"), {}, []))
    return Result("warn" if far else "pass", f"{len(rows)} power pins checked, {len(far)} farther than {DECOUPLE_WARN_MM:g} mm "
                  f"from a capacitor (searched {DECOUPLE_RADIUS_MM:g} mm)", findings, [], {"rows": rows})


register(
    Check("emc.returnpath", "EMC", "Return path", [], _return_path),
    Check("emc.decoupling", "EMC", "Decoupling distance", ["schematic"], _decoupling),
)
