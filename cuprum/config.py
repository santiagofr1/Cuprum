"""cuprum.toml: declared values only, one file per project next to it (see toml_path). merged() combines them with the inferred ones for the form."""
import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import corners
from .files import write_atomic
from .infer import KIND_ORDER, infer, name_voltage
from .infer_currents import propose_pads
from .infer_parts import part_power
from .infer_volts import NEAR, resistive
from .values import Value

TOML_NAME = "cuprum.toml"
RESULTS_DIR = "cuprum-results"
KINDS = KIND_ORDER
AIRFLOW = ["natural", "forced"]
FABS = ["generic", "jlcpcb", "pcbway"]
ENV_FIELDS = ["ambient_c", "airflow", "air_speed_ms", "copper_rise_c", "fab"]
ENV_ALL = ENV_FIELDS + ["copper_um"]  # copper_um: {layer name: thickness in um}, overrides the stackup
PART_FIELDS = ["power_w", "heatsink", "theta_jb", "theta_jc", "theta_cs", "sink", "t_max_c", "sense_ref"]


RUN_FIELDS = {"jobs": 1, "memory_gb": 0.5, "keep": 1}                       # [run] -> its least value
MESHES = ("triangles", "grid")                                              # [run] mesh, how the currents are solved


@dataclass
class Environment:
    ambient_c: Optional[float] = None
    airflow: Optional[str] = None
    air_speed_ms: Optional[float] = None
    copper_rise_c: Optional[float] = None
    fab: Optional[str] = None
    copper_um: Optional[Dict[str, float]] = None


@dataclass
class NetSettings:
    kind: Optional[str] = None
    v_max: Optional[float] = None
    v_min: Optional[float] = None        # lowest voltage of the net; rails stay at v_max, the rest can fall to 0
    moves_with: Optional[str] = None     # a net that rises and falls together with this one


NET_FIELDS = ("kind", "v_max", "v_min", "moves_with")


@dataclass
class CurrentCase:
    name: str = ""
    net: str = ""
    injections: List[dict] = field(default_factory=list)  # {pad, amps} | {x, y, layer, amps}
    fault_amps: float = 0
    scenario: str = "main"   # cases of one scenario happen at the same time


@dataclass
class PartSettings:
    power_w: Optional[float] = None
    heatsink: Optional[bool] = None
    theta_jb: Optional[float] = None
    theta_jc: Optional[float] = None     # K/W junction to case (heatsinked parts)
    theta_cs: Optional[float] = None     # K/W case to heatsink (interface)
    sink: Optional[str] = None           # name of its heatsink; None = one of its own, named after the ref
    t_max_c: Optional[float] = None
    sense_ref: Optional[str] = None      # of a shunt: the ground pad its low side is measured from
    soa: Optional[List[list]] = None


@dataclass
class HeatsinkSettings:
    theta_sa: Optional[float] = None     # K/W heatsink to ambient, with the airflow the owner has


@dataclass
class Declared:
    environment: Environment = field(default_factory=Environment)
    nets: Dict[str, NetSettings] = field(default_factory=dict)
    currents: List[CurrentCase] = field(default_factory=list)
    parts: Dict[str, PartSettings] = field(default_factory=dict)
    checks: Optional[List[str]] = None   # [run] checks: ids of the checks to run (None = all); not part of the form
    heatsinks: Dict[str, HeatsinkSettings] = field(default_factory=dict)
    accepted: List[dict] = field(default_factory=list)   # [[accept]]: {rule, ref?, net?, reason} or {id, reason}; not part of the form
    corners: dict = field(default_factory=dict) # the worst case, fields of corners.FIELDS
    run: dict = field(default_factory=dict)     # the rest of [run], of RUN_FIELDS, and mesh; not part of the form

    def to_dict(self):
        def clean(o):
            return {k: v for k, v in vars(o).items() if v is not None and v != {}}
        sinks = {n: clean(s) for n, s in self.heatsinks.items() if clean(s)}
        return {**({"heatsinks": sinks} if sinks else {}), **({"corners": dict(self.corners)} if self.corners else {}), "environment": clean(self.environment),
                "nets": {n: clean(s) for n, s in self.nets.items() if clean(s)},
                "currents": [{k: v for k, v in vars(c).items() if k != "scenario" or v != "main"} for c in self.currents],
                "parts": {r: clean(s) for r, s in self.parts.items() if clean(s)}}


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


def _read_path(project):
    """The file the declared values are read from: the one toml_path names, or cuprum.toml while that does not exist yet."""
    path = toml_path(project)
    return path if path.exists() else project.dir / TOML_NAME


def load_declared(project):
    """The declared values of a project. A shared folder without <name>.cuprum.toml yet reads cuprum.toml."""
    return load_toml(_read_path(project))


def toml_revision(project):
    """sha256 (hex) of the bytes of the file the declared values are read from; "" when there is none."""
    try:
        return hashlib.sha256(_read_path(project).read_bytes()).hexdigest()
    except FileNotFoundError:
        return ""


def _run_values(run):
    """The values of [run] but its checks; one that makes no sense is as if it was not there."""
    out = {k: run[k] for k, least in RUN_FIELDS.items() if type(run.get(k)) in (int, float) and run[k] >= least
           and (k == "memory_gb" or type(run[k]) is int)}
    return out | ({"mesh": run["mesh"]} if run.get("mesh") in MESHES else {})


def declared_from_dict(d: dict) -> Declared:
    """Build Declared from already validated JSON/TOML structure."""
    env = Environment(**{k: v for k, v in d.get("environment", {}).items() if k in ENV_ALL})
    nets = {n: NetSettings(**{k: v for k, v in s.items() if k in NET_FIELDS}) for n, s in d.get("nets", {}).items()}
    cur = [CurrentCase(name=c.get("name", ""), net=c.get("net", ""), injections=[dict(i) for i in c.get("injections", [])],
                       fault_amps=c.get("fault_amps", 0), scenario=c.get("scenario") or "main")
           for c in d.get("currents", [])]
    parts = {r: PartSettings(**{k: v for k, v in s.items() if k in PART_FIELDS + ["soa"]}) for r, s in d.get("parts", {}).items()}
    run = d.get("run")
    checks = run.get("checks") if isinstance(run, dict) else None
    sinks = {n: HeatsinkSettings(s.get("theta_sa")) for n, s in d.get("heatsinks", {}).items()}
    accepted = [dict(a) for a in d.get("accept", []) if isinstance(a, dict)]
    return Declared(env, nets, cur, parts, [str(i) for i in checks] if isinstance(checks, list) else None, sinks, accepted,
                    corners.valid(d["corners"]) if isinstance(d.get("corners"), dict) else {}, _run_values(run) if isinstance(run, dict) else {})


def load_toml(path) -> Declared:
    p = Path(path)
    if not p.exists():
        return Declared()
    return declared_from_dict(tomllib.loads(p.read_text(encoding="utf-8")))


# ---- serializer for exactly this schema ----
_ESC = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r", "\b": "\\b", "\f": "\\f"}


def _s(text):
    return '"' + "".join(_ESC.get(c, c if ord(c) >= 0x20 and ord(c) != 0x7F else f"\\u{ord(c):04x}") for c in str(text)) + '"'


def _key(k):
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else _s(k)


def _v(x):
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if isinstance(x, float):
        return repr(x)
    if isinstance(x, str):
        return _s(x)
    if isinstance(x, (list, tuple)):
        return "[" + ", ".join(_v(i) for i in x) + "]"
    if isinstance(x, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_v(v)}" for k, v in x.items()) + " }"
    raise TypeError(f"no se puede escribir {x!r}")


def toml_text(declared: Declared, project_name="") -> str:
    d = declared.to_dict()
    out = [f"# Cuprum settings for {project_name}. Only values you declared are stored; the rest is inferred on every run.", ""]
    if d["environment"]:
        out.append("[environment]")
        out += [f"{k} = {_v(d['environment'][k])}" for k in ENV_ALL if k in d["environment"]]
        out.append("")
    if declared.corners:
        out += ["[corners]"] + [f"{k} = {_v(v)}" for k, v in declared.corners.items()] + [""]
    for name in sorted(d["nets"]):
        out.append(f"[nets.{_s(name)}]")
        out += [f"{k} = {_v(d['nets'][name][k])}" for k in NET_FIELDS if k in d["nets"][name]]
        out.append("")
    for c in d["currents"]:
        out += ["[[currents]]", f"name = {_s(c['name'])}", f"net = {_s(c['net'])}"]
        inj = [{k: i[k] for k in ("pad", "x", "y", "layer", "amps") if k in i} for i in c["injections"]]
        out.append("injections = [ " + ", ".join(_v(i) for i in inj) + " ]" if inj else "injections = []")
        out.append(f"fault_amps = {_v(c['fault_amps'])}")
        if c.get("scenario", "main") != "main":
            out.append(f"scenario = {_s(c['scenario'])}")
        out.append("")
    for ref in sorted(d["parts"]):
        out.append(f"[parts.{_key(ref)}]")
        out += [f"{k} = {_v(d['parts'][ref][k])}" for k in PART_FIELDS + ["soa"] if k in d["parts"][ref]]
        out.append("")
    for name in sorted(d.get("heatsinks", {})):
        out += [f"[heatsinks.{_key(name)}]", f"theta_sa = {_v(d['heatsinks'][name]['theta_sa'])}", ""]
    for a in declared.accepted:
        out += ["[[accept]]"] + [f"{_key(k)} = {_v(v)}" for k, v in a.items()] + [""]
    run = ({"checks": declared.checks} if declared.checks is not None else {}) | declared.run
    if run:
        out += ["[run]"] + [f"{k} = {_v(v)}" for k, v in run.items()] + [""]
    return "\n".join(out).rstrip("\n") + "\n"


def save_toml(path, declared: Declared, project_name=""):
    write_atomic(path, toml_text(declared, project_name))


# ---- merge for the form ----
def _pick(declared_val, inferred: Value) -> dict:
    if declared_val is not None:
        return {"value": declared_val, "source": "declared", "why": "declared in cuprum.toml"}
    return inferred.to_dict()


def _worst_power(inf, ref, currents) -> Value:
    """Highest power of a part over the scenarios (each scenario uses its own cases together)."""
    best = Value()
    for name in dict.fromkeys(c.scenario for c in currents):
        v = part_power(inf, ref, [c for c in currents if c.scenario == name])
        if v.known and (not best.known or v.value > best.value):
            best = v
    return best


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
        out.append({"name": name, "theta_sa": _pick(s.theta_sa if s else None, Value()), "parts": on.get(name, [])})
    return out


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
        row = {"name": n, "kind": _pick(d.kind if d else None, ni.kind), "v_max": _pick(d.v_max if d else None, own[n])}
        top = row["v_max"]["value"]
        rail = kind[n] == "ground" or n in regulated or name_voltage(n) is not None
        low = (Value(top, "inferred", "a supply rail stays at its voltage") if rail and top is not None
               else Value(0, "default", "can fall to 0 V"))
        row["v_min"] = _pick(d.v_min if d else None, low)
        row["moves_with"] = d.moves_with if d else None
        guess = own[n]
        if d and d.v_max is not None and guess.known and n not in inf.guessed and d.v_max < NEAR * guess.value - 0.05:
            row["v_low"] = {"value": guess.value, "why": guess.why}
        nets.append(row)
    return nets


def merged(project, board, netlist, inf=None, declared=None) -> dict:
    inf = inf or infer(project, board, netlist)
    declared = declared or load_declared(project)
    env = {k: _pick(getattr(declared.environment, k), inf.environment[k]) for k in ENV_FIELDS}
    nets = _merged_nets(inf, declared)
    nets.sort(key=lambda x: (KIND_ORDER.index(x["kind"]["value"]) if x["kind"]["value"] in KIND_ORDER else 99, x["name"]))
    currents = []
    for c in declared.currents:
        fa = c.fault_amps
        currents.append({"name": c.name, "net": c.net, "injections": c.injections, "scenario": c.scenario,
                         "fault_amps": ({"value": fa, "source": "declared", "why": "declared in cuprum.toml"} if fa
                                        else inf.fault_amps(c.net).to_dict())})
    parts = []
    for ref, p in inf.parts.items():
        d = declared.parts.get(ref)
        if not (p.candidate or d or is_heatsinked(declared, ref, p)):
            continue
        power = p.power_w
        if not power.known:
            power = _worst_power(inf, ref, declared.currents)
        row = {"ref": ref, "value": p.value, "footprint": p.footprint, "package": p.package, "role": p.role,
               "candidate": p.candidate, "why_candidate": p.why_candidate,
               "power_w": _pick(d.power_w if d else None, power),
               "heatsink": _pick(d.heatsink if d else None, p.heatsink),
               "theta_jb": _pick(d.theta_jb if d else None, p.theta_jb),
               "theta_jc": _pick(d.theta_jc if d else None, Value()),
               "theta_cs": _pick(d.theta_cs if d else None, Value()),
               "sink": _pick(d.sink if d else None, Value(ref, "default", "its own heatsink, named after the part")),
               "t_max_c": _pick(d.t_max_c if d else None, p.t_max_c),
               "rated_volts": p.rated_volts.to_dict(), "rated_watts": p.rated_watts.to_dict(),
               "soa": d.soa if d and d.soa else []}
        parts.append(row)
    parts.sort(key=lambda r: (not r["candidate"], r["ref"]))
    over = declared.environment.copper_um or {}
    stackup = [{"layer": k, "copper_um": ({"value": over[k], "source": "declared", "why": "declared in cuprum.toml"}
                                          if k in over else v.to_dict())} for k, v in inf.stackup.items()]
    return {"environment": env, "stackup": stackup, "corners": corners.merged_corners(declared, env["ambient_c"]["value"]),
            "nets": nets, "currents": currents, "parts": parts, "heatsinks": _heatsinks(declared, inf),
            "pad_proposals": propose_pads(board, netlist, inf, {n["name"]: n["kind"]["value"] for n in nets}),
            "scenarios": list(dict.fromkeys(c.scenario for c in declared.currents)) or ["main"],
            "regulators": [{"ref": r.ref, "type": r.type, "vin_net": r.vin_net, "vout_net": r.vout_net,
                            "sw_net": r.sw_net, "vout": r.vout.to_dict()} for r in inf.regulators.values()],
            "fuses": inf.fuses, "declared": declared.to_dict(),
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
