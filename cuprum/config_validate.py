"""Validation of declared values before saving (messages in English, with the field path). What a value may be comes
from the schema (model/settings.py); here is only what depends on the board or on several values."""
from .model.settings import (CurrentCase, Corners, Environment, HeatsinkSettings, Injection, NetSettings, PartSettings, Settings,
                             TREE_TABLES, BarrierSettings, CopperUm, FilterSettings, InsulationSettings, WhatIf, WhatIfCopper,
                             WhatIfDielectric, EnclosureSettings, HoleSettings, MeasurementSettings, MountingSettings, declared_from_dict, message, names, problem, proposable)

TOP = set(names(Settings)) - {"schema", "accept", "run"}       # what a client may send: the rest is not in the form


class Ctx:
    """What validation needs to know about the board."""

    def __init__(self, net_names, layers, pad_net, point_in_net, refs=None, dielectrics=(), checks=None):
        self.net_names, self.layers, self.pad_net, self.point_in_net = set(net_names), list(layers), pad_net, point_in_net
        self.refs = None if refs is None else set(refs)
        self.dielectrics = list(dielectrics)
        self.checks = checks            # those of the project, with its rules; None: the built-in ones

    def pad(self, ref):
        return self.pad_net(ref) if isinstance(ref, str) else None


def _marks(p, cls, marks, err):
    allowed = proposable(cls)
    if not isinstance(marks, list) or not all(isinstance(k, str) and k in allowed for k in marks):
        err(f"{p}.proposed", "Must be a list of: " + ", ".join(allowed))


def _fields(p, cls, table, err, board=None):
    """Every key of a table against the schema; `board[key]` then says what is wrong with a value that fits it."""
    if not isinstance(table, dict):
        return err(p, "Must be an object")
    for k, v in table.items():
        if k == "proposed":
            _marks(p, cls, v, err)
        elif k not in names(cls):
            err(f"{p}.{k}", f"Unknown field: {k}")
        elif msg := problem(cls, k, v):
            err(f"{p}.{k}", msg)
        elif board and k in board:
            board[k](f"{p}.{k}", v)


def _what_if(table, ctx, err):
    for key, v in table.items():
        hint, known, what = {"copper_um": (WhatIfCopper, ctx.layers, "Layer"),
                             "dielectric_mm": (WhatIfDielectric, ctx.dielectrics, "Dielectric")}.get(key, (None, None, None))
        if hint is None:
            err(f"what_if.{key}", f"Unknown field: {key}")
        elif not isinstance(v, dict):
            err(f"what_if.{key}", problem(WhatIf, key, v))
        else:
            for name, thickness in v.items():
                if name not in known:
                    err(f"what_if.{key}.{name}", f"{what} {name} does not exist")
                elif msg := message(hint, thickness):
                    err(f"what_if.{key}.{name}", msg)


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
        if k == "copper_um" and isinstance(v, dict):
            for lname, um in v.items():
                if lname not in ctx.layers:
                    err(f"environment.copper_um.{lname}", f"Layer {lname} does not exist")
                elif problem(Environment, k, {lname: um}):
                    err(f"environment.copper_um.{lname}", message(CopperUm, um))
        else:
            _fields("environment", Environment, {k: v}, err)
    _fields("corners", Corners, dict_of("corners"), err)
    _what_if(dict_of("what_if"), ctx, err)
    _fields("insulation", InsulationSettings, dict_of("insulation"), err)
    for check_id, s in dict_of("filters").items():
        _filter(check_id, s, ctx.checks, err)
    _fields("mounting", MountingSettings, dict_of("mounting"), err)
    for name, s in dict_of("enclosure").items():
        p = f"enclosure.{name}"
        if not name.strip():
            err(p, "It needs a name")
        _fields(p, EnclosureSettings, s, err)
        if isinstance(s, dict):
            for k in REQUIRED["EnclosureSettings"]:
                if k not in s:
                    err(f"{p}.{k}", "Required")
    for ref, s in dict_of("holes").items():
        _fields(f"holes.{ref}", HoleSettings, s, err)
    for name, s in dict_of("barriers").items():
        _barrier(f"barriers.{name}", name, s, ctx, err)
    for name, s in dict_of("nets").items():
        def v_min(path, v, top=s):
            if problem(NetSettings, "v_max", top.get("v_max")) is None and v > top["v_max"]:
                err(path, problem(NetSettings, "v_min", None))

        def moves_with(path, v, name=name):
            if v not in ctx.net_names or v == name:
                err(path, problem(NetSettings, "moves_with", None))

        def pair(path, v, name=name):
            if v not in ctx.net_names or v == name:
                err(path, problem(NetSettings, "pair", None))
        _fields(f'nets."{name}"', NetSettings, s, err, {"v_min": v_min, "moves_with": moves_with, "pair": pair})
    cases = raw.get("currents", [])
    if not isinstance(cases, list):
        err("currents", "Must be a list")
        cases = []
    seen = set()
    for i, c in enumerate(cases):
        _case(i, c, ctx, err, seen)

    def sense_ref(path, v):
        if ctx.pad(v) is None:
            err(path, problem(PartSettings, "sense_ref", None))
    for ref, s in dict_of("parts").items():
        _fields(f"parts.{ref}", PartSettings, s, err, {"sense_ref": sense_ref})
    for name, s in dict_of("heatsinks").items():
        if not name.strip():
            err(f"heatsinks.{name}", "The heatsink needs a name")
        _fields(f"heatsinks.{name}", HeatsinkSettings, s, err)
    for name, s in dict_of("measurements").items():
        _measurement(f"measurements.{name}", name, s, ctx, err)
    for key, cls in TREE_TABLES.items():
        for name, s in dict_of(key).items():
            _element(f"{key}.{name}", cls, name, s, ctx, err)
    if errs:
        return None, errs
    return declared_from_dict(raw), []


def _measurement(p, name, s, ctx, err):
    """One measured temperature: at x, y on a layer of the board, or on top of a part."""
    def layer(path, v):
        if v not in ctx.layers:
            err(path, f"Layer {v} does not exist")

    def ref(path, v):
        if ctx.refs is not None and v not in ctx.refs:
            err(path, f"Part {v} does not exist")
    if not name.strip():
        err(p, "It needs a name")
    _fields(p, MeasurementSettings, s, err, {"layer": layer, "ref": ref})
    if not isinstance(s, dict):
        return
    if s.get("temp_c") is None:
        err(f"{p}.temp_c", "The measured temperature is missing")
    point = [k for k in ("x", "y", "layer") if s.get(k) is not None]
    if (s.get("ref") is None) != (len(point) == 3) or (s.get("ref") is not None and point):
        err(p, "Give either a part (ref) or a point (x, y and layer)")


def _filter(check_id, s, checks, err):
    """One [filters."check.id"]: the check can be filtered and every pattern is about what it judges."""
    from .checks import all_checks, filters                    # the checks import the configuration
    p = f'filters."{check_id}"'
    check = next((c for c in (all_checks() if checks is None else checks) if c.id == check_id), None)
    if check is None:
        return err(p, f"Unknown check id: {check_id}")
    if check.blocked:
        return                      # an untrusted rule: what it judges is not read from its file
    if check.scope is None:
        return err(p, f"The check {check_id} cannot be filtered")

    def patterns(path, v):
        for text in v:
            if why := filters.pattern_problem(text, check.scope.objects):
                err(path, why)
    _fields(p, FilterSettings, s, err, {"include": patterns, "exclude": patterns})


def _barrier(p, name, s, ctx, err):
    """One isolation barrier: its two sides are nets of the board, and no net is on both."""
    def nets(path, v):
        missing = [n for n in v if n not in ctx.net_names]
        if missing:
            err(path, f"Net '{missing[0]}' does not exist on the board")
    if not name.strip():
        err(p, "It needs a name")
    _fields(p, BarrierSettings, s, err, {"a": nets, "b": nets})
    if not isinstance(s, dict):
        return
    for k in REQUIRED["BarrierSettings"]:
        if k not in s:
            err(f"{p}.{k}", "Required")
    rms, peak = s.get("working_v_rms"), s.get("working_v_peak")
    if all(type(v) in (int, float) for v in (rms, peak)) and peak < rms:
        err(f"{p}.working_v_peak", "The peak cannot be below the r.m.s. voltage")
    sides = [s.get(k) for k in ("a", "b")]
    if all(isinstance(x, list) and all(isinstance(n, str) for n in x) for x in sides):
        both = sorted(set(sides[0]) & set(sides[1]))
        if both:
            err(f"{p}.b", f"Net '{both[0]}' is on both sides")


REQUIRED = {"BarrierSettings": ("a", "b", "insulation"), "SourceSettings": ("supply", "ground", "volts"), "LoadSettings": ("supply", "ground", "amps"), "RegulatorSettings": (),
            "LinkSettings": (),
            "EnclosureSettings": ("side", "max_height_mm")}


def _element(p, cls, name, s, ctx, err):
    """One table of the power tree."""
    def pads(path, v):
        nets = [ctx.pad(x) for x in v]
        missing = [x for x, n in zip(v, nets) if n is None]
        if missing:
            err(path, f"Pad {missing[0]} does not exist on the board")
        elif len(set(nets)) > 1:
            err(path, "The pads of a list must be on one net, not on " + " and ".join(sorted(set(nets))))
    if not name.strip():
        err(p, "It needs a name")
    _fields(p, cls, s, err, {k: pads for k in ("supply", "ground", "input", "output", "output_ground", "sense", "sense_ground", "a", "b")})
    if not isinstance(s, dict):
        return
    for k in REQUIRED[cls.__name__]:
        if k not in s:
            err(f"{p}.{k}", "Required")
    if cls.__name__ == "LinkSettings":
        sides = [k for k in ("a", "b") if k in s]
        if len(sides) == 1:
            err(f"{p}.{'b' if sides == ['a'] else 'a'}", "Required when the other side is given")
        elif sides and all(isinstance(s[k], list) and s[k] for k in sides):
            nets = [ctx.pad(s[k][0]) for k in sides]
            if nets[0] is not None and nets[0] == nets[1]:
                err(f"{p}.b", "Both sides are on the same net")
        elif not sides and ctx.refs is not None and name not in ctx.refs:
            err(p, f"Part {name} does not exist on the board")
    if cls.__name__ == "RegulatorSettings":
        if ctx.refs is not None and name not in ctx.refs:
            err(p, f"Part {name} does not exist on the board")
        kind = s.get("type")
        for k, kinds in (("output_ground", ("isolated",)), ("quiescent_a", ("linear",)), ("efficiency", ("switching", "isolated"))):
            if k in s and kind is not None and kind not in kinds:
                err(f"{p}.{k}", f"Only of a {' or '.join(kinds)} regulator")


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


def _case(i, c, ctx, err, seen):
    p = f"currents[{i}]"
    if not isinstance(c, dict):
        return err(p, "Must be an object")
    for k in c:
        if k == "proposed":
            _marks(p, CurrentCase, c[k], err)
        elif k not in names(CurrentCase):
            err(f"{p}.{k}", f"Unknown field: {k}")
    name, net = c.get("name"), c.get("net")
    if msg := problem(CurrentCase, "name", name):
        err(f"{p}.name", msg)
    elif name in seen:
        err(f"{p}.name", f"A case named '{name}' already exists")
    else:
        seen.add(name)
    if not isinstance(net, str) or net not in ctx.net_names:
        err(f"{p}.net", f"Net '{net}' does not exist on the board")
    for k, default in (("scenario", "main"), ("fault_amps", 0)):
        if msg := problem(CurrentCase, k, c.get(k, default)):
            err(f"{p}.{k}", msg)
    inj = c.get("injections", [])
    if not isinstance(inj, list):
        return err(f"{p}.injections", problem(CurrentCase, "injections", None))
    total, ok = 0.0, True
    for j, it in enumerate(inj):
        q = f"{p}.injections[{j}]"
        if not isinstance(it, dict):
            err(q, "Must be an object")
            ok = False
            continue
        for k in it:
            if k not in Injection.__annotations__:
                err(f"{q}.{k}", f"Unknown field: {k}")
        if msg := problem(Injection, "amps", it.get("amps")):
            err(f"{q}.amps", msg)
            ok = False
        else:
            total += it["amps"]
        if "pad" in it:
            padnet = ctx.pad(it["pad"])
            if padnet is None:
                err(f"{q}.pad", f"Pad {it['pad']} does not exist on the board")
            elif padnet != net:
                err(f"{q}.pad", f"Pad {it['pad']} is on net '{padnet}', not '{net}'")
        elif all(k in it for k in ("x", "y", "layer")):
            if msg := problem(Injection, "x", it["x"]) or problem(Injection, "y", it["y"]):
                err(f"{q}.x", msg)
            elif it["layer"] not in ctx.layers:
                err(f"{q}.layer", f"Layer {it['layer']} does not exist")
            elif isinstance(net, str) and net in ctx.net_names and not ctx.point_in_net(it["x"], it["y"], it["layer"], net):
                err(f"{q}", f"Point ({it['x']}, {it['y']}) is not on copper of '{net}' on {it['layer']}")
        else:
            err(q, "Needs a pad or the coordinates x, y, layer")
    if ok and (len(inj) < 2 or not (any(it["amps"] > 0 for it in inj) and any(it["amps"] < 0 for it in inj))):
        err(f"{p}.injections", "A case needs at least one entry and one exit point")
    elif ok and abs(total) > 1e-6:
        err(f"{p}.injections", f"The currents do not sum to 0 (sum = {total:g} A)")
