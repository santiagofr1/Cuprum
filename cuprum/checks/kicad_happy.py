"""EMC screening with the kicad-happy analysers, when installed. Everything runs in a temporary copy of the project."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import Check, Finding, Result, register
from .integrity import _copy, project_relative
from .parts import part_where

TIMEOUT_S = 120
SOURCE = "kicad-happy (heuristic)"
MAX_FINDINGS = 60


def skills_dir():
    """Newest `.../kicad-happy/<version>/skills` folder of the Claude plugin cache, or None."""
    root = Path("~/.claude/plugins/cache/kicad-happy/kicad-happy").expanduser()
    found = [p for p in root.glob("*/skills") if p.is_dir()] if root.exists() else []
    key = lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", p.parent.name)]
    return max(found, key=key) if found else None


def _run(cmd, cwd):
    p = subprocess.run([sys.executable, *map(str, cmd)], cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT_S)
    return p.returncode


def analyse(skills, pcb, sch, work):
    """Run the three analysers with cwd = work (they write `analysis/` folders next to it). Returns the EMC JSON."""
    out = work.parent
    steps = [(skills / "kicad/scripts/analyze_schematic.py", sch, "--output", out / "sch.json"),
             (skills / "kicad/scripts/analyze_pcb.py", pcb, "--full", "--output", out / "pcb.json")]
    for script, src, *flags in steps:
        _run([script, src, *flags], work)
    _run([skills / "emc/scripts/analyze_emc.py", "--schematic", out / "sch.json", "--pcb", out / "pcb.json",
          "--stage", "layout", "--output", out / "emc.json"], work)
    emc = out / "emc.json"
    if not emc.exists():
        raise RuntimeError("the kicad-happy EMC analyser produced no output")
    return json.loads(emc.read_text())


def _where(ctx, item):
    for key in ("position", "location", "pos"):
        pos = item.get(key)
        if isinstance(pos, dict) and "x" in pos and "y" in pos:
            return {"x": round(float(pos["x"]), 3), "y": round(float(pos["y"]), 3)}
        if isinstance(pos, (list, tuple)) and len(pos) >= 2:
            return {"x": round(float(pos[0]), 3), "y": round(float(pos[1]), 3)}
    refs = [c for c in item.get("components") or [] if isinstance(c, str)]
    where = part_where(ctx, refs[0]) if refs and any(p["ref"] == refs[0] for p in ctx.facts["pads"]) else {}
    nets = item.get("nets") or []
    if nets:
        where["net"] = nets[0]
    return where


def _kicad_happy(ctx):
    skills = skills_dir()
    if skills is None:
        return Result("skipped", "kicad-happy is not installed (expected ~/.claude/plugins/cache/kicad-happy/kicad-happy/<version>/skills)")
    ctx.progress("Running the kicad-happy analysers")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        folder = _copy(ctx.project, Path(tmp) / "src")
        sch = folder / ctx.project.sch.name if ctx.project.sch else None
        try:
            emc = project_relative(analyse(skills, folder / ctx.project.pcb.name, sch, work), folder) if sch else None
        except subprocess.TimeoutExpired:
            return Result("skipped", f"kicad-happy did not finish within {TIMEOUT_S} s")
        except RuntimeError as e:
            return Result("skipped", project_relative(str(e), folder))
    if emc is None:
        return Result("skipped", "the project has no schematic")
    items = [f for f in emc.get("findings", []) if not f.get("suppressed")]
    order = {"error": 0, "warning": 1}
    items.sort(key=lambda f: order.get(f.get("severity"), 2))
    findings = []
    for f in items[:MAX_FINDINGS]:
        sev = "warning" if f.get("severity") in ("error", "warning") else "info"
        text = f"{f.get('rule_id', '')} {f.get('summary', '')}: {f.get('description', '')}".strip()
        findings.append(Finding(sev, text, _where(ctx, f), [ctx.prov(f"rule {f.get('rule_id', '?')}", SOURCE)],
                                {"rule_id": f.get("rule_id"), "nets": f.get("nets", [])}))
    warnings = sum(1 for f in items if f.get("severity") in ("error", "warning"))
    score = (emc.get("summary") or {}).get("emc_risk_score")
    summary = (f"{len(items)} findings ({warnings} warnings)" + (f", risk score {score}/100" if score is not None else "") +
               f" from kicad-happy {skills.parent.name}; heuristic, treat as hints")
    if len(items) > MAX_FINDINGS:
        findings.append(Finding("info", f"... and {len(items) - MAX_FINDINGS} more findings in the kicad-happy report"))
    return Result("warn" if warnings else "info", summary, findings, [], {"version": skills.parent.name, "total": len(items)})


register(Check("emc.kicad_happy", "EMC", "kicad-happy", [], _kicad_happy))
