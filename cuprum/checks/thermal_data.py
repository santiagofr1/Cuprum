"""Per-scenario thermal data shared by the thermal and parts checks: part powers, the solver run, cached on the context."""
import math
from dataclasses import dataclass
from typing import List, Optional

from ..engine.registry import Artifact, register_artifact
from ..config import PartSettings, is_heatsinked, sink_of, tree_power
from ..model.settings import source_of
from ..infer_parts import part_power, rail_power
from ..solvers import thermal_board as tb
from ..values import Value, stated


@dataclass
class Outcome:
    scenario: str
    rows: List[dict]                       # parts with a known power: ref, power (Value), heatsink, theta_jb, t_max
    excluded: List[str]                    # heatsink parts, left out of the board heat
    missing: List[str]                     # heat candidates whose power is unknown
    result: Optional[tb.ThermalResult] = None
    error: str = ""
    seconds: float = 0.0


def _eff(declared, ref, attr, inferred):
    d = declared.parts.get(ref)
    v = getattr(d, attr, None) if d else None
    return v if v is not None else inferred


def _rail(ctx, ref):
    """(V²/R, rail) of a resistor from a rail to ground (rail_power)."""
    p = ctx.inferred.parts[ref]
    if p.role != "resistor":
        return Value(), None
    with ctx.unnoted():     # a voltage that changes a power changes the rows, so the key of "thermal": no input of its own
        nets = {net: found for _pin, net in p.pins if (found := ctx.net(net))}
    return rail_power(p, nets)


def _power(ctx, ref, cases, scenario) -> Value:
    """Power of a part in a scenario: declared, else its field, else the power tree, else what the currents say, else
    V²/R of a resistor from a rail to ground."""
    d = ctx.declared.parts.get(ref)
    if d is not None and d.power_w is not None:
        return Value(**stated(d.power_w, "power_w" in d.proposed))
    p = ctx.inferred.parts[ref]
    if p.power_w.known:
        return p.power_w
    found = tree_power(ctx.merged["tree"], ref, scenario)
    if found.known and not any(n["id"] == f"link:{ref}" for n in ctx.merged["tree"]["nodes"]):
        return found
    other = part_power(ctx.inferred, ref, cases)
    # a link may also carry [[currents]] written by hand, which the tree does not know: the larger loss is taken
    best = found if found.known and not (other.known and other.value > found.value) else other
    return best if best.known else _rail(ctx, ref)[0]


def part_rows(ctx, scenario):
    """(rows, missing): every part whose power is known in this scenario, and the heat candidates whose power is not."""
    cases = ctx.scenario_cfg(scenario)
    rows, missing = [], []
    for ref, p in ctx.inferred.parts.items():
        d = ctx.declared.parts.get(ref)
        power = _power(ctx, ref, cases, scenario)
        if not power.known:
            if p.candidate or d:
                missing.append(ref)
            continue
        jc = _eff(ctx.declared, ref, "theta_jc", p.theta_jc.value)
        by_volts, rail = _rail(ctx, ref)
        rows.append({"ref": ref, "power": power, "value": p.value, "role": p.role,
                     "rail": rail if power == by_volts else None,      # the net its power is worked out from
                     "theta_jc": None if jc is None else float(jc),
                     "theta_jc_source": source_of(d, "theta_jc") if d and d.theta_jc is not None else p.theta_jc.source,
                     "heatsink": is_heatsinked(ctx.declared, ref, p),
                     "theta_jb": float(_eff(ctx.declared, ref, "theta_jb", p.theta_jb.value) or 0.0),
                     "t_max": float(_eff(ctx.declared, ref, "t_max_c", p.t_max_c.value)),
                     "theta_source": source_of(d, "theta_jb") if d and d.theta_jb is not None else p.theta_jb.source,
                     "t_max_source": source_of(d, "t_max_c") if d and d.t_max_c is not None else p.t_max_c.source})
    return rows, missing


def sink_rows(ctx, scenario) -> List[dict]:
    """Temperatures of the heatsinked parts in a scenario, from the ambient and the thermal resistances alone (no board solve):
    heatsink Ts = ambient + θsa × ΣP of the parts on it, case Tc = Ts + P × θcs, junction Tj = Tc + P × θjc. What cannot be
    computed is None and `missing` names why; one part of unknown power leaves its whole heatsink without a temperature."""
    cases = ctx.scenario_cfg(scenario)
    on = {ref: (sink_of(ctx.declared, ref), _power(ctx, ref, cases, scenario)) for ref, p in ctx.inferred.parts.items()
          if is_heatsinked(ctx.declared, ref, p)}
    ambient = ctx.env("ambient_c")
    out = []
    for ref, (sink, power) in on.items():
        p, d = ctx.inferred.parts[ref], ctx.declared.parts.get(ref) or PartSettings()
        theta_jc = _eff(ctx.declared, ref, "theta_jc", p.theta_jc.value)
        mates = [r for r, (s, _) in on.items() if s == sink]
        unknown = [r for r in mates if not on[r][1].known]
        s = ctx.declared.heatsinks.get(sink)
        theta_sa = s.theta_sa if s else None
        others = [r for r in unknown if r != ref]
        missing = ([f"power of {ref}"] if not power.known else []) + \
            ([f"power of {', '.join(others)} (same heatsink)"] if others else []) + \
            ([f"θjc of {ref}"] if theta_jc is None else []) + ([f"θcs of {ref}"] if d.theta_cs is None else []) + \
            ([f"θsa of heatsink '{sink}'"] if theta_sa is None else [])
        total = None if unknown else sum(on[r][1].value for r in mates)
        t_sink = None if total is None or theta_sa is None else ambient + theta_sa * total
        t_case = None if t_sink is None or d.theta_cs is None else t_sink + power.value * d.theta_cs
        t_junction = None if t_case is None or theta_jc is None else t_case + power.value * theta_jc
        out.append({"ref": ref, "value": p.value, "sink": sink, "power": power, "mates": {r: on[r][1] for r in mates}, "total_w": total,
                    "theta_jc": theta_jc, "theta_cs": d.theta_cs, "theta_sa": theta_sa, "missing": missing,
                    "t_sink": t_sink, "t_case": t_case, "t_junction": t_junction,
                    "t_max": float(_eff(ctx.declared, ref, "t_max_c", p.t_max_c.value)),
                    "t_max_source": source_of(d, "t_max_c") if d.t_max_c is not None else p.t_max_c.source,
                    "heatsink_source": source_of(d, "heatsink") if d.heatsink is not None else p.heatsink.source,
                    "sink_source": source_of(d, "sink") if d.sink else "default",
                    "theta_jc_source": source_of(d, "theta_jc") if d.theta_jc is not None else p.theta_jc.source,
                    "theta_cs_source": source_of(d, "theta_cs"),
                    "theta_sa_source": source_of(s, "theta_sa")})
    return out


def pad_center(ctx, ref):
    """(x, y, layer) at the middle of a part's pads, for findings."""
    pads = [p for p in ctx.facts["pads"] if p["ref"] == ref]
    if not pads:
        return None
    return (round(sum(p["x"] for p in pads) / len(pads), 3), round(sum(p["y"] for p in pads) / len(pads), 3),
            pads[0]["layers"][0] if pads[0]["layers"] else None)


def _packages(ctx, rows):
    """{ref: data} of the parts on the board that give both θjb and θjc: the two-resistor model. The body is the box of the
    footprint's fabrication layer."""
    out = {}
    for r in rows:
        if r["heatsink"] or r["theta_jc"] is None or r["theta_jb"] <= 0 or r["power"].value <= 0:
            continue
        fp = ctx.board.footprint(r["ref"])
        if fp is not None:
            out[r["ref"]] = {"theta_jb": r["theta_jb"], "theta_jc": r["theta_jc"], "box": fp.fab_box, "side": fp.side}
    return out


def _scenario(ctx, scenario):
    """Everything the solve of a scenario takes, but the board."""
    rows, missing = part_rows(ctx, scenario)
    env = {"ambient": ctx.env("ambient_c"), "airflow": ctx.env("airflow"), "speed": ctx.env("air_speed_ms") or 0.0,
           "convection_factor": ctx.env("convection_factor"), "emissivity": ctx.env("emissivity")}
    return rows, missing, env


def _key(ctx, scenario):
    cases = ctx.scenarios().get(scenario, [])
    return [scenario, ctx.input_key("board"), ctx.stack, ctx.board_thickness_mm, *_scenario(ctx, scenario), [[c.name, ctx.artifact_key("dc", c.index)] for c in cases]]


def _solve(ctx, scenario, override=None, **knobs):
    """`override` replaces values of the environment (ambient, convection_factor, emissivity), to compare with measurements."""
    rows, missing, env = _scenario(ctx, scenario)
    env |= override or {}
    excluded = [r["ref"] for r in rows if r["heatsink"] and r["power"].value > 0]
    sources = {r["ref"]: r["power"].value for r in rows if not r["heatsink"] and r["power"].value > 0}
    out = Outcome(scenario, rows, excluded, missing)
    ctx.progress(f"Thermal solve of scenario '{scenario}'")
    try:
        out.result = tb.run_scenario(scenario, ctx.board, ctx.stack, ctx.board_thickness_mm, sources,
                                     ctx.scenarios().get(scenario, []), ctx.dc, env, progress=ctx.progress, stop=ctx.stop,
                                     packages=_packages(ctx, rows), **knobs)
        out.seconds = out.result.seconds
        out.result.heatsinks = list(excluded)
    except (ValueError, ArithmeticError) as e:
        out.error = str(e)
    return out


def outcome(ctx, scenario, **knobs) -> Outcome:
    """The thermal solve of a scenario; `knobs` (override, and copper_loss, radiation, h_fixed for tests) always solve again."""
    return _solve(ctx, scenario, **knobs) if knobs else ctx.artifact("thermal", scenario)


register_artifact(Artifact("thermal", lambda ctx: list(ctx.scenarios()), _key, _solve,
                           needs=lambda ctx, name: [("dc", c.index) for c in ctx.scenarios().get(name, [])]))


def temp_under(ctx, res, ref):
    """Board temperature under a part: the hottest cell under its pads on the layers they touch (ambient without a result).
    Of a part that heats, the value of the solve itself, read on the refined cells."""
    pads = [p for p in ctx.facts["pads"] if p["ref"] == ref]
    if res is None or not pads:
        return None
    if ref in res.parts:
        return res.parts[ref]["t_board"]
    return max(res.temp_at(p["x"], p["y"], l) for p in pads for l in p["layers"] if l in res.T)


def derate_factor(t_c):
    """Thick-film resistor derating: full power up to 70 C, linear to zero at 155 C."""
    return min(1.0, max(0.0, (155.0 - t_c) / 85.0))


def n_vias_needed(power_w):
    return math.ceil(power_w / 0.25 - 1e-9)
