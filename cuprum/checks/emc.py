"""EMC screening: the routing of fast nets (reference plane in refplane.py, stubs and differential pairs in routing.py) and
the distance from IC power pins to their decoupling capacitors."""
import re

import numpy as np

from . import Check, Finding, Result, filters, fmt, register
from .netpath import get_graph, window
from .parts import part_where
from .refplane import layer_change, plane_edge, return_path
from .routing import differential_pairs, stubs
from .signals import covered, pairs

DECOUPLE_WARN_MM = 3.0
DECOUPLE_RADIUS_MM = 15.0
IC_LIB = re.compile(r"MCU|STM32|ESP32|ATMEGA|PIC\d|REGULATOR|AMPLIFIER|OPAMP|OP_AMP|MP\d{3}|LM\d|TL\d|OPA\d", re.I)


# ---- decoupling ----
def _is_ic(ctx, ref):
    p = ctx.inferred.parts.get(ref)
    comp = ctx.netlist.components.get(ref)
    return bool(p and (p.role == "ic" or ref in ctx.inferred.regulators or IC_LIB.search(f"{p.lib} {p.value}")) or
                (comp and IC_LIB.search(comp.part)))


def _power_pins(ctx):
    """(ref, net, pin) of the power input pins of the ICs, on a power net with a known voltage, that have a pad."""
    pads = {p["id"] for p in ctx.facts["pads"]}
    for ref in sorted(ctx.netlist.components):
        if not _is_ic(ctx, ref):
            continue
        reg = ctx.inferred.regulators.get(ref)
        for pin, (net, _fn, ptype) in sorted(ctx.netlist.pins_of(ref).items()):
            if ptype != "power_in" or ctx.kind(net) != "power" or not (ctx.v_max(net) or 0) > 0:
                continue
            if not (reg and net == reg.vout_net) and f"{ref}.{pin}" in pads:
                yield ref, net, pin


def _decoupling(ctx):
    caps_on = {}
    for ref, part in ctx.inferred.parts.items():
        if part.role == "capacitor":
            for p in ctx.facts["pads"]:
                if p["ref"] == ref and p["net"]:
                    caps_on.setdefault(p["net"], {}).setdefault(ref, []).append(p["id"])
    findings, rows = [], []
    for ref, net, pin in _power_pins(ctx):
        if not ctx.judges_pin(ref, net):
            continue
        pads = [p for p in ctx.facts["pads"] if p["id"] == f"{ref}.{pin}"]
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


def _planed_nets(ctx):
    return list(covered(ctx))


def _stub_nets(ctx):
    return [n for n, why in covered(ctx).items() if why != "switching node"]


def _pair_nets(ctx):
    return [n for a, b, _how in pairs(ctx)[0] for n in (a, b)]


PLANE = ("board", "netlist", "inferred", "settings.nets", "settings.stackup", "settings.environment")
ROUTING = ("board", "inferred", "settings.nets", "settings.environment")

register(
    Check("emc.returnpath", "EMC", "Return path", [], return_path, inputs=PLANE, scope=filters.nets(_planed_nets)),
    Check("emc.planeedge", "EMC", "Plane edge", [], plane_edge, inputs=PLANE, scope=filters.nets(_planed_nets)),
    Check("emc.layerchange", "EMC", "Reference plane changes", [], layer_change, inputs=PLANE, scope=filters.nets(_planed_nets)),
    Check("emc.stubs", "EMC", "Stubs", [], stubs, inputs=ROUTING + ("project.files", "drc"), scope=filters.nets(_stub_nets)),
    Check("emc.pairs", "EMC", "Differential pairs", [], differential_pairs, inputs=ROUTING, scope=filters.nets(_pair_nets)),
    Check("emc.decoupling", "EMC", "Decoupling distance", ["schematic"], _decoupling, inputs=("board", "netlist", "inferred", "settings.nets", "settings.stackup"),
          scope=filters.pins(_power_pins)),
)
