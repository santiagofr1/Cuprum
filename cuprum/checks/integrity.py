"""Integrity checks that call kicad-cli: DRC with schematic parity, ERC and the fab rule set."""
import collections
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .. import fab_rules
from . import Check, Finding, Result, register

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


def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return p.returncode, (p.stdout + p.stderr).strip()


def _drc_json(ctx, folder, parity, out):
    cmd = ["kicad-cli", "pcb", "drc", "--severity-all", "--refill-zones", "--format", "json", "-o", str(out)]
    if parity:
        cmd.append("--schematic-parity")
    code, text = _run(cmd + [str(folder / ctx.project.pcb.name)])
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


def _drc_report(ctx):
    """JSON report of the board DRC (with schematic parity when there is a schematic), run once per run."""
    if "drc_report" not in ctx.cache:
        parity = ctx.project.sch is not None
        ctx.progress("Running kicad-cli DRC" + (" with schematic parity" if parity else ""))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                folder = _copy(ctx.project, tmp)
                ctx.cache["drc_report"] = _drc_json(ctx, folder, parity, Path(tmp) / "drc.json")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
            ctx.cache["drc_report"] = e
    if isinstance(ctx.cache["drc_report"], Exception):
        raise ctx.cache["drc_report"]
    return ctx.cache["drc_report"]


def drc_courtyards(ctx):
    """Courtyard overlaps DRC reports, whether or not the DRC check is selected; empty without kicad-cli or when DRC fails."""
    if "drc_courtyards" not in ctx.cache:
        items = []
        if ctx.has("kicad_cli"):
            try:
                items = _courtyard_items(_drc_report(ctx))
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
    report = _drc_report(ctx)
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
        _run(["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(out),
              str(folder / ctx.project.sch.name)])
        if not out.exists():
            raise RuntimeError("kicad-cli erc produced no report")
        report = project_relative(json.loads(out.read_text()), folder)
    prov = [ctx.prov("schematic", "declared")]
    findings, counts = [], collections.Counter()
    for sheet in report.get("sheets", []):
        for v in sheet.get("violations", []):
            if v.get("severity") not in SEV:
                continue
            f = _finding(v, prov)
            f.where = _erc_where(ctx, v, sheet.get("path", "/"))
            findings.append(f)
            counts[(v["severity"], v["type"])] += 1
    errors = sum(n for (s, _), n in counts.items() if s == "error")
    warnings = sum(n for (s, _), n in counts.items() if s == "warning")
    by_type = ", ".join(f"{t} x{n}" for (_, t), n in counts.most_common(6))
    return Result("fail" if errors else "warn" if warnings else "pass",
                  f"{errors} errors, {warnings} warnings" + (f" ({by_type})" if by_type else ""), findings, [], {})


def _fab_limits(ctx, fab):
    """(limits of fab_rules, provenance of the copper weight used per layer)."""
    stack = ctx.stack
    names = {ctx.board.GetStandardLayerName(i): n for i, n in zip(stack.ids, stack.names)}  # rules need F.Cu, not a renamed layer
    entries = {std: ctx.stackup_entry(n) for std, n in names.items()}
    lim = fab_rules.limits(fab, {std: e["value"] for std, e in entries.items()}, len(names))
    prov = [ctx.prov(f"copper {names[std]} {v['copper_um']:g} um ({v['oz']:g} oz): track {v['track_mm']:g} mm, "
                     f"spacing {v['space_mm']:g} mm", entries[std]["source"]) for std, v in lim["layers"].items()]
    return lim, prov


def _fab(ctx):
    fab = ctx.env("fab")
    lim, copper_prov = _fab_limits(ctx, fab)
    rules = (FAB_DIR / f"{fab}.kicad_dru").read_text() + fab_rules.rules_text(lim)
    ctx.progress(f"DRC against the {fab} fab rules")
    with tempfile.TemporaryDirectory() as tmp:
        folder = _copy(ctx.project, tmp)
        (folder / f"{ctx.project.pcb.stem}.kicad_dru").write_text(rules)   # replaces the project rules for this run only
        report = _drc_json(ctx, folder, False, Path(tmp) / "fab.json")
    prov = [ctx.env_prov("fab", "fab rule set"), ctx.prov(f"cuprum/fab/{fab}.kicad_dru + cuprum/fab_rules.py", "default")] + copper_prov
    findings, counts = [], collections.Counter()
    for _, v in _items(report):
        if "rule 'fab:" not in v.get("description", "") or v.get("severity") not in SEV:
            continue
        findings.append(_finding(v, prov))
        counts[v["type"]] += 1
    if not findings:
        return Result("pass", f"meets the {fab} fab rules", [], [], {"fab": fab, "limits": lim})
    summary = f"{len(findings)} violations of the {fab} rules (" + ", ".join(f"{t} x{n}" for t, n in counts.most_common(6)) + ")"
    return Result("fail" if any(f.severity == "error" for f in findings) else "warn", summary, findings, [],
                  {"fab": fab, "counts": dict(counts), "limits": lim})


register(
    Check("integrity.drc", "Integrity", "DRC + schematic parity", ["kicad_cli"], _drc),
    Check("integrity.erc", "Integrity", "ERC", ["kicad_cli", "schematic"], _erc),
    Check("integrity.fab", "Integrity", "Fab rules", ["kicad_cli"], _fab),
)
