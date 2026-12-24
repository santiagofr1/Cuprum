"""KiCad's own DRC as a reference: kicad-cli on a copy of a board, with the rules and settings a comparison needs."""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from cuprum.ingest.kicad_files.kicad_cli import with_zones_filled

LOCAL_CLEARANCE = re.compile(r"\n\s*\(clearance [\d.]+\)")
TRACKS = re.compile(r"\n\t\((segment|arc)\n.*?\n\t\)", re.S)
DIE_LENGTH = re.compile(r"\(die_(length|delay) [\d.]+\)")
ACTUAL = re.compile(r"actual (-?\d+(?:[.,]\d+)?)")
RULE = re.compile(r"rule '([^']+)'")


def drc(pcb, rules="", severities=None, constraints=None, refill=False, flags=(), local_clearances=True, tracks=True, mask_web=None, die_lengths=True):
    """The violations (and unconnected items) of `pcb`. `rules` is the body of the .kicad_dru that replaces the project's;
    `severities` and `constraints` patch the rule severities and the board constraints of the .kicad_pro."""
    pcb = Path(pcb)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        copy = folder / pcb.name
        text = with_zones_filled(pcb)                               # the fill Cuprum reads
        if not local_clearances:        # a footprint or pad with its own clearance is not judged by any rule
            text = LOCAL_CLEARANCE.sub("", text)
        if not tracks:
            text = TRACKS.sub("", text)
        if not die_lengths:
            text = DIE_LENGTH.sub("", text)
        if mask_web is not None:        # the narrowest web of the solder mask is a setting of the board file
            text = re.sub(r"\n\s*\(solder_mask_min_width [\d.]+\)", "", text)
            text = text.replace("(setup", f"(setup (solder_mask_min_width {mask_web})", 1)
        copy.write_text(text, encoding="utf-8")
        pro = pcb.with_suffix(".kicad_pro")
        data = json.loads(pro.read_text()) if pro.is_file() else {}
        settings = data.setdefault("board", {}).setdefault("design_settings", {})
        settings["drc_exclusions"] = []
        settings.setdefault("rule_severities", {}).update(severities or {})
        settings.setdefault("rules", {}).update(constraints or {})
        copy.with_suffix(".kicad_pro").write_text(json.dumps(data))
        copy.with_suffix(".kicad_dru").write_text("(version 1)\n" + rules)
        out = folder / "drc.json"
        cmd = ["kicad-cli", "pcb", "drc", "--severity-all", "--format", "json", "--units", "mm", "-o", str(out), *flags]
        if refill:
            cmd.append("--refill-zones")
        done = subprocess.run(cmd + [str(copy)], capture_output=True, text=True, timeout=900)
        if not out.exists():
            raise RuntimeError(f"kicad-cli drc failed: {done.stderr or done.stdout}")
        report = json.loads(out.read_text())
    return report["violations"] + report.get("unconnected_items", [])


def actual(violation):
    """The distance or count the violation says it found, or None."""
    m = ACTUAL.search(violation["description"])
    return float(m.group(1).replace(",", ".")) if m else None


def rule_of(violation):
    m = RULE.search(violation["description"])
    return m.group(1) if m else None


def quoted(net):
    """A net name inside the condition of a rule."""
    return net.replace("\\", "\\\\").replace("'", "\\'")
