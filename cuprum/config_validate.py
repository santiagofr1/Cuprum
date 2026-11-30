"""Validation of declared values before saving (messages in Spanish, with the field path)."""
import math

from .config import AIRFLOW, ENV_ALL, FABS, KINDS, PART_FIELDS, declared_from_dict

TOP = {"environment", "nets", "currents", "parts"}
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
        return None, [{"path": "", "message": "El cuerpo debe ser un objeto"}]
    for k in raw:
        if k not in TOP:
            err(k, f"Campo desconocido: {k}")

    def dict_of(key):
        v = raw.get(key, {})
        if not isinstance(v, dict):
            err(key, "Debe ser un objeto")
            return {}
        return v

    env = dict_of("environment")
    for k, v in env.items():
        p = f"environment.{k}"
        if k not in ENV_ALL:
            err(p, f"Campo desconocido: {k}")
        elif k == "copper_um":
            if not isinstance(v, dict):
                err(p, "Debe ser un objeto {capa: µm}")
            for lname, um in (v.items() if isinstance(v, dict) else []):
                if lname not in ctx.layers:
                    err(f"{p}.{lname}", f"La capa {lname} no existe")
                elif not _num(um) or um <= 0:
                    err(f"{p}.{lname}", "Debe ser un número finito > 0")
        elif k == "airflow" and v not in AIRFLOW:
            err(p, "Debe ser natural o forced")
        elif k == "fab" and v not in FABS:
            err(p, "Debe ser generic, jlcpcb o pcbway")
        elif k in NUM_ENV:
            lo = NUM_ENV[k][0]
            if not _num(v):
                err(p, "Debe ser un número finito")
            elif v < lo:
                err(p, f"Debe ser ≥ {lo}")
    for name, s in dict_of("nets").items():
        p = f'nets."{name}"'
        if not isinstance(s, dict):
            err(p, "Debe ser un objeto")
            continue
        for k, v in s.items():
            if k == "kind":
                if v not in KINDS:
                    err(f"{p}.kind", "Tipo inválido: " + ", ".join(KINDS))
            elif k == "v_max":
                if not _num(v) or v < 0:
                    err(f"{p}.v_max", "Debe ser un número finito ≥ 0")
            else:
                err(f"{p}.{k}", f"Campo desconocido: {k}")
    cases = raw.get("currents", [])
    if not isinstance(cases, list):
        err("currents", "Debe ser una lista")
        cases = []
    seen = set()
    for i, c in enumerate(cases):
        _case(i, c, ctx, errs, seen)
    for ref, s in dict_of("parts").items():
        p = f"parts.{ref}"
        if not isinstance(s, dict):
            err(p, "Debe ser un objeto")
            continue
        for k, v in s.items():
            if k == "heatsink":
                if not isinstance(v, bool):
                    err(f"{p}.heatsink", "Debe ser verdadero o falso")
            elif k in ("power_w", "theta_jb", "t_max_c"):
                if not _num(v) or (k != "t_max_c" and v < 0):
                    err(f"{p}.{k}", "Debe ser un número finito" + ("" if k == "t_max_c" else " ≥ 0"))
            elif k == "soa":
                if not (isinstance(v, list) and all(isinstance(q, list) and len(q) == 2 and all(_num(z) and z >= 0 for z in q) for q in v)):
                    err(f"{p}.soa", "Debe ser una lista de pares [V, A] ≥ 0")
            else:
                err(f"{p}.{k}", f"Campo desconocido: {k}")
    if errs:
        return None, errs
    return declared_from_dict(raw), []


def _case(i, c, ctx, errs, seen):
    p = f"currents[{i}]"
    err = lambda path, msg: errs.append({"path": path, "message": msg})
    if not isinstance(c, dict):
        return err(p, "Debe ser un objeto")
    name, net = c.get("name"), c.get("net")
    if not isinstance(name, str) or not name.strip():
        err(f"{p}.name", "Falta el nombre del caso")
    elif name in seen:
        err(f"{p}.name", f"Ya hay un caso llamado «{name}»")
    else:
        seen.add(name)
    if net not in ctx.net_names:
        err(f"{p}.net", f"La red «{net}» no existe en la placa")
    fa = c.get("fault_amps", 0)
    if not _num(fa) or fa < 0:
        err(f"{p}.fault_amps", "Debe ser un número finito ≥ 0")
    inj = c.get("injections", [])
    if not isinstance(inj, list):
        return err(f"{p}.injections", "Debe ser una lista")
    total, ok = 0.0, True
    for j, it in enumerate(inj):
        q = f"{p}.injections[{j}]"
        if not isinstance(it, dict):
            err(q, "Debe ser un objeto")
            ok = False
            continue
        if not _num(it.get("amps")):
            err(f"{q}.amps", "Debe ser un número finito")
            ok = False
        else:
            total += it["amps"]
        if "pad" in it:
            padnet = ctx.pad_net(it["pad"])
            if padnet is None:
                err(f"{q}.pad", f"El pad {it['pad']} no existe en la placa")
            elif padnet != net:
                err(f"{q}.pad", f"El pad {it['pad']} está en la red «{padnet}», no en «{net}»")
        elif all(k in it for k in ("x", "y", "layer")):
            if not (_num(it["x"]) and _num(it["y"])):
                err(f"{q}.x", "Las coordenadas deben ser números finitos")
            elif it["layer"] not in ctx.layers:
                err(f"{q}.layer", f"La capa {it['layer']} no existe")
            elif net in ctx.net_names and not ctx.point_in_net(it["x"], it["y"], it["layer"], net):
                err(f"{q}", f"El punto ({it['x']}, {it['y']}) no está sobre cobre de «{net}» en {it['layer']}")
        else:
            err(q, "Falta el pad o las coordenadas x, y, layer")
    if ok and inj and abs(total) > 1e-6:
        err(f"{p}.injections", f"Las corrientes no suman 0 (suma = {total:g} A)")
