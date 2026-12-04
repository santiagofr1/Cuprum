"""EMC screening with the kicad-happy analysers, when installed. Everything runs in a temporary copy of the project."""
import collections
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
SLOW_KINDS = {"signal", "analog", "power", "ground"}      # nets where a stitching via by every layer change is not due
SHUNT_REF = re.compile(r"^(TL|TLV|AZ)43[012]", re.I)      # a capacitor on its cathode can make it oscillate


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


def false_positive(ctx, item):
    """Why a kicad-happy finding does not apply here, or None."""
    rule, nets = item.get("rule_id"), item.get("nets") or []
    refs = [c for c in item.get("components") or [] if isinstance(c, str)]
    if rule == "RP-001" and nets and all(ctx.kind(n) in SLOW_KINDS for n in nets):
        return "stitching via on a slow net"
    comps = ctx.netlist.components
    if rule == "DC-002" and refs and all(r in comps and SHUNT_REF.match(comps[r].value) for r in refs):
        return "no decoupling capacitor on a TL431"
    return None


def accepted_reason(ctx, item):
    """The reason of the [[accept]] entry of cuprum.toml that covers a finding, or None. An entry names a rule and,
    optionally, a part (ref) and a net; it needs a reason."""
    for a in ctx.declared.accepted:
        if a.get("rule") == item.get("rule_id") and a.get("reason") \
                and (not a.get("ref") or a["ref"] in (item.get("components") or [])) \
                and (not a.get("net") or a["net"] in (item.get("nets") or [])):
            return str(a["reason"])
    return None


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
    dropped = collections.Counter(why for f in items if (why := false_positive(ctx, f)))
    items = [f for f in items if not false_positive(ctx, f)]
    order = {"error": 0, "warning": 1}
    items.sort(key=lambda f: (accepted_reason(ctx, f) is not None, order.get(f.get("severity"), 2)))
    findings, warnings, accepted = [], 0, 0
    for f in items:
        reason = accepted_reason(ctx, f)
        sev = "warning" if f.get("severity") in ("error", "warning") and not reason else "info"
        warnings += sev == "warning"
        accepted += reason is not None
        text = f"{f.get('rule_id', '')} {f.get('summary', '')}: {f.get('description', '')}".strip()
        prov = [ctx.prov(f"rule {f.get('rule_id', '?')}", SOURCE)]
        if reason:
            text = f"accepted ({reason}): {text}"
            prov.append(ctx.prov("accepted in cuprum.toml", "declared"))
        findings.append(Finding(sev, text, _where(ctx, f), prov,
                                {"rule_id": f.get("rule_id"), "nets": f.get("nets", []), "components": f.get("components", [])}))
    if dropped:
        findings.append(Finding("info", "left out as not applicable: " +
                                ", ".join(f"{why} x{n}" for why, n in sorted(dropped.items()))))
    score = (emc.get("summary") or {}).get("emc_risk_score")
    summary = (f"{len(items)} findings ({warnings} warnings" + (f", {accepted} accepted" if accepted else "") + ")" +
               (f", {sum(dropped.values())} not applicable" if dropped else "") +
               (f", risk score {score}/100" if score is not None else "") +
               f" from kicad-happy {skills.parent.name}; heuristic, treat as hints")
    return Result("warn" if warnings else "info", summary, findings, [], {"version": skills.parent.name, "total": len(items)})


register(Check("emc.kicad_happy", "EMC", "kicad-happy", [], _kicad_happy))
