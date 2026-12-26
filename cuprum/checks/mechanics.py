"""Mechanics: height of the parts under the enclosure and under a heatsink, and the copper around mounting holes and screws."""
import re
import subprocess
import tempfile
from pathlib import Path

from shapely.geometry import Point, box
from shapely.ops import unary_union

from ..config import sink_of
from ..ingest.kicad_files import models
from ..model.settings import source_of
from . import Check, Finding, Result, filters, fmt, register
from .integrity import _copy
from .parts import listed, net_volts
from .voltage_clear import ADJACENT_MM, PROV, altitude_prov, required_mm, uncoated

HEIGHT_FIELD = "Cuprum_Height"
MODEL_TIMEOUT_S = 300
HEIGHT_TEXT = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(mm)?\s*$")
FLAT = re.compile(r"MountingHole|Fiducial", re.I)        # nothing is mounted on these: they need no height
HOLE = re.compile(r"MountingHole", re.I)
SIDES = {"front": "F", "back": "B"}


# ---- heights ----
def field_height(fields):
    """(mm or None, the text that could not be read or None) of the Cuprum_Height field."""
    text = fields.get(HEIGHT_FIELD)
    if not text or not text.strip():
        return None, None
    m = HEIGHT_TEXT.match(text)
    return (float(m.group(1).replace(",", ".")), None) if m else (None, text)


def _fitted(ctx):
    """{ref: footprint} of what can be tall: fitted, and not a hole or a fiducial unless it has a height."""
    out = {}
    for fp in ctx.board.footprints:
        comp = ctx.netlist.components.get(fp.ref)
        settings = ctx.declared.parts.get(fp.ref)
        given = settings is not None and settings.height_mm is not None
        if comp and comp.dnp or not fp.pads and fp.courtyard.is_empty:
            continue
        if not given and FLAT.search(fp.fpid):
            continue
        out[fp.ref] = fp
    return out


def _shape(fp):
    if not fp.courtyard.is_empty:
        return fp.courtyard
    copper = [g for p in fp.pads for g in p.shapes.values()]
    return box(*unary_union(copper).bounds) if copper else Point(fp.x, fp.y)


def _from_models(ctx, sides):
    """({ref: mm}, why nothing could be measured or None)."""
    project = ctx.project
    if project.is_snapshot:
        return {}, "a snapshot has no 3D models"
    if not ctx.has("kicad_cli"):
        return {}, "kicad-cli was not found"
    ctx.progress("Measuring the 3D models")
    with tempfile.TemporaryDirectory() as tmp:
        folder = _copy(project, Path(tmp))
        out = Path(tmp) / "board.glb"
        try:
            done = ctx.run_process(models.command(folder / project.pcb.name, out, sorted(sides)), MODEL_TIMEOUT_S)
            found = models.heights(out, sides)
        except subprocess.TimeoutExpired:
            return {}, f"the 3D export did not finish within {MODEL_TIMEOUT_S} s"
        except (OSError, ValueError, KeyError, IndexError):
            return {}, "kicad-cli could not export the 3D models"
    failed = models.failed(done.stdout + done.stderr)
    return {r: h for r, h in found.items() if r not in failed}, None


def heights(ctx, footprints):
    """({ref: (mm, source, where it comes from)}, {ref: why unknown}, try again later). The toml wins over the symbol field,
    and the 3D model is only measured for what neither says."""
    known, unknown, measure = {}, {}, {}
    for ref, fp in footprints.items():
        settings = ctx.declared.parts.get(ref)
        comp = ctx.netlist.components.get(ref)
        value, bad = field_height(comp.fields if comp else {})
        if settings is not None and settings.height_mm is not None:
            known[ref] = settings.height_mm, source_of(settings, "height_mm"), "cuprum.toml"
        elif value is not None:
            known[ref] = value, "field", f"field {HEIGHT_FIELD}"
        elif bad is not None:
            unknown[ref] = f"{HEIGHT_FIELD} '{bad}' is not a length in mm"
        else:
            measure[ref] = fp.side
    failed = None
    if measure:
        found, failed = _from_models(ctx, measure)
        for ref in measure:
            if ref in found:
                known[ref] = found[ref], "model", "3D model of the footprint"
            else:
                unknown[ref] = failed or "no height field and no 3D model that could be read"
    return known, unknown, bool(measure) and any(r in unknown for r in measure)


def _judge_zones(ctx, zones, what):
    """zones: [(name, label, side, area or None, limit or None, source of the limit, refs that do not count)]."""
    findings, rows, todo = [], [], {}
    footprints = _fitted(ctx)
    inside = []
    for zone in zones:
        _name, _label, side, area, _limit, _source, exempt = zone
        region = box(min(area[0], area[2]), min(area[1], area[3]), max(area[0], area[2]), max(area[1], area[3])) if area else None
        refs = [r for r, fp in footprints.items() if fp.side == SIDES[side] and r not in exempt and ctx.judges_part(r)
                and (region is None or _shape(fp).intersection(region).area > 1e-6)]
        inside.append(refs)
        todo.update((r, footprints[r]) for r in refs)
    known, unknown, again = heights(ctx, todo)
    incomplete = 0
    for (name, label, side, _area, limit, source, _exempt), refs in zip(zones, inside):
        if limit is None:
            incomplete += 1
            findings.append(Finding("warning", f"{label}: its height is not declared, so nothing in it is judged", {"refs": refs},
                                    [ctx.prov(f"height of {label}", "missing")]))
            continue
        for ref in refs:
            if ref not in known:
                continue
            mm, how, why = known[ref]
            rows.append({"zone": name, "ref": ref, "height_mm": mm, "limit_mm": limit, "from": why})
            if mm > limit + 1e-6:
                fp = footprints[ref]
                findings.append(Finding("error", f"{ref} is {fmt(mm, 4)} mm tall ({why}) and {label} leaves {fmt(limit, 4)} mm "
                                        f"over the {side}", {"x": round(fp.x, 3), "y": round(fp.y, 3), "refs": [ref]},
                                        [ctx.prov(f"height of {ref}", how), ctx.prov(f"height of {label}", source)],
                                        {"height_mm": mm, "limit_mm": limit}))
        missing = sorted(r for r in refs if r not in known)
        if missing:
            reasons = sorted({unknown[r] for r in missing})
            findings.append(Finding("warning", f"{label}: the height of {listed(missing)} is unknown ({'; '.join(reasons)}); "
                                    f"give it in [parts.REF] height_mm or a {HEIGHT_FIELD} field", {"refs": missing},
                                    [ctx.prov("part heights", "missing")]))
    errors = sum(f.severity == "error" for f in findings)
    lacking = {r for refs in inside for r in refs} - set(known)
    status = "fail" if errors else "warn" if lacking or incomplete else "pass"
    summary = f"{len(rows)} heights checked against {what}, {errors} too tall, {len(lacking)} parts of unknown height"
    if incomplete:
        summary += f", {incomplete} without a declared height"
    return Result(status, summary, findings, [], {"rows": rows, "unknown": sorted(lacking)} | ({"try_again": True} if again else {}))


def _height(ctx):
    zones = [(name, f"zone '{name}' of the enclosure", z.side or "front", z.area, z.max_height_mm, source_of(z, "max_height_mm"), ())
             for name, z in sorted(ctx.declared.enclosure.items())]
    if not zones:
        return Result("skipped", "no enclosure zone is declared ([enclosure.NAME]): heights are not checked")
    return _judge_zones(ctx, zones, f"{len(zones)} enclosure zones")


def _mounted_on(ctx, name):
    return {ref for ref in ctx.inferred.parts if sink_of(ctx.declared, ref) == name}


def _heatsink(ctx):
    zones = [(name, f"the area of heatsink '{name}'", s.side or "front", s.area, s.clear_height_mm, source_of(s, "clear_height_mm"),
              _mounted_on(ctx, name))
             for name, s in sorted(ctx.declared.heatsinks.items()) if s.area]
    if not zones:
        return Result("skipped", "no heatsink has a declared area ([heatsinks.NAME] area and clear_height_mm)")
    return _judge_zones(ctx, zones, f"{len(zones)} heatsink areas")


# ---- mounting holes and screw heads ----
def mounting_holes(ctx):
    """[(ref, pad)]: the widest drilled pad of each footprint that is a mounting hole or is named in [holes]."""
    out = []
    for fp in ctx.board.footprints:
        if HOLE.search(fp.fpid) or fp.ref in ctx.declared.holes:
            drilled = [p for p in fp.pads if max(p.drill) > 0]
            if drilled:
                out.append((fp.ref, max(drilled, key=lambda p: max(p.drill))))
    return sorted(out, key=lambda h: h[0])


def _screw(ctx, ref):
    """(head diameter or None, its source)."""
    for table in (ctx.declared.holes.get(ref), ctx.declared.mounting):
        if table is not None and table.head_mm is not None:
            return table.head_mm, source_of(table, "head_mm")
    return None, "missing"


def _screws(ctx):
    holes = mounting_holes(ctx)
    if not holes:
        return Result("info", "no mounting holes (MountingHole footprints, or references named in [holes])")
    mounting = ctx.declared.mounting
    chassis = mounting.chassis_v if mounting.chassis_v is not None else 0.0
    chassis_source = source_of(mounting, "chassis_v") if mounting.chassis_v is not None else "default"
    names = ctx.board.layer_names
    outer = {names[0], names[-1]}
    findings, rows, headless, unknown_nets = [], [], [], set()
    for ref, pad in holes:
        ctx.stop()
        head, head_source = _screw(ctx, ref)
        if head is None:
            headless.append(ref)
        own = pad.net if pad.net and not pad.net.startswith("unconnected-") else ""
        high, low = (net_volts(ctx, own), ctx.v_min(own) or 0.0) if own else (chassis, chassis)
        screw = [ctx.v_prov(own)] if own else [ctx.prov(f"screws at {fmt(chassis)} V", chassis_source)]
        centre, barrel = Point(pad.x, pad.y), max(pad.drill) / 2
        worst = {}          # net -> the layer with the lowest distance / requirement
        for layer in names:
            radius = max(barrel, (head or 0) / 2) if layer in outer else barrel
            what = "screw head" if layer in outer and head and head / 2 > barrel else "hole"
            for net, copper in ctx.board.copper_by_net(layer).items():
                if net == pad.net or not ctx.judges_net(net):
                    continue
                distance = max(0.0, centre.distance(copper) - radius)
                top = net_volts(ctx, net)
                if top is None or high is None:
                    if distance < ADJACENT_MM:
                        unknown_nets.add(net if top is None else own)
                    continue
                dv = max(abs(top - low), abs((ctx.v_min(net) or 0.0) - high))
                if dv <= 0:
                    continue
                need = required_mm(dv, uncoated(ctx) if layer in outer else "B1")   # under a screw the mask is not insulation
                if net not in worst or distance / need < worst[net][0]:
                    worst[net] = distance / need, distance, need, dv, layer, what
        for net, (_ratio, distance, need, dv, layer, what) in sorted(worst.items()):
            rows.append({"hole": ref, "net": net, "layer": layer, "distance_mm": distance, "required_mm": need, "delta_v": dv})
            if distance < need - 1e-3:
                findings.append(Finding("error",
                    f"{ref}: {net} is {fmt(distance, 3)} mm from the {what} in {layer} and with {fmt(dv)} V between them "
                    f"{fmt(need, 3)} mm are needed ({PROV}, uncoated)",
                    {"x": round(pad.x, 3), "y": round(pad.y, 3), "layer": layer, "net": net, "refs": [ref]},
                    [ctx.v_prov(net), *screw, ctx.prov(PROV, "default"), altitude_prov(ctx)]
                    + ([ctx.prov(f"screw head of {ref}", head_source)] if what == "screw head" else []),
                    {"distance_mm": distance, "required_mm": need, "delta_v": dv}))
    errors = len(findings)
    if headless:
        findings.append(Finding("warning", f"screw head of {listed(headless)} is not declared ([mounting] head_mm, or [holes.REF]): "
                                "only the hole itself is checked", {"refs": headless}, [ctx.prov("screw heads", "missing")]))
    for net in sorted(unknown_nets):
        findings.append(Finding("warning", f"voltage of {net} is missing: its distance to a mounting hole is not judged",
                                {"net": net}, [ctx.v_prov(net)]))
    status = "fail" if errors else "warn" if headless or unknown_nets else "pass"
    summary = (f"{len(holes)} mounting holes, {errors} distances to copper too small; screws of unconnected holes at "
               f"{fmt(chassis)} V")
    if headless:
        summary += f"; screw head unknown on {len(headless)}"
    if unknown_nets:
        summary += f"; {len(unknown_nets)} nets without a voltage next to a hole"
    return Result(status, summary, findings, [], {"rows": rows})


def _footprint_refs(ctx):
    return [fp.ref for fp in ctx.board.footprints]


def _copper_nets(ctx):
    return sorted(ctx.board.nets)


HEIGHT_INPUTS = ("board", "netlist", "settings.parts", "settings.mechanics", "project.files", "tool.kicad_cli")
register(
    Check("mechanics.height", "Mechanics", "Height against the enclosure", [], _height, inputs=HEIGHT_INPUTS, cost="slow",
          scope=filters.parts(_footprint_refs)),
    Check("mechanics.heatsink", "Mechanics", "Heatsink area", [], _heatsink, inputs=(*HEIGHT_INPUTS, "inferred"), cost="slow",
          scope=filters.parts(_footprint_refs)),
    Check("mechanics.screws", "Mechanics", "Mounting holes and screw heads", [], _screws,
          inputs=("board", "settings.nets", "settings.mechanics", "settings.insulation"), scope=filters.nets(_copper_nets)),
)
