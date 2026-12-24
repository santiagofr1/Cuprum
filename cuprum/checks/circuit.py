"""Circuit checks: SPICE operating point of the schematic and the user's own simulations."""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..schematic import parse_value
from ..config import rating
from . import Check, Finding, Result, fmt, register
from .parts import cited, part_where
from .thermal_data import derate_factor

MIN_MODELLED = 0.9
OP_TIMEOUT_S = 60
SIM_TIMEOUT_S = 300
TAIL_LINES = 40
SIMS_DIR = Path("cuprum") / "sims"
PRIMITIVE = re.compile(r"^(R|C|L|V|I)\d")
MECHANICAL = re.compile(r"^(J|P|X|CN|H|MH|TP|FID|SW|BT|MP)\d", re.I)
MECH_FP = re.compile(r"MountingHole|Fiducial|TestPoint|Connector|TerminalBlock|PinHeader|PinSocket", re.I)
FAIL_LINE = re.compile(r"^(FAIL|FALLA|ERROR)|^Error:")
NODE_ROW = re.compile(r"^\s*(\S+)\s+(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)\s*$", re.I)


# ---- operating point ----
def _has_model(comp):
    return any(k.startswith("Sim.") and v for k, v in comp.fields.items())


def unmodelled(ctx):
    """(parts that need a SPICE model, those that have none) among the schematic parts that are not connectors/mechanical."""
    need, missing = [], []
    for ref, comp in sorted(ctx.netlist.components.items()):
        if MECHANICAL.match(ref) or MECH_FP.search(comp.footprint):
            continue
        need.append(ref)
        primitive = PRIMITIVE.match(ref) and (ref[0] in "VI" or parse_value(comp.value) is not None)
        if not (primitive or _has_model(comp)):
            missing.append(ref)
    return need, missing


def spice_deck(text, missing):
    """The exported netlist with the analyses replaced by `.op` and the lines of parts without a model commented out."""
    out = []
    for line in text.splitlines():
        low = line.strip().lower()
        if low.startswith((".end", ".tran", ".ac", ".dc", ".op", ".control")):
            continue
        tok = line.split(None, 1)[0] if line.strip() and not line.startswith(("*", ".", "+")) else ""
        out.append("* no model: " + line if tok and any(tok.upper().endswith(m.upper()) for m in missing) else line)
    return "\n".join(out) + "\n.op\n.end\n"


def parse_op(output):
    """({node: volts}, {source: amps}) from the tables ngspice prints for `.op` (names are lower case)."""
    volts, amps, table = {}, {}, None
    for line in output.splitlines():
        t = line.strip()
        if t.startswith("Node") and "Voltage" in t:
            table = volts
        elif t.startswith("Source") and "Current" in t:
            table = amps
        elif table is not None and t and not t.startswith("-"):
            m = NODE_ROW.match(line)
            if m:
                table[m.group(1)] = float(m.group(2))
            else:
                table = None
    return volts, amps


def _resistor_value(text):
    t = text.lower()
    return parse_value(t[:-3]) * 1e6 if t.endswith("meg") and parse_value(t[:-3]) is not None else parse_value(text)


def resistor_powers(deck, volts):
    """[{ref, v, p_w, ohm}] of the resistors of the deck from the node voltages (volts: lower case node -> V)."""
    v = lambda node: 0.0 if node == "0" else volts.get(node.lower())
    out = []
    for line in deck.splitlines():
        t = line.split()
        if len(t) >= 4 and re.match(r"^R", t[0], re.I) and not line.startswith(("*", ".")):
            ohm, a, b = _resistor_value(t[3]), v(t[1]), v(t[2])
            if ohm and a is not None and b is not None:
                out.append({"ref": t[0].upper(), "v": a - b, "ohm": ohm, "p_w": (a - b) ** 2 / ohm})
    return out


def _op(ctx):
    if not shutil.which("ngspice"):
        return Result("skipped", "ngspice is not installed")
    need, missing = unmodelled(ctx)
    ok = len(need) - len(missing)
    if need and ok / len(need) < MIN_MODELLED:
        return Result("skipped", f"{len(missing)} parts have no SPICE model ({', '.join(missing[:10])}"
                      f"{', ...' if len(missing) > 10 else ''}): {fmt(ok / len(need) * 100, 3)} % of {len(need)} are modelled, "
                      f"{MIN_MODELLED * 100:g} % needed. Add Sim.* fields to the symbols to enable this check")
    ctx.progress("SPICE operating point")
    with tempfile.TemporaryDirectory() as tmp:
        net = Path(tmp) / "net.cir"
        ctx.run_process(["kicad-cli", "sch", "export", "netlist", "--format", "spice", "-o", str(net), str(ctx.project.sch)], 120,
                        check=True)
        deck = spice_deck(net.read_text(), missing)
        (Path(tmp) / "deck.cir").write_text(deck)
        try:
            p = ctx.run_process(["ngspice", "-b", str(Path(tmp) / "deck.cir")], OP_TIMEOUT_S, cwd=tmp)
        except subprocess.TimeoutExpired:
            return Result("skipped", f"ngspice did not finish within {OP_TIMEOUT_S} s", data={"try_again": True})
    volts, amps = parse_op(p.stdout)
    if not volts:
        return Result("skipped", "ngspice did not produce an operating point: " + (p.stdout + p.stderr).strip()[-200:])
    return _op_result(ctx, deck, volts, amps, missing)


def _op_result(ctx, deck, volts, amps, missing):
    findings = []
    lower = {k.lower(): v for k, v in volts.items()}
    res = resistor_powers(deck, lower)
    for r in res:
        part = ctx.inferred.parts.get(r["ref"])
        rated, cite = rating(ctx.declared, r["ref"], part, "p_rated_w") if part else (None, "")
        if rated and rated.known:
            allowed = rated.value * derate_factor(ctx.env("ambient_c"))
            if r["p_w"] > allowed:
                findings.append(Finding("warning", f"{r['ref']} dissipates {fmt(r['p_w'], 3)} W in the SPICE operating point, "
                                        f"above its derated rating of {fmt(allowed, 3)} W", part_where(ctx, r["ref"]),
                                        [ctx.prov(f"rating of {r['ref']}" + cited(cite), rated.source)], r))
    for n in ctx.merged["nets"]:
        v, vmax = lower.get(n["name"].lower()), n["v_max"]["value"]
        if v is not None and vmax and n["kind"]["value"] == "power" and abs(v) > vmax * 1.001:
            findings.append(Finding("warning", f"{n['name']} is at {fmt(v, 4)} V in the SPICE operating point, above its declared "
                                    f"maximum of {fmt(vmax)} V", {"net": n["name"]}, [ctx.v_prov(n["name"])]))
    if amps:
        findings.append(Finding("info", "source currents: " + ", ".join(f"{k} {fmt(v, 3)} A" for k, v in sorted(amps.items())), {}, []))
    status = "warn" if any(f.severity == "warning" for f in findings) else "pass"
    return Result(status, f"{len(volts)} nodes, {len(amps)} sources, {len(res)} resistors solved"
                  + (f"; {len(missing)} parts without a model left out" if missing else ""), findings, [],
                  {"voltages": volts, "currents": amps, "resistors": res, "left_out": missing})


# ---- user simulations ----
def run_sim(path, folder, run_process=None):
    """{name, status, exit, output} of one user simulation file. `run_process(cmd, timeout, **kw)` (ctx.run_process) lets a
    cancelled run stop it."""
    run_process = run_process or (lambda cmd, timeout, **kw:
                                  subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw))
    cmd = [sys.executable, str(path)] if path.suffix == ".py" else ["ngspice", "-b", str(path)]
    try:
        p = run_process(cmd, SIM_TIMEOUT_S, cwd=folder)
        text, code = (p.stdout + p.stderr).strip(), p.returncode
    except subprocess.TimeoutExpired:
        text, code = f"timed out after {SIM_TIMEOUT_S} s", -1
    except FileNotFoundError as e:
        text, code = str(e), -1
    lines = text.splitlines()
    bad = code != 0 or any(FAIL_LINE.match(x) for x in lines)
    return {"name": path.name, "status": "fail" if bad else "pass", "exit": code, "output": "\n".join(lines[-TAIL_LINES:])}


def _sims(ctx):
    folder = ctx.project.dir / SIMS_DIR
    if not folder.is_dir():
        return Result("skipped", "no cuprum/sims folder")
    files = sorted(p for p in folder.iterdir() if p.suffix in (".py", ".cir"))
    if not files:
        return Result("skipped", "cuprum/sims has no .py or .cir files")
    rows, findings = [], []
    for f in files:
        ctx.progress(f"Simulation {f.name}")
        row = run_sim(f, folder, ctx.run_process)
        rows.append(row)
        if row["status"] == "fail":
            lines = [x for x in row["output"].splitlines() if x.strip()]
            last = next((x for x in lines if FAIL_LINE.match(x)), lines[-1] if lines else "")
            findings.append(Finding("error", f"{f.name} failed (exit code {row['exit']}): {last}"[:300], {},
                                    [ctx.prov(f"cuprum/sims/{f.name}", "declared")]))
    failed = len(findings)
    return Result("fail" if failed else "pass", f"{len(rows)} simulations, {failed} failed", findings, [], {"sims": rows})


register(
    Check("circuit.spice", "Circuit", "SPICE operating point", ["schematic", "kicad_files", "kicad_cli"], _op, cost="slow",
          inputs=("project.files", "tool.kicad_cli", "tool.ngspice", "board", "netlist", "inferred", "settings.nets", "settings.environment",
                  "settings.parts"), corners=True),
    Check("circuit.sims", "Circuit", "User simulations", [], _sims, cost="slow"),
)
