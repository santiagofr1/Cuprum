"""Assembly checks: fiducials, test points on power and ground nets, courtyard overlaps, polarity marks on the silkscreen."""
import re

from shapely.strtree import STRtree

from . import Check, Finding, Result, filters, fmt, register
from .integrity import drc_courtyards
from .parts import cap_kind, part_where

FIDUCIAL = re.compile(r"^FID|Fiducial", re.I)
TESTPOINT = re.compile(r"^TP\d|TestPoint", re.I)
CONNECTOR_REF = re.compile(r"^(J|P|X|CN)\d")
OVERLAP_MIN_MM2 = 0.01
MAX_LISTED = 40


def _fiducials(ctx):
    count = {"F": 0, "B": 0}
    smd = {"F": 0, "B": 0}
    for fp in ctx.board.footprints:
        s = fp.side
        if FIDUCIAL.search(fp.ref) or FIDUCIAL.search(fp.fpid):
            count[s] += 1
        elif fp.smd:
            smd[s] += 1
    findings = [Finding("warning", f"{'front' if s == 'F' else 'back'} side has {smd[s]} SMD parts and {count[s]} fiducials; "
                        "machine assembly needs at least 2 (it does not matter for hand assembly)", {}, [ctx.prov("footprints", "declared")])
                for s in "FB" if smd[s] and count[s] < 2]
    summary = f"fiducials: front {count['F']}, back {count['B']}; SMD parts: front {smd['F']}, back {smd['B']}"
    return findings, summary, {"fiducials": count, "smd": smd}


def _probeable(ctx, net):
    for p in ctx.facts["pads"]:
        if p["net"] != net:
            continue
        fp = ctx.facts["footprints"].get(p["ref"], {})
        if TESTPOINT.search(p["ref"]) or TESTPOINT.search(fp.get("fpid", "")) or p["drill"] > 0 or \
                CONNECTOR_REF.match(p["ref"]) or "Connector" in fp.get("fpid", ""):
            return p["id"]
    return None


def _probed_nets(ctx):
    return [n for n in ctx.merged["nets"]
            if n["kind"]["value"] in ("power", "ground") and any(p["net"] == n["name"] for p in ctx.facts["pads"])]


def _test_points(ctx):
    findings, missing, ok = [], [], 0
    for n in _probed_nets(ctx):
        if not ctx.judges_net(n["name"]):
            continue
        if _probeable(ctx, n["name"]):
            ok += 1
            continue
        missing.append(n["name"])
        pads = [p for p in ctx.facts["pads"] if p["net"] == n["name"]]
        findings.append(Finding("warning", f"{n['name']} has no test point, through-hole pad or connector pin to probe",
                                {"x": pads[0]["x"], "y": pads[0]["y"], "net": n["name"], "layer": pads[0]["layers"][0] if pads[0]["layers"] else None},
                                [ctx.prov(f"kind of {n['name']}", n["kind"]["source"])]))
    return findings, f"{ok} power and ground nets can be probed, {len(missing)} cannot", {"missing": missing}


def _courtyards(ctx):
    items = []
    for fp in ctx.board.footprints:
        if not fp.courtyard.is_empty:
            items.append((fp.ref, fp.side, fp.courtyard))
    drc = drc_courtyards(ctx)
    seen_drc = {frozenset(refs) for refs, _x, _y in drc}
    findings, pairs = [], 0
    for side in "FB":
        group = [i for i in items if i[1] == side]
        tree = STRtree([g for _r, _s, g in group])
        for a, (ra, _sa, ga) in enumerate(group):
            for b in tree.query(ga, predicate="intersects"):
                if b <= a:
                    continue
                rb, _sb, gb = group[b]
                if not ctx.judges_part(ra, rb):
                    continue
                inter = ga.intersection(gb)
                if inter.area <= OVERLAP_MIN_MM2:
                    continue
                pairs += 1
                c = inter.centroid
                if frozenset((ra, rb)) in seen_drc or any(abs(x - c.x) < 1.0 and abs(y - c.y) < 1.0 for _r, x, y in drc):
                    continue
                findings.append(Finding("error", f"courtyards of {ra} and {rb} overlap by {fmt(inter.area, 3)} mm² on the "
                                        f"{'front' if side == 'F' else 'back'}", {"x": round(c.x, 3), "y": round(c.y, 3), "refs": [ra, rb]},
                                        [ctx.prov("footprint courtyards", "declared")], {"area_mm2": inter.area}))
    return findings, f"{pairs} overlapping courtyard pairs ({len(drc)} already reported by DRC)", {"pairs": pairs}


def _polarized(ctx):
    for fp in ctx.board.footprints:
        part = ctx.inferred.parts.get(fp.ref)
        if part and (part.role in ("diode", "led", "ic")
                     or part.role == "capacitor" and cap_kind(part) in ("electrolytic", "tantalum")):
            yield fp, part


def _polarity(ctx):
    findings, polarized = [], 0
    for fp, part in _polarized(ctx):
        ref = fp.ref
        if not ctx.judges_part(ref):
            continue
        polarized += 1
        if not fp.silkscreen:
            findings.append(Finding("warning", f"{ref} ({part.value}) has no polarity or pin 1 mark on the silkscreen",
                                    part_where(ctx, ref), [ctx.prov(f"role of {ref}", "inferred")]))
    return findings, f"{polarized} polarized parts, {len(findings)} without a silkscreen mark", {}


def _make(title_fn):
    def run(ctx):
        findings, summary, data = title_fn(ctx)
        shown = findings[:MAX_LISTED]
        if len(findings) > MAX_LISTED:
            shown.append(Finding("info", f"... and {len(findings) - MAX_LISTED} more"))
        sev = {f.severity for f in findings}
        status = "fail" if "error" in sev else "warn" if "warning" in sev else "pass"
        return Result(status, summary, shown, [], data)
    return run


def _testpoint_nets(ctx):
    return [n["name"] for n in _probed_nets(ctx)]


def _courtyard_parts(ctx):
    return [fp.ref for fp in ctx.board.footprints if not fp.courtyard.is_empty]


def _polarity_parts(ctx):
    return [fp.ref for fp, _part in _polarized(ctx)]


register(
    Check("assembly.fiducials", "Assembly", "Fiducials", [], _make(_fiducials), inputs=("board",)),
    Check("assembly.testpoints", "Assembly", "Test points", [], _make(_test_points), inputs=("board", "settings.nets"),
          scope=filters.nets(_testpoint_nets)),
    Check("assembly.courtyards", "Assembly", "Courtyard overlap", [], _make(_courtyards), inputs=("board", "drc"), scope=filters.parts(_courtyard_parts)),
    Check("assembly.polarity", "Assembly", "Polarity marks", ["schematic"], _make(_polarity), inputs=("board", "inferred"),
          scope=filters.parts(_polarity_parts)),
)
