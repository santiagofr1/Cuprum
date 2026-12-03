"""Integrity checks that call kicad-cli: DRC with schematic parity, ERC and the fab rule set."""
import collections
import json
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


def _copy(project, tmp):
    dst = Path(tmp) / "p"
    shutil.copytree(project.dir, dst, ignore=IGNORE)
    return dst


def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return p.returncode, (p.stdout + p.stderr).strip()


def _drc_json(ctx, folder, parity, out):
    cmd = ["kicad-cli", "pcb", "drc", "--severity-all", "--refill-zones", "--format", "json", "-o", str(out)]
    if parity:
        cmd.append("--schematic-parity")
    code, text = _run(cmd + [str(folder / ctx.project.pcb.name)])
    if not out.exists():
        raise RuntimeError(f"kicad-cli drc failed: {text[-300:]}")
    return json.loads(out.read_text())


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


def _erc(ctx):
    ctx.progress("Running kicad-cli ERC")
    with tempfile.TemporaryDirectory() as tmp:
        folder = _copy(ctx.project, tmp)
        out = Path(tmp) / "erc.json"
        _run(["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(out),
              str(folder / ctx.project.sch.name)])
        if not out.exists():
            raise RuntimeError("kicad-cli erc produced no report")
        report = json.loads(out.read_text())
    prov = [ctx.prov("schematic", "declared")]
    findings, counts = [], collections.Counter()
    for sheet in report.get("sheets", []):
        for v in sheet.get("violations", []):
            if v.get("severity") not in SEV:
                continue
            f = _finding(v, prov)
            f.where = {"sheet": sheet.get("path", "/")}  # schematic coordinates are not board coordinates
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
