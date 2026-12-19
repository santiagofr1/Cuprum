"""Validation of declared values before saving (messages in English, with the field path)."""
import math

from .config import AIRFLOW, ENV_ALL, FABS, KINDS, PART_FIELDS, declared_from_dict
from .corners import FIELDS

TOP = {"environment", "nets", "currents", "parts", "heatsinks", "corners"}
NUM_ENV = {"ambient_c": (-100, None), "air_speed_ms": (0, None), "copper_rise_c": (0, None)}


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


class Ctx:
    """What validation needs to know about the board."""

    def __init__(self, net_names, layers, pad_net, point_in_net):
        self.net_names, self.layers, self.pad_net, self.point_in_net = set(net_names), list(layers), pad_net, point_in_net


def validate(raw, ctx: Ctx):
    """Returns (Declared or None, [{path, message}])."""
    errs = []
    err = lambda path, msg: errs.append({"path": path, "message": msg})
    if not isinstance(raw, dict):
        return None, [{"path": "", "message": "The body must be an object"}]
    for k in raw:
        if k not in TOP:
            err(k, f"Unknown field: {k}")

    def dict_of(key):
        v = raw.get(key, {})
        if not isinstance(v, dict):
            err(key, "Must be an object")
            return {}
        return v

    env = dict_of("environment")
    for k, v in env.items():
        p = f"environment.{k}"
        if k not in ENV_ALL:
            err(p, f"Unknown field: {k}")
        elif k == "copper_um":
            if not isinstance(v, dict):
                err(p, "Must be an object {layer: µm}")
            for lname, um in (v.items() if isinstance(v, dict) else []):
                if lname not in ctx.layers:
                    err(f"{p}.{lname}", f"Layer {lname} does not exist")
                elif not _num(um) or um <= 0:
                    err(f"{p}.{lname}", "Must be a finite number > 0")
        elif k == "airflow" and v not in AIRFLOW:
            err(p, "Must be natural or forced")
        elif k == "fab" and v not in FABS:
            err(p, "Must be generic, jlcpcb or pcbway")
        elif k in NUM_ENV:
            lo = NUM_ENV[k][0]
            if not _num(v):
                err(p, "Must be a finite number")
            elif v < lo:
                err(p, f"Must be ≥ {lo}")
    for k, v in dict_of("corners").items():
        if k not in FIELDS:
            err(f"corners.{k}", f"Unknown field: {k}")
        elif not _num(v) or not FIELDS[k][0] <= v <= FIELDS[k][1]:
            err(f"corners.{k}", f"Must be between {FIELDS[k][0]} and {FIELDS[k][1]}")
    for name, s in dict_of("nets").items():
        p = f'nets."{name}"'
        if not isinstance(s, dict):
            err(p, "Must be an object")
            continue
        for k, v in s.items():
            if k == "kind":
                if v not in KINDS:
                    err(f"{p}.kind", "Invalid kind: " + ", ".join(KINDS))
            elif k == "v_max":
                if not _num(v) or v < 0:
                    err(f"{p}.v_max", "Must be a finite number ≥ 0")
            elif k == "v_min":
                if not _num(v) or (_num(s.get("v_max")) and v > s["v_max"]):
                    err(f"{p}.v_min", "Must be a finite number, not above v_max")
            elif k == "moves_with":
                if v not in ctx.net_names or v == name:
                    err(f"{p}.moves_with", "Must be another net of the board")
            else:
                err(f"{p}.{k}", f"Unknown field: {k}")
    cases = raw.get("currents", [])
    if not isinstance(cases, list):
        err("currents", "Must be a list")
        cases = []
    seen = set()
    for i, c in enumerate(cases):
        _case(i, c, ctx, errs, seen)
    for ref, s in dict_of("parts").items():
        p = f"parts.{ref}"
        if not isinstance(s, dict):
            err(p, "Must be an object")
            continue
        for k, v in s.items():
            if k == "heatsink":
                if not isinstance(v, bool):
                    err(f"{p}.heatsink", "Must be true or false")
            elif k == "sense_ref":
                if not isinstance(v, str) or ctx.pad_net(v) is None:
                    err(f"{p}.sense_ref", "Must be a pad of the board")
            elif k == "sink":
                if not isinstance(v, str) or not v.strip():
                    err(f"{p}.sink", "Must be a heatsink name")
            elif k in ("power_w", "theta_jb", "theta_jc", "theta_cs", "t_max_c"):
                if not _num(v) or (k != "t_max_c" and v < 0):
                    err(f"{p}.{k}", "Must be a finite number" + ("" if k == "t_max_c" else " ≥ 0"))
            elif k == "soa":
                if not (isinstance(v, list) and all(isinstance(q, list) and len(q) == 2 and all(_num(z) and z >= 0 for z in q) for q in v)):
                    err(f"{p}.soa", "Must be a list of [V, A] pairs ≥ 0")
            else:
                err(f"{p}.{k}", f"Unknown field: {k}")
    for name, s in dict_of("heatsinks").items():
        p = f"heatsinks.{name}"
        if not name.strip():
            err(p, "The heatsink needs a name")
        if not isinstance(s, dict):
            err(p, "Must be an object")
            continue
        for k, v in s.items():
            if k != "theta_sa":
                err(f"{p}.{k}", f"Unknown field: {k}")
            elif not _num(v) or v < 0:
                err(f"{p}.theta_sa", "Must be a finite number ≥ 0")
    if errs:
        return None, errs
    return declared_from_dict(raw), []


def validate_selection(raw, known):
    """Body of PUT /api/run-selection, {"checks": [ids] | null}. Returns (ids or None, error message or None)."""
    if not isinstance(raw, dict) or "checks" not in raw:
        return None, 'The body must be {"checks": [ids] or null}'
    ids = raw["checks"]
    if ids is None:
        return None, None
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        return None, "checks must be a list of check ids or null"
    unknown = [i for i in ids if i not in known]
    return (None, "Unknown check ids: " + ", ".join(unknown)) if unknown else (ids, None)


def _case(i, c, ctx, errs, seen):
    p = f"currents[{i}]"
    err = lambda path, msg: errs.append({"path": path, "message": msg})
    if not isinstance(c, dict):
        return err(p, "Must be an object")
    name, net = c.get("name"), c.get("net")
    if not isinstance(name, str) or not name.strip():
        err(f"{p}.name", "The case needs a name")
    elif name in seen:
        err(f"{p}.name", f"A case named '{name}' already exists")
    else:
        seen.add(name)
    if net not in ctx.net_names:
        err(f"{p}.net", f"Net '{net}' does not exist on the board")
    sc = c.get("scenario", "main")
    if not isinstance(sc, str) or not sc.strip():
        err(f"{p}.scenario", "The scenario needs a name")
    fa = c.get("fault_amps", 0)
    if not _num(fa) or fa < 0:
        err(f"{p}.fault_amps", "Must be a finite number ≥ 0")
    inj = c.get("injections", [])
    if not isinstance(inj, list):
        return err(f"{p}.injections", "Must be a list")
    total, ok = 0.0, True
    for j, it in enumerate(inj):
        q = f"{p}.injections[{j}]"
        if not isinstance(it, dict):
            err(q, "Must be an object")
            ok = False
            continue
        if not _num(it.get("amps")):
            err(f"{q}.amps", "Must be a finite number")
            ok = False
        else:
            total += it["amps"]
        if "pad" in it:
            padnet = ctx.pad_net(it["pad"])
            if padnet is None:
                err(f"{q}.pad", f"Pad {it['pad']} does not exist on the board")
            elif padnet != net:
                err(f"{q}.pad", f"Pad {it['pad']} is on net '{padnet}', not '{net}'")
        elif all(k in it for k in ("x", "y", "layer")):
            if not (_num(it["x"]) and _num(it["y"])):
                err(f"{q}.x", "Coordinates must be finite numbers")
            elif it["layer"] not in ctx.layers:
                err(f"{q}.layer", f"Layer {it['layer']} does not exist")
            elif net in ctx.net_names and not ctx.point_in_net(it["x"], it["y"], it["layer"], net):
                err(f"{q}", f"Point ({it['x']}, {it['y']}) is not on copper of '{net}' on {it['layer']}")
        else:
            err(q, "Needs a pad or the coordinates x, y, layer")
    if ok and (len(inj) < 2 or not (any(it["amps"] > 0 for it in inj) and any(it["amps"] < 0 for it in inj))):
        err(f"{p}.injections", "A case needs at least one entry and one exit point")
    elif ok and abs(total) > 1e-6:
        err(f"{p}.injections", f"The currents do not sum to 0 (sum = {total:g} A)")
