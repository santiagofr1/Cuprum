"""Assembly checks: fiducials, test points on power and ground nets, courtyard overlaps, polarity marks on the silkscreen."""
import re
import sys

sys.path.append("/usr/lib/python3/dist-packages")
import pcbnew  # noqa: E402
from shapely.strtree import STRtree  # noqa: E402

from ..geometry import poly_set  # noqa: E402
from . import Check, Finding, Result, fmt, register  # noqa: E402
from .integrity import drc_courtyards  # noqa: E402
from .parts import cap_kind, part_where  # noqa: E402

FIDUCIAL = re.compile(r"^FID|Fiducial", re.I)
TESTPOINT = re.compile(r"^TP\d|TestPoint", re.I)
CONNECTOR_REF = re.compile(r"^(J|P|X|CN)\d")
OVERLAP_MIN_MM2 = 0.01
MAX_LISTED = 40


def _side(fp):
    return "B" if fp.IsFlipped() else "F"


def _fiducials(ctx):
    count = {"F": 0, "B": 0}
    smd = {"F": 0, "B": 0}
    for fp in ctx.board.GetFootprints():
        s = _side(fp)
        if FIDUCIAL.search(fp.GetReference()) or FIDUCIAL.search(fp.GetFPIDAsString()):
            count[s] += 1
        elif fp.GetAttributes() & pcbnew.FP_SMD:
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


def _test_points(ctx):
    findings, missing, ok = [], [], 0
    for n in ctx.merged["nets"]:
        if n["kind"]["value"] not in ("power", "ground") or not any(p["net"] == n["name"] for p in ctx.facts["pads"]):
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
    for fp in ctx.board.GetFootprints():
        s = _side(fp)
        poly = poly_set(fp.GetCourtyard(pcbnew.F_CrtYd if s == "F" else pcbnew.B_CrtYd))
        if not poly.is_empty:
            items.append((fp.GetReference(), s, poly))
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


def _polarity(ctx):
    findings, polarized = [], 0
    silk = {pcbnew.F_SilkS, pcbnew.B_SilkS}
    for fp in ctx.board.GetFootprints():
        ref = fp.GetReference()
        part = ctx.inferred.parts.get(ref)
        if part is None:
            continue
        pol = part.role in ("diode", "led", "ic") or (part.role == "capacitor" and cap_kind(part) in ("electrolytic", "tantalum"))
        if not pol:
            continue
        polarized += 1
        if not any(it.GetLayer() in silk for it in fp.GraphicalItems()):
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


register(
    Check("assembly.fiducials", "Assembly", "Fiducials", [], _make(_fiducials)),
    Check("assembly.testpoints", "Assembly", "Test points", [], _make(_test_points)),
    Check("assembly.courtyards", "Assembly", "Courtyard overlap", [], _make(_courtyards)),
    Check("assembly.polarity", "Assembly", "Polarity marks", ["schematic"], _make(_polarity)),
)
