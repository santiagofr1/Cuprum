"""cuprum.toml: declared values only, one file per project next to it (see toml_path). merged() combines them with the inferred
ones for the form. The schema is model/settings.py; reading and writing the file is model/settings_file.py."""
import copy
import hashlib
from pathlib import Path
from typing import get_args

from . import corners, power_tree
from .files import write_atomic
from .infer import KIND_ORDER, infer, name_voltage
from .infer_currents import propose_pads
from .infer_parts import part_power
from .infer_volts import NEAR, resistive
from .model import settings_file
from .model.settings import (Airflow, CurrentCase, Declared, Environment, Fab, HeatsinkSettings, NetSettings, PartSettings, source_of,  # noqa: F401
                             declared_from_dict, names)
from .values import WHY_WHAT_IF, Value, fmt, stated

TOML_NAME = "cuprum.toml"
RESULTS_DIR = "cuprum-results"
KINDS = KIND_ORDER
AIRFLOW = list(get_args(Airflow))
FABS = list(get_args(Fab))
ENV_FIELDS = [k for k in names(Environment) if k != "copper_um"]      # copper_um: {layer: um}, overrides the stackup


def _own_toml(project):
    return project.dir / f"{project.name}.{TOML_NAME}"


def _shared_folder(project):
    """Does the folder hold more than one project (by .kicad_pro stems, or .kicad_pcb ones without any)?"""
    stems = {p.stem for p in project.dir.glob("*.kicad_pro")} or {p.stem for p in project.dir.glob("*.kicad_pcb")}
    return len(stems) > 1


def toml_path(project):
    """Where the declared values of a project are written: cuprum.toml, or <name>.cuprum.toml when the folder is shared
    (and from then on, once that file exists)."""
    own = _own_toml(project)
    return own if own.exists() or _shared_folder(project) else project.dir / TOML_NAME


def results_dir(project):
    """Results folder of a project: cuprum-results/, or cuprum-results/<name>/ under the same rule as toml_path."""
    base = project.dir / RESULTS_DIR
    own = base / project.name
    return own if own.is_dir() or _own_toml(project).exists() or _shared_folder(project) else base


def read_path(project):
    """The file the declared values are read from: the one toml_path names, or cuprum.toml while that does not exist yet."""
    path = toml_path(project)
    return path if path.exists() else project.dir / TOML_NAME


def load_declared(project):
    """The declared values of a project. A shared folder without <name>.cuprum.toml yet reads cuprum.toml."""
    return load_toml(read_path(project))


def migrate_project(project):
    """Bring the file the values are read from up to date (before its revision is told to anyone)."""
    path = read_path(project)
    if path.exists():
        settings_file.open_text(path)


def toml_revision(project):
    """sha256 (hex) of the bytes of the file the declared values are read from; "" when there is none."""
    try:
        return hashlib.sha256(read_path(project).read_bytes()).hexdigest()
    except FileNotFoundError:
        return ""


def load_toml(path) -> Declared:
    """The declared values of a file, which is migrated first when it is of an older version."""
    p = Path(path)
    if not p.exists():
        return Declared()
    return declared_from_dict(settings_file.parse(settings_file.open_text(p), p.name))


def toml_text(declared: Declared, project_name="") -> str:
    """The content of a new file."""
    return settings_file.new_text(declared, project_name)


def save_toml(path, declared: Declared, project_name="", base=None):
    """Write `declared` to `path`, changing only what differs in what is already there. A file that does not exist yet
    starts from `base` (another file) when that one exists."""
    path = Path(path)
    source = path if path.exists() else Path(base) if base else path
    with settings_file.LOCK:
        if source.exists():
            text = settings_file.edit(settings_file.open_text(source), declared)
        else:
            text = toml_text(declared, project_name)
        write_atomic(path, text)


def save_declared(project, declared: Declared):
    save_toml(toml_path(project), declared, project.name, base=read_path(project))


# ---- what-if ----
def what_if_run(declared, values=None):
    """A copy of `declared` that a run with the what-if stackup uses: that of [what_if], or `values` of an earlier one."""
    d = copy.deepcopy(declared)
    values = d.what_if if values is None else values            # a run also keeps `changes`, which is not of the table
    d.what_if = {k: dict(values[k]) for k in ("copper_um", "dielectric_mm") if values.get(k)}
    d.what_if_run = True
    copper = d.what_if.get("copper_um", {})
    if copper:
        d.environment.copper_um = {**(d.environment.copper_um or {}), **copper}
    return d


def _layers_of(board) -> list:
    """Every layer of the stackup, top to bottom; without one in the board file, the copper layers and the gaps the solver
    assumes, their values unknown."""
    written = board["stackup"].get("layers") or []
    if any(x["type"] == "copper" for x in written):
        return written
    out = []
    for n, name in enumerate(board["layers"]):
        if n:
            out.append({"name": f"dielectric {n}", "type": "assumed", "thickness_mm": None, "material": None, "epsilon_r": None})
        out.append({"name": name, "type": "copper", "thickness_mm": None, "material": None, "epsilon_r": None})
    return out


def dielectric_names(board) -> list:
    return [x["name"] for x in _layers_of(board) if x["type"] in ("core", "prepreg", "assumed")]


def _board_stack(board, what_if) -> dict:
    """{board_thickness_mm, dielectrics, provenance} the solvers use: those of the board, with the thicknesses of `what_if`."""
    stack = {k: board["stackup"][k] for k in ("board_thickness_mm", "dielectrics", "provenance")}
    new = what_if.get("dielectric_mm") or {}
    if not new:
        return stack
    total, rows = stack["board_thickness_mm"], stack["dielectrics"]
    if not rows:            # no stackup: the board thickness split evenly between the copper layers
        names = dielectric_names(board)
        rows = [{"name": n, "type": "core", "thickness_mm": total / len(names)} for n in names]
    out = [dict(r, thickness_mm=new.get(r["name"], r["thickness_mm"])) for r in rows]
    total += sum(b["thickness_mm"] - a["thickness_mm"] for a, b in zip(rows, out))
    return {"board_thickness_mm": round(total, 4), "dielectrics": out, "provenance": "what-if"}


# conductivities: no file gives them; these are what the solvers assume
_NOT_GIVEN = "neither the board file nor cuprum.toml gives it; the solver uses {}"
_FR4 = "0.8 W/(m·K) along the board and 0.3 across it"
_THERMAL = {"copper": "385 W/(m·K)", "core": _FR4, "prepreg": _FR4, "assumed": _FR4}


def cross_section(board, stackup) -> list:
    """The layers of the real board for the Stackup drawing, each value with its provenance. `stackup` is the merged copper."""
    from_file, default = "from the board stackup", "the board has no stackup: {}"
    copper = {s["layer"]: s["copper_um"] for s in stackup}
    n_gaps = max(len(board["layers"]) - 1, 1)
    out = []
    for x in _layers_of(board):
        kind, mm = x["type"], x["thickness_mm"]
        is_copper, gap = kind == "copper", kind in ("core", "prepreg", "assumed")
        if is_copper and x["name"] in copper:
            thickness = copper[x["name"]]
        elif kind == "assumed":
            mm = round(board["stackup"]["board_thickness_mm"] / n_gaps, 4)
            thickness = Value(mm, "default", default.format("1.6 mm split evenly")).to_dict()
        elif mm is None:
            thickness = Value(None, "missing", "the board file does not say it").to_dict()
        else:
            thickness = Value(mm if gap else round(mm * 1000, 3), "inferred", from_file).to_dict()
        material, er = x["material"], x["epsilon_r"]
        given = lambda v: (Value(v, "inferred", from_file) if v is not None
                           else Value(None, "missing", "the board file does not say it")).to_dict()
        resistive = (Value(None, "missing", _NOT_GIVEN.format("copper at 1.72e-8 Ω·m")) if is_copper
                     else Value(None, "missing", "neither the board file nor cuprum.toml gives it; the solver does not use it"))
        thermal = _NOT_GIVEN.format(_THERMAL[kind]) if kind in _THERMAL else "neither file gives it; the solver does not use it"
        out.append({"name": x["name"], "type": "dielectric" if kind == "assumed" else kind,
                    "unit": "mm" if gap else "µm", "editable": "copper_um" if is_copper else "dielectric_mm" if gap else None,
                    "thickness": thickness, "material": given(material), "epsilon_r": given(er),
                    "thermal_w_mk": Value(None, "missing", thermal).to_dict(), "conductivity_s_m": resistive.to_dict()})
    return out


def what_if_changes(board, stackup, what_if) -> list:
    """What a run with `what_if` changes, in words; `stackup` is the merged copper of the real board."""
    real = {r["name"]: r["thickness"]["value"] for r in cross_section(board, stackup)}
    out = []
    for key, unit, label in (("copper_um", "µm", " copper"), ("dielectric_mm", "mm", "")):
        for name, v in (what_if.get(key) or {}).items():
            out.append(f"{name}{label}: {fmt(real.get(name), 4)} {unit} → {fmt(v, 4)} {unit}")
    return out


# ---- merge for the form ----
def _pick(table, key, inferred: Value) -> dict:
    """The declared value of `table.key` (a table may be None), else what was inferred."""
    value = getattr(table, key) if table is not None else None
    return inferred.to_dict() if value is None else stated(value, key in table.proposed)


def tree_power(tree, ref, scenario) -> Value:
    """Dissipation of a regulator or link in a scenario as the power tree has it; missing when it does not."""
    found = tree["power"].get(scenario, {}).get(ref)
    return Value(**found) if found else Value()


def _worst_power(inf, ref, currents, tree) -> Value:
    """Highest power of a part over the scenarios (each scenario uses its own cases together)."""
    best = Value()
    for name in tree["power"]:
        v = tree_power(tree, ref, name)
        if v.known and (not best.known or v.value > best.value):
            best = v
    if best.known:
        return best
    for name in dict.fromkeys(c.scenario for c in currents):
        v = part_power(inf, ref, [c for c in currents if c.scenario == name])
        if v.known and (not best.known or v.value > best.value):
            best = v
    return best


def rating(declared, ref, part, key):
    """(Value, citation or "") of the rating `key` (v_rated or p_rated_w) of a part: cuprum.toml, else what `part` (its
    PartInfo) says."""
    d = declared.parts.get(ref)
    value = getattr(d, key) if d is not None else None
    if value is None:
        return (part.rated_volts if key == "v_rated" else part.rated_watts), ""
    return Value(value, source_of(d, key), "cuprum.toml"), (d.cite or {}).get(key, "")


def is_heatsinked(declared, ref, part) -> bool:
    """Does the part shed its heat on a heatsink: declared, else what `part` (its PartInfo) says."""
    d = declared.parts.get(ref)
    return bool(d.heatsink if d and d.heatsink is not None else part.heatsink.value)


def sink_of(declared, ref) -> str:
    """Name of the heatsink of a part: the declared one, else one of its own named after the ref."""
    d = declared.parts.get(ref)
    return str(d.sink) if d and d.sink else ref


def _heatsinks(declared, inf) -> list:
    """[{name, theta_sa, parts}]: the heatsinks the heatsinked parts are on, plus any other declared one."""
    on = {}
    for ref, p in inf.parts.items():
        if is_heatsinked(declared, ref, p):
            on.setdefault(sink_of(declared, ref), []).append(ref)
    out = []
    for name in sorted(set(on) | set(declared.heatsinks)):
        s = declared.heatsinks.get(name)
        out.append({"name": name, "theta_sa": _pick(s, "theta_sa", Value()), "parts": on.get(name, [])})
    return out


def _mechanics(board, netlist, declared) -> dict:
    """Rows of the Mechanics tab: the height of every part that has pads, and the mounting holes."""
    from .checks.mechanics import FLAT, HOLE, field_height
    drilled = {p["ref"] for p in board["pads"] if p["drill"] > 0}
    with_pads = {p["ref"] for p in board["pads"]}
    heights, holes = [], []
    for ref, fp in board["footprints"].items():
        d = declared.parts.get(ref)
        if ref in with_pads and not FLAT.search(fp["fpid"]):
            comp = netlist.components.get(ref)
            mm = field_height(comp.fields if comp else {})[0]
            field = Value(mm, "field", "field Cuprum_Height") if mm is not None else \
                Value(why="the 3D model is measured when the check runs")
            heights.append({"ref": ref, "value": fp["value"], "side": "front" if fp["side"] == "F" else "back",
                            "height_mm": _pick(d, "height_mm", field)})
        if ref in drilled and (HOLE.search(fp["fpid"]) or ref in declared.holes):
            holes.append({"ref": ref, "head_mm": _pick(declared.holes.get(ref), "head_mm", Value())})
    return {"heights": sorted(heights, key=lambda r: r["ref"]), "mounting_holes": sorted(holes, key=lambda r: r["ref"])}


def _merged_nets(inf, declared) -> list:
    """Rows of the Nets tab. The resistor networks are solved again with the declared rails as sources. `v_low` is the
    voltage the circuit can put on a net when the declared v_max is lower than that."""
    kind = {n: (declared.nets[n].kind if n in declared.nets and declared.nets[n].kind else i.kind.value)
            for n, i in inf.nets.items()}
    sources = {n: i.v_max.value for n, i in inf.nets.items() if i.v_max.known and n not in inf.guessed}
    sources.update({n: s.v_max for n, s in declared.nets.items()
                    if s.v_max is not None and kind.get(n) in ("power", "ground", "switching")})
    sources.update({n: 0.0 for n, k in kind.items() if k == "ground" and n not in sources})
    own = {n: i.v_max for n, i in inf.nets.items()}
    if inf.netlist:
        fixed = {n for n, i in inf.nets.items() if i.v_max.known and n not in inf.guessed
                 and not i.v_max.why.startswith("through resistors")}
        base = {n: v for n, v in sources.items() if n in fixed or n in declared.nets and kind.get(n) != "signal"
                and kind.get(n) in ("power", "ground", "switching")}
        for n, (v, why) in resistive(inf.netlist, list(inf.nets), base).items():
            own[n] = Value(v, "inferred", why)
    regulated = {r.vout_net for r in inf.regulators.values()}
    nets = []
    for n, ni in inf.nets.items():
        d = declared.nets.get(n, None)
        row = {"name": n, "kind": _pick(d, "kind", ni.kind), "v_max": _pick(d, "v_max", own[n])}
        top = row["v_max"]["value"]
        rail = kind[n] == "ground" or n in regulated or name_voltage(n) is not None
        low = (Value(top, "inferred", "a supply rail stays at its voltage") if rail and top is not None
               else Value(0, "default", "can fall to 0 V"))
        row["v_min"] = _pick(d, "v_min", low)
        row["moves_with"] = d.moves_with if d else None
        row["pair"] = d.pair if d else None
        row["proposed"] = list(d.proposed) if d else []
        guess = own[n]
        if d and d.v_max is not None and guess.known and n not in inf.guessed and d.v_max < NEAR * guess.value - 0.05:
            row["v_low"] = {"value": guess.value, "why": guess.why}
        nets.append(row)
    return nets


def merged(project, board, netlist, inf=None, declared=None) -> dict:
    inf = inf or infer(project, board, netlist)
    declared = declared or load_declared(project)
    tree = power_tree.build(declared, board, netlist, inf)
    env = {k: _pick(declared.environment, k, inf.environment[k]) for k in ENV_FIELDS}
    nets = _merged_nets(inf, declared)
    nets.sort(key=lambda x: (KIND_ORDER.index(x["kind"]["value"]) if x["kind"]["value"] in KIND_ORDER else 99, x["name"]))
    currents = []
    for c in declared.currents:
        fa = c.fault_amps
        currents.append({"name": c.name, "net": c.net, "injections": c.injections, "scenario": c.scenario, "proposed": list(c.proposed),
                         "fault_amps": (stated(fa, "fault_amps" in c.proposed) if fa
                                        else inf.fault_amps(c.net).to_dict())})
    parts = []
    for ref, p in inf.parts.items():
        d = declared.parts.get(ref)
        if not (p.candidate or d or is_heatsinked(declared, ref, p) or any(ref in s for s in tree["power"].values())):
            continue
        power = p.power_w
        if not power.known:
            power = _worst_power(inf, ref, declared.currents, tree)
        row = {"ref": ref, "value": p.value, "footprint": p.footprint, "package": p.package, "role": p.role,
               "candidate": p.candidate, "why_candidate": p.why_candidate,
               "power_w": _pick(d, "power_w", power),
               "heatsink": _pick(d, "heatsink", p.heatsink),
               "theta_jb": _pick(d, "theta_jb", p.theta_jb),
               "theta_jc": _pick(d, "theta_jc", p.theta_jc),
               "theta_cs": _pick(d, "theta_cs", Value()),
               "sink": _pick(d, "sink", Value(ref, "default", "its own heatsink, named after the part")),
               "t_max_c": _pick(d, "t_max_c", p.t_max_c),
               "rated_volts": _pick(d, "v_rated", p.rated_volts), "rated_watts": _pick(d, "p_rated_w", p.rated_watts),
               "soa": d.soa if d and d.soa else []}
        parts.append(row)
    parts.sort(key=lambda r: (not r["candidate"], r["ref"]))
    over = declared.environment.copper_um or {}
    marked = "copper_um" in declared.environment.proposed
    stackup = [{"layer": k, "copper_um": stated(over[k], marked) if k in over else v.to_dict()} for k, v in inf.stackup.items()]
    changed = declared.what_if if declared.what_if_run else {}
    for s in stackup:
        if s["layer"] in changed.get("copper_um", {}):
            s["copper_um"] = Value(changed["copper_um"][s["layer"]], "what-if", WHY_WHAT_IF).to_dict()
    return {"environment": env, "stackup": stackup, "board_stack": _board_stack(board, changed),
            "cross_section": cross_section(board, stackup), "corners": corners.merged_corners(declared, env["ambient_c"]["value"]),
            "nets": nets, "currents": currents, "parts": parts, "heatsinks": _heatsinks(declared, inf),
            **_mechanics(board, netlist, declared),
            "pad_proposals": propose_pads(board, netlist, inf, {n["name"]: n["kind"]["value"] for n in nets}),
            "scenarios": list(dict.fromkeys([c.scenario for c in declared.currents] + [c["scenario"] for c in tree["cases"]])) or ["main"],
            "tree": tree,
            "regulators": [{"ref": r.ref, "type": r.type, "vin_net": r.vin_net, "vout_net": r.vout_net,
                            "sw_net": r.sw_net, "vout": r.vout.to_dict()} for r in inf.regulators.values()],
            "fuses": inf.fuses, "declared": declared.to_dict(), "accepted": declared.accepted,
            "enums": {"kinds": KINDS, "airflow": AIRFLOW, "fab": FABS}}


def inferred_json(inf) -> dict:
    """Everything infer() produced, with provenance (GET /api/infer)."""
    return {
        "environment": {k: v.to_dict() for k, v in inf.environment.items()},
        "stackup": {k: v.to_dict() for k, v in inf.stackup.items()},
        "nets": {n: {"kind": i.kind.to_dict(), "v_max": i.v_max.to_dict()} for n, i in inf.nets.items()},
        "regulators": {r: {"type": g.type, "value": g.value, "vin_net": g.vin_net, "vout_net": g.vout_net,
                           "sw_net": g.sw_net, "vout": g.vout.to_dict()} for r, g in inf.regulators.items()},
        "fuses": inf.fuses,
        "parts": {r: {"value": p.value, "role": p.role, "package": p.package, "candidate": p.candidate,
                      "why_candidate": p.why_candidate, "power_w": p.power_w.to_dict(),
                      "heatsink": p.heatsink.to_dict(), "theta_jb": p.theta_jb.to_dict(),
                      "t_max_c": p.t_max_c.to_dict(), "rated_volts": p.rated_volts.to_dict(),
                      "rated_watts": p.rated_watts.to_dict()} for r, p in inf.parts.items()},
    }


def validate(raw, ctx):
    from .config_validate import validate as _validate
    return _validate(raw, ctx)


def Ctx(*args, **kw):
    from .config_validate import Ctx as _Ctx
    return _Ctx(*args, **kw)
