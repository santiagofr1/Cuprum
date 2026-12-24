"""Integrity checks that call kicad-cli: DRC with schematic parity, ERC and the fab rule set."""
import collections
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from shapely.geometry import Point

from .. import fab_rules
from ..engine.registry import Artifact, register_artifact
from . import Check, Finding, Result, filters, fmt, register

FAB_DIR = Path(__file__).resolve().parent.parent / "fab"
IGNORE = shutil.ignore_patterns("*-backups", "cuprum-results", ".git", "fp-info-cache", "*.lck", "*.kicad_prl")
SEV = {"error": "error", "warning": "warning"}
LIB_TABLES = ("sym-lib-table", "fp-lib-table")
KIPRJMOD = re.compile(r"\$(\{KIPRJMOD\}|\(KIPRJMOD\))")
LIB_URI = re.compile(r'(\(uri\s+)("(?:[^"\\]|\\.)*"|[^\s()"]+)')
SHEET_FILE = re.compile(r'(\(property\s+"Sheet ?file"\s+)("(?:[^"\\]|\\.)*")')
ERC_SYMBOL = re.compile(r"^Symbol (\S+)")
ERC_TWO_NETS = re.compile(r"^Both (.+?) and (.+?) are attached")


def _repoint(path, pattern, root, base=None):
    """In the copied file `path`, rewrite the paths matched by group 2 of `pattern` that leave the project folder `root`
    into the original absolute ones. A path without ${KIPRJMOD} starts at `base`, and is left alone without one."""
    def new(m):
        raw = m.group(2)
        value = re.sub(r'\\(["\\])', r"\1", raw[1:-1]) if raw.startswith('"') else raw
        if not value or not (base or KIPRJMOD.search(value)):
            return m.group(0)
        target = Path(os.path.normpath(os.path.join(base or root, KIPRJMOD.sub(lambda _: str(root), value))))
        if os.path.isabs(value) or target.is_relative_to(root):
            return m.group(0)
        return m.group(1) + '"' + str(target).replace("\\", "\\\\").replace('"', '\\"') + '"'
    text = path.read_text(encoding="utf-8")
    changed = pattern.sub(new, text)
    if changed != text:
        path.write_text(changed, encoding="utf-8")


def _copy(project, tmp):
    """A copy of the project folder in `tmp` for kicad-cli and the analysers. What the project takes from outside its folder
    (${KIPRJMOD}/../ entries of the library tables, files of hierarchical sheets) keeps pointing at the originals."""
    dst = Path(tmp) / "p"
    shutil.copytree(project.dir, dst, ignore=IGNORE)
    for name in LIB_TABLES:
        if (dst / name).is_file():
            _repoint(dst / name, LIB_URI, project.dir)
    for sheet in dst.rglob("*.kicad_sch"):
        _repoint(sheet, SHEET_FILE, project.dir, project.dir / sheet.parent.relative_to(dst))
    return dst


def project_relative(value, folder):
    """`value` (a string, or JSON data holding strings) with the paths of the temporary copy at `folder` written from
    ${KIPRJMOD}: its random name would make the same finding look new and fixed on every run."""
    if isinstance(value, list):
        return [project_relative(v, folder) for v in value]
    if isinstance(value, dict):
        return {k: project_relative(v, folder) for k, v in value.items()}
    if not isinstance(value, str):
        return value
    for path, name in ((folder, "${KIPRJMOD}"), (folder.parent, "${KIPRJMOD}/..")):
        for form in dict.fromkeys((str(path.resolve()), str(path))):
            value = value.replace(form, name)
    return value


def _run(ctx, cmd):
    p = ctx.run_process(cmd, 600)
    return p.returncode, (p.stdout + p.stderr).strip()


def _drc_json(ctx, folder, parity, out):
    cmd = ["kicad-cli", "pcb", "drc", "--severity-all", "--refill-zones", "--format", "json", "-o", str(out)]
    if parity:
        cmd.append("--schematic-parity")
    code, text = _run(ctx, cmd + [str(folder / ctx.project.pcb.name)])
    if not out.exists():
        raise RuntimeError(f"kicad-cli drc failed: {project_relative(text, folder)[-300:]}")
    return project_relative(json.loads(out.read_text()), folder)


def _items(report):
    for kind in ("violations", "unconnected_items", "schematic_parity"):
        for v in report.get(kind, []):
            yield kind, v


def _courtyard_items(report):
    """[(refs, x, y)] of the courtyard overlaps DRC reported, so the assembly check does not repeat them."""
    out = []
    for _kind, v in _items(report):
        if v.get("type") in ("courtyards_overlap", "malformed_courtyard"):
            item = (v.get("items") or [{}])[0]
            pos = item.get("pos") or {}
            refs = [m for it in v.get("items", []) for m in re.findall(r"Footprint (\S+)", it.get("description", ""))]
            out.append((refs, pos.get("x", 1e9), pos.get("y", 1e9)))
    return out


def _drc_run(ctx, _arg):
    """JSON report of the board DRC (with schematic parity when there is a schematic)."""
    parity = ctx.project.sch is not None
    ctx.progress("Running kicad-cli DRC" + (" with schematic parity" if parity else ""))
    with tempfile.TemporaryDirectory() as tmp:
        return _drc_json(ctx, _copy(ctx.project, tmp), parity, Path(tmp) / "drc.json")


register_artifact(Artifact("drc", lambda ctx: [None] if ctx.has("kicad_files") and ctx.has("kicad_cli") else [],
                           lambda ctx, _arg: [ctx.input_key("project.files"), ctx.input_key("tool.kicad_cli")], _drc_run))


def drc_courtyards(ctx):
    """Courtyard overlaps DRC reports, whether or not the DRC check is selected; empty without kicad-cli or when DRC fails."""
    ctx.note("drc")
    if "drc_courtyards" not in ctx.cache:
        items = []
        if ctx.has("kicad_files") and ctx.has("kicad_cli"):
            try:
                items = _courtyard_items(ctx.artifact("drc"))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                pass            # the DRC check reports the failure when it is selected
        ctx.cache["drc_courtyards"] = items
    return ctx.cache["drc_courtyards"]


def _finding(v, prov):
    item = (v.get("items") or [{}])[0]
    pos = item.get("pos") or {}
    where = {}
    if pos:
        where = {"x": round(pos["x"], 3), "y": round(pos["y"], 3)}
    refs = [it.get("description", "") for it in v.get("items", [])]
    return Finding(SEV.get(v.get("severity"), "info"), f"{v.get('description', v.get('type'))}: {'; '.join(refs)}",
                   where, prov, {"type": v.get("type")})


def _drc(ctx):
    parity = ctx.project.sch is not None
    report = ctx.artifact("drc")
    prov = [ctx.prov("board design rules (.kicad_pro, .kicad_dru)", "declared")]
    findings, counts = [], collections.Counter()
    for kind, v in _items(report):
        if v.get("severity") not in SEV:
            continue
        findings.append(_finding(v, prov))
        counts[(v["severity"], v["type"])] += 1
    errors = sum(n for (s, _), n in counts.items() if s == "error")
    warnings = sum(n for (s, _), n in counts.items() if s == "warning")
    by_type = ", ".join(f"{t} x{n}" for (_, t), n in counts.most_common(6))
    status = "fail" if errors else "warn" if warnings else "pass"
    summary = f"{errors} errors, {warnings} warnings" + (f" ({by_type})" if by_type else "") + \
              ("" if parity else "; no schematic, parity not checked")
    return Result(status, summary, findings, [], {"counts": {f"{s}:{t}": n for (s, t), n in counts.items()}})


def _erc_where(ctx, v, sheet):
    """Where an ERC violation shows on the board: the footprints of the symbols it names and, for two names on one net, the
    first of them that is a board net. Its coordinates are on the schematic, so they are not kept."""
    where = {"sheet": sheet}
    texts = [it.get("description", "") for it in v.get("items", [])]
    symbols = [m.group(1) for m in map(ERC_SYMBOL.match, texts) if m]
    refs = [r for r in dict.fromkeys(symbols) if r in ctx.facts["footprints"]]     # power symbols have no footprint
    if refs:
        where["refs"] = refs
    names = ERC_TWO_NETS.match(v.get("description", "")) if v.get("type") == "multiple_net_names" else None
    for name in names.groups() if names else ():
        net = next((n for n in (name, sheet + name, "/" + name) if n in ctx.facts["nets"]), None)
        if net:
            where["net"] = net
            break
    return where


def _erc(ctx):
    ctx.progress("Running kicad-cli ERC")
    with tempfile.TemporaryDirectory() as tmp:
        folder = _copy(ctx.project, tmp)
        out = Path(tmp) / "erc.json"
        _run(ctx, ["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(out),
              str(folder / ctx.project.sch.name)])
        if not out.exists():
            raise RuntimeError("kicad-cli erc produced no report")
        report = project_relative(json.loads(out.read_text()), folder)
    prov = [ctx.prov("schematic", "declared")]
    findings, counts, seen = [], collections.Counter(), {}
    for sheet in report.get("sheets", []):
        for v in sheet.get("violations", []):
            if v.get("severity") not in SEV:
                continue
            f = _finding(v, prov)
            f.where = _erc_where(ctx, v, sheet.get("path", "/"))
            key = (v["type"], f.message, f.where.get("sheet"), tuple(f.where.get("refs", [])))
            if key in seen:                        # a symbol with several units is reported once per unit
                seen[key].data["times"] = seen[key].data.get("times", 1) + 1
                continue
            seen[key] = f
            findings.append(f)
            counts[(v["severity"], v["type"])] += 1
    for f in findings:
        if f.data.get("times"):
            f.message += f" (reported {f.data['times']} times, once per unit of the symbol)"
    errors = sum(n for (s, _), n in counts.items() if s == "error")
    warnings = sum(n for (s, _), n in counts.items() if s == "warning")
    by_type = ", ".join(f"{t} x{n}" for (_, t), n in counts.most_common(6))
    return Result("fail" if errors else "warn" if warnings else "pass",
                  f"{errors} errors, {warnings} warnings" + (f" ({by_type})" if by_type else ""), findings, [], {})


def _fab_limits(ctx, fab):
    """(limits of fab_rules, provenance of the copper weight used per layer)."""
    names = {l.std: l.name for l in ctx.board.layers}  # rules need F.Cu, not a renamed layer
    entries = {std: ctx.stackup_entry(n) for std, n in names.items()}
    lim = fab_rules.limits(fab, {std: e["value"] for std, e in entries.items()}, len(names))
    prov = [ctx.prov(f"copper {names[std]} {v['copper_um']:g} um ({v['oz']:g} oz): track {v['track_mm']:g} mm, "
                     f"spacing {v['space_mm']:g} mm", entries[std]["source"]) for std, v in lim["layers"].items()]
    return lim, prov


# DRC types the fab rules use that a project may have set to ignore: in the temporary copy they are on again
FAB_SEVERITIES = {"silk_over_copper": "warning", "hole_clearance": "error"}
ACTUAL = re.compile(r"actual (\d+(?:[.,]\d+)?)")
PAD_OF = re.compile(r"[Pp]ad(?: (\S+))?(?: \[[^\]]*\])? of (\S+)")


def _switch_on(pro):
    try:
        data = json.loads(pro.read_text(encoding="utf-8") or "{}")
        data.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rule_severities", {}).update(FAB_SEVERITIES)
    except (OSError, ValueError, AttributeError):
        return                          # KiCad decides what to do with it
    pro.write_text(json.dumps(data), encoding="utf-8")


def _silk_findings(violations, prov):
    """One finding per footprint whose pads have silkscreen too close, instead of one per stroke and pad."""
    groups = collections.defaultdict(list)
    for v in violations:
        items = v.get("items") or []
        found = [(m.group(2), it) for it in items if (m := PAD_OF.search(it.get("description", "")))]
        ref, item = found[0] if found else ("", items[-1] if items else {})
        actual = ACTUAL.search(v.get("description", ""))
        groups[ref].append((float(actual.group(1).replace(",", ".")) if actual else 0.0, item.get("pos") or {}, v))
    out = []
    for ref, hits in sorted(groups.items()):
        gap, pos, worst = min(hits, key=lambda h: h[0])
        name = ref or "vias and mask drawings"
        near = "over an opening" if gap <= 0 else f"{fmt(gap)} mm from one"
        where = {"x": round(pos["x"], 3), "y": round(pos["y"], 3)} if pos else {}
        if ref:
            where["refs"] = [ref]
        limit = re.search(r"clearance (\d+(?:[.,]\d+)?) mm", worst.get("description", ""))
        least = fmt(float(limit.group(1).replace(",", "."))) if limit else "?"
        text = (f"{name}: silkscreen closer than {least} mm to its solder mask openings in {len(hits)} place(s), "
                f"the worst {near} (rule 'fab: silkscreen to pad')")
        out.append(Finding("warning", text, where, prov, {"type": "silk_over_copper", "rule_id": "fab.silk",
                                                          "components": [ref] if ref else [], "places": len(hits)}))
    return out


def _fab(ctx):
    fab = ctx.env("fab")
    lim, copper_prov = _fab_limits(ctx, fab)
    rules = (FAB_DIR / f"{fab}.kicad_dru").read_text() + fab_rules.rules_text(lim)
    ctx.progress(f"DRC against the {fab} fab rules")
    with tempfile.TemporaryDirectory() as tmp:
        folder = _copy(ctx.project, tmp)
        (folder / f"{ctx.project.pcb.stem}.kicad_dru").write_text(rules)   # replaces the project rules for this run only
        _switch_on(folder / f"{ctx.project.pcb.stem}.kicad_pro")
        report = _drc_json(ctx, folder, False, Path(tmp) / "fab.json")
    prov = [ctx.env_prov("fab", "fab rule set"), ctx.prov(f"cuprum/fab/{fab}.kicad_dru + cuprum/fab_rules.py", "default")] + copper_prov
    findings, counts, silk = [], collections.Counter(), []
    for _, v in _items(report):
        if "rule 'fab:" not in v.get("description", "") or v.get("severity") not in SEV:
            continue
        if v["type"] in ("silk_overlap", "silk_edge_clearance"):    # the fabs publish the distance to pads only
            continue
        if v["type"] == "silk_over_copper":
            silk.append(v)
            continue
        findings.append(_finding(v, prov))
        counts[v["type"]] += 1
    grouped = _silk_findings(silk, prov)
    findings += grouped
    if grouped:
        counts["silk_over_copper"] = len(silk)
    unchecked = fab_rules.unchecked(fab, len(ctx.board.layers))
    unknown = f"; not checked, {fab} publishes no value: {', '.join(unchecked)}" if unchecked else ""
    guessed = [n for n in ctx.stack.names if ctx.stackup_entry(n)["source"] == "default"]
    assumed = (f"; copper weight assumed on {', '.join(guessed)} ({fmt(ctx.stackup_entry(guessed[0])['value'])} um: neither "
               "in the board stackup nor declared), and heavier copper has stricter limits" if guessed else "")
    data = {"fab": fab, "limits": lim, "unchecked": unchecked}
    if not findings:
        return Result("info" if unchecked else "pass", f"meets the {fab} fab rules{assumed}{unknown}", [], [], data)
    summary = f"{len(findings)} violations of the {fab} rules (" + ", ".join(f"{t} x{n}" for t, n in counts.most_common(6)) + ")"
    return Result("fail" if any(f.severity == "error" for f in findings) else "warn", summary + assumed + unknown, findings, [],
                  {**data, "counts": dict(counts)})


SQUARE_COS = 0.05          # |cos| below this is a right angle; cos above it, an acute one
CHAMFER_COS = (0.69, 0.73)   # about 45 degrees: how a branch leaves a straight track when the tee is chamfered
STRAIGHT_COS = -0.999


def _cos(a, b):
    size = math.hypot(*a) * math.hypot(*b)
    return (a[0] * b[0] + a[1] * b[1]) / size if size else -1


NM = 1e6               # per mm: KiCad works in whole nanometres, and the ends of two tracks that meet are the same there


def _nm(point):
    return tuple(round(v * NM) for v in point)


def _joints(tracks):
    """{(net, layer, x, y): [vector of every leg leaving that point]}. A track that ends on the middle of another one
    of its net and layer splits it there."""
    joints, groups = collections.defaultdict(list), collections.defaultdict(list)
    for t in tracks:
        a, b = _nm(t.start), _nm(t.end)
        groups[(t.net, t.layer)].append((a, b, t.width * NM / 2))
        for p, q in ((a, b), (b, a)):
            joints[(t.net, t.layer, *p)].append((q[0] - p[0], q[1] - p[1]))
    for (net, layer, x, y), legs in joints.items():
        for (ax, ay), (bx, by), half in groups[(net, layer)]:
            dx, dy = bx - ax, by - ay
            length = math.hypot(dx, dy)
            if not length:
                continue
            along = ((x - ax) * dx + (y - ay) * dy) / length
            if half < along < length - half and abs((x - ax) * dy - (y - ay) * dx) / length <= half:
                legs += [(-dx * along / length, -dy * along / length),
                         (dx * (1 - along / length), dy * (1 - along / length))]
    return joints


def _kinds(legs):
    """The kinds of corner among the legs of a joint, each once. Legs on top of each other make no angle."""
    straight = [any(_cos(a, b) < STRAIGHT_COS for b in legs) for a in legs]      # part of a track that goes through
    slanted = lambda c: CHAMFER_COS[0] < abs(c) < CHAMFER_COS[1]
    chamfer = [not straight[i] and any(s and slanted(_cos(a, b)) for b, s in zip(legs, straight))
               for i, a in enumerate(legs)]                                      # leaves a through track at 45 degrees
    found = set()
    for i, a in enumerate(legs):
        for j in range(i + 1, len(legs)):
            cos = _cos(a, legs[j])
            if cos <= -SQUARE_COS or cos > -STRAIGHT_COS:
                continue
            if cos <= SQUARE_COS:
                if not (chamfer[i] and chamfer[j]):
                    found.add("right")
            elif not (straight[i] != straight[j] and CHAMFER_COS[0] < cos < CHAMFER_COS[1]):
                found.add("acute")
    return sorted(found)


ON_LINE = 1e3          # nm: how far off a straight line the end of a track on it may be
MIN_OVERLAP = 1e4      # nm


def track_overlaps(tracks):
    """[(net, layer, x, y)] of the middle of every stretch where two straight tracks of one net and layer lie on the
    same line."""
    groups = collections.defaultdict(list)
    for t in tracks:
        a, b = _nm(t.start), _nm(t.end)
        if a != b:
            groups[(t.net, t.layer)].append((a, b))
    out = []
    for (net, layer), segments in sorted(groups.items()):
        for i, first in enumerate(segments):
            for second in segments[i + 1:]:
                long, short = (first, second) if math.dist(*first) >= math.dist(*second) else (second, first)
                (ax, ay), (bx, by) = long
                dx, dy = bx - ax, by - ay
                length = math.hypot(dx, dy)
                if any(abs((x - ax) * dy - (y - ay) * dx) / length > ON_LINE for x, y in short):
                    continue
                lo, hi = sorted(((x - ax) * dx + (y - ay) * dy) / length for x, y in short)
                lo, hi = max(lo, 0), min(hi, length)
                if hi - lo > MIN_OVERLAP:
                    mid = (lo + hi) / 2 / length
                    out.append((net, layer, ax + dx * mid, ay + dy * mid))
    return out


PAD_EDGE_MM = 0.005    # pad polygons are drawn inside the round edges by up to this much


def track_corners(board):
    """[(kind "right" | "acute" | "overlap", net name, layer name, x, y)]: where straight tracks of one net and layer
    meet at 90 degrees or less outside pads and vias (a branch at 45 degrees off a track that goes through is not one),
    and where they lie on top of each other."""
    tracks = [t for t in board.tracks if t.mid is None]
    vias = {_nm((v.x, v.y)) for v in board.vias}
    pads = collections.defaultdict(list)
    for p in board.pads():
        for name, shape in p.shapes.items():
            pads[(p.net, name)].append(shape)
    out = []
    for (net, layer, x, y), legs in sorted(_joints(tracks).items()):
        kinds = _kinds(legs)
        if not kinds or (x, y) in vias or any(s.dwithin(Point(x / NM, y / NM), PAD_EDGE_MM) for s in pads[(net, layer)]):
            continue
        out += [(kind, net, layer, x / NM, y / NM) for kind in kinds]
    return out + [("overlap", net, layer, x / NM, y / NM)
                  for net, layer, x, y in track_overlaps(tracks)]


CORNER_TEXT = {"right": "90 degree corner in a track", "acute": "acute angle in a track",
               "overlap": "tracks lying on top of each other"}


def _angles(ctx):
    corners = [c for c in track_corners(ctx.board) if ctx.judges_net(c[1])]
    findings = [Finding("warning", f"{CORNER_TEXT[kind]} of {net} on {layer} at ({fmt(x, 5)}, {fmt(y, 5)})",
                        {"x": round(x, 3), "y": round(y, 3), "layer": layer, "net": net}, [ctx.prov("tracks of the board", "declared")])
                for kind, net, layer, x, y in corners]
    count = collections.Counter(c[0] for c in corners)
    summary = (f"{count['right']} corners at 90 degrees, {count['acute']} acute angles, {count['overlap']} overlapping tracks"
               if corners else "no corners at 90 degrees or less and no overlapping tracks")
    return Result("warn" if corners else "pass", summary, findings, [], {k: count[k] for k in CORNER_TEXT})


def _stackup(ctx):
    board_um = ctx.facts["stackup"]["copper_um"]
    findings = []
    for name in ctx.stack.names:
        used, own = ctx.stackup_entry(name), board_um.get(name)
        if used["source"] == "what-if":
            continue                # it differs from the board on purpose
        if own is None:
            text = (f"the board file has no stackup for {name}: Cuprum uses {fmt(used['value'])} um ({used['source']}). "
                    "The fab cannot read it from the project: set it in Board Setup or ask for that copper weight when ordering")
        elif abs(used["value"] - own) > 0.05 * own:
            text = (f"{name} is declared as {fmt(used['value'])} um but the board stackup says {fmt(own)} um: "
                    "correct one of them, and check the copper weight of the order")
        else:
            continue
        findings.append(Finding("warning", text, {"layer": name}, [ctx.copper_prov(name)]))
    if not findings:
        return Result("pass", "the board stackup gives the copper thickness used", [])
    return Result("warn", f"copper thickness missing from the board stackup or different from it on "
                          f"{len(findings)} layer(s)", findings)


def _track_nets(ctx):
    return sorted({t.net for t in ctx.board.tracks if t.net})


register(
    Check("integrity.drc", "Integrity", "DRC + schematic parity", ["kicad_files", "kicad_cli"], _drc, inputs=("project.files", "drc")),
    Check("integrity.erc", "Integrity", "ERC", ["kicad_files", "kicad_cli", "schematic"], _erc, cost="slow",
          inputs=("project.files", "tool.kicad_cli", "board")),
    Check("integrity.fab", "Integrity", "Fab rules", ["kicad_files", "kicad_cli"], _fab, cost="slow",
          inputs=("project.files", "tool.kicad_cli", "board", "settings.environment", "settings.stackup")),
    Check("integrity.angles", "Integrity", "Track angles", [], _angles, inputs=("board",), scope=filters.nets(_track_nets)),
    Check("integrity.stackup", "Integrity", "Stackup", [], _stackup, inputs=("board", "settings.stackup")),
)
