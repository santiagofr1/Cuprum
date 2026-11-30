"""Per-scenario thermal data shared by the thermal and parts checks: part powers, the solver run, cached on the context."""
import math
from dataclasses import dataclass
from typing import List, Optional

from ..infer_parts import part_power
from ..solvers import thermal_board as tb
from ..values import Value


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


def part_rows(ctx, scenario):
    """(rows, missing): every part whose power is known in this scenario, and the heat candidates whose power is not."""
    cases = ctx.scenario_cfg(scenario)
    rows, missing = [], []
    for ref, p in ctx.inferred.parts.items():
        d = ctx.declared.parts.get(ref)
        if d is not None and d.power_w is not None:
            power = Value(d.power_w, "declared", "declared in cuprum.toml")
        elif p.power_w.known:
            power = p.power_w
        else:
            power = part_power(ctx.inferred, ref, cases)
        if not power.known:
            if p.candidate or d:
                missing.append(ref)
            continue
        rows.append({"ref": ref, "power": power, "value": p.value, "role": p.role,
                     "heatsink": bool(_eff(ctx.declared, ref, "heatsink", p.heatsink.value)),
                     "theta_jb": float(_eff(ctx.declared, ref, "theta_jb", p.theta_jb.value) or 0.0),
                     "t_max": float(_eff(ctx.declared, ref, "t_max_c", p.t_max_c.value)),
                     "theta_source": "declared" if d and d.theta_jb is not None else p.theta_jb.source,
                     "t_max_source": "declared" if d and d.t_max_c is not None else p.t_max_c.source})
    return rows, missing


def pad_center(ctx, ref):
    """(x, y, layer) at the middle of a part's pads, for findings."""
    pads = [p for p in ctx.facts["pads"] if p["ref"] == ref]
    if not pads:
        return None
    return (round(sum(p["x"] for p in pads) / len(pads), 3), round(sum(p["y"] for p in pads) / len(pads), 3),
            pads[0]["layers"][0] if pads[0]["layers"] else None)


def outcome(ctx, scenario, **knobs) -> Outcome:
    """Solve the scenario once (cached); `knobs` (copper_loss, radiation, h_fixed) are for tests and skip the cache."""
    key = ("thermal", scenario)
    if not knobs and key in ctx.cache:
        return ctx.cache[key]
    rows, missing = part_rows(ctx, scenario)
    excluded = [r["ref"] for r in rows if r["heatsink"] and r["power"].value > 0]
    sources = {r["ref"]: r["power"].value for r in rows if not r["heatsink"] and r["power"].value > 0}
    out = Outcome(scenario, rows, excluded, missing)
    env = {"ambient": ctx.env("ambient_c"), "airflow": ctx.env("airflow"), "speed": ctx.env("air_speed_ms") or 0.0}
    board_mm = ctx.facts["stackup"]["board_thickness_mm"]
    ctx.progress(f"Thermal solve of scenario '{scenario}'")
    try:
        out.result = tb.run_scenario(scenario, ctx.board, ctx.stack, board_mm, sources, ctx.scenarios().get(scenario, []),
                                     ctx.dc, env, progress=ctx.progress, **knobs)
        out.seconds = out.result.seconds
    except (ValueError, ArithmeticError) as e:
        out.error = str(e)
    if not knobs:
        ctx.cache[key] = out
    return out


def temp_under(ctx, res, ref):
    """Board temperature under a part: the hottest cell under its pads on the layers they touch (ambient without a result)."""
    pads = [p for p in ctx.facts["pads"] if p["ref"] == ref]
    if res is None or not pads:
        return None
    return max(res.temp_at(p["x"], p["y"], l) for p in pads for l in p["layers"] if l in res.T)


def derate_factor(t_c):
    """Thick-film resistor derating: full power up to 70 C, linear to zero at 155 C."""
    return min(1.0, max(0.0, (155.0 - t_c) / 85.0))


def n_vias_needed(power_w):
    return math.ceil(power_w / 0.25 - 1e-9)
