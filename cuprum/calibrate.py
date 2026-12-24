"""Compare the thermal solve with temperatures measured on the real board ([measurements]), and fit the convection factor and
emissivity to them (`cuprum calibrate`, #52).

The fit is least squares on the difference between measured and calculated rise over the ambient of each measurement, with the
whole thermal solve of the scenario run for every trial. It puts every error of the model into these one or two numbers: a
wrong power or a missing heatsink comes out as a convection factor, so the values of the parts have to be right first."""
import math
from datetime import date

import numpy as np
from scipy.optimize import least_squares

FACTOR_BOUNDS = (0.2, 5.0)
EMISSIVITY_BOUNDS = (0.05, 1.0)
MIN_EFFECT_K = 0.5          # a parameter that moves every point less than this over its range cannot be fitted
MAX_ALIKE = 0.99            # cosine between the two columns of the Jacobian above which they cannot be told apart
STEP = 0.02                 # relative step of the finite differences: far above the noise of the solve


def predict(res, board, point):
    """(temperature, where) the solve gives at a measurement: the board under the point, or the top of a part's case.
    Raises ValueError when there is nothing to compare with."""
    if point.temp_c is None:
        raise ValueError("it has no measured temperature")
    if point.ref:
        part = res.parts.get(point.ref)
        if part is None or "t_case" not in part:
            raise ValueError(f"the case temperature of {point.ref} is not computed: the part needs θjb, θjc, power and no heatsink")
        return part["t_case"], {"x": part["x"], "y": part["y"], "layer": part["layer"], "refs": [point.ref]}
    outer = (res.layers[0], res.layers[-1])
    if point.x is None or point.y is None or point.layer not in outer:
        raise ValueError(f"it needs a part, or x, y and an outer layer ({', '.join(dict.fromkeys(outer))})")
    i, j = int(round((point.y - res.y0) / res.step)), int(round((point.x - res.x0) / res.step))
    ny, nx = res.inside.shape
    if not (0 <= i < ny and 0 <= j < nx and res.inside[i, j]):
        raise ValueError("the point is not on the board")
    return float(res.T[point.layer][i, j]), {"x": point.x, "y": point.y, "layer": point.layer}


def fit(ctx, fit_emissivity=False):
    """{convection_factor, emissivity, fitted, rows: [{name, measured_c, before_c, after_c}], rms_before_k, rms_after_k,
    problems}. `before` is with the factor 1 and the declared emissivity. With `problems` the values are not to be trusted.
    Raises ValueError when there is nothing to fit."""
    from .checks.thermal_data import outcome
    points = dict(ctx.declared.measurements)
    if not points:
        raise ValueError("there are no measurements: declare [measurements.NAME] tables in cuprum.toml")
    names = list(points)
    ambient = ctx.env("ambient_c")
    at = {n: points[n].ambient_c if points[n].ambient_c is not None else ambient for n in names}
    groups = {}
    for n in names:
        scenario = points[n].scenario or "main"
        if scenario not in ctx.scenarios():
            raise ValueError(f"measurement {n}: there is no scenario '{scenario}'")
        groups.setdefault((scenario, at[n]), []).append(n)
    start = [1.0, float(ctx.env("emissivity"))]
    seen = {}

    def computed(factor, emissivity):
        key = (factor, emissivity)
        if key not in seen:
            out = {}
            for (scenario, air), members in groups.items():
                ctx.stop()
                o = outcome(ctx, scenario, override={"ambient": air, "convection_factor": factor, "emissivity": emissivity})
                if o.result is None:
                    raise ValueError(f"the thermal solve of scenario '{scenario}' failed: {o.error}")
                for n in members:
                    try:
                        out[n] = predict(o.result, ctx.board, points[n])[0]
                    except ValueError as e:
                        raise ValueError(f"measurement {n}: {e}") from None
            seen[key] = np.array([out[n] for n in names])
        return seen[key]

    measured = np.array([points[n].temp_c for n in names], float)
    n_free = 2 if fit_emissivity else 1
    if len(names) < n_free:
        raise ValueError("fitting the emissivity too needs at least two measurements")
    values = lambda p: (float(math.exp(p[0])), float(p[1]) if fit_emissivity else start[1])
    lo = [math.log(FACTOR_BOUNDS[0]), EMISSIVITY_BOUNDS[0]][:n_free]
    hi = [math.log(FACTOR_BOUNDS[1]), EMISSIVITY_BOUNDS[1]][:n_free]
    first = np.clip([0.0, start[1]][:n_free], lo, hi)
    problems = []
    # can these points tell the parameters apart at all?
    base = computed(*values(first))
    columns = []
    for k in range(n_free):
        p = np.array(first, float)
        h = STEP if p[k] + STEP <= hi[k] else -STEP
        p[k] += h
        columns.append((computed(*values(p)) - base) / h)
    for k, name in enumerate(("convection factor", "emissivity")[:n_free]):
        if np.abs(columns[k]).max() * (hi[k] - lo[k]) < MIN_EFFECT_K:
            problems.append(f"the measured points hardly depend on the {name}: it cannot be fitted from them")
    if fit_emissivity and not problems:
        a, b = columns
        if abs(float(a @ b) / (np.linalg.norm(a) * np.linalg.norm(b))) > MAX_ALIKE:
            problems.append("convection and emissivity move these points alike: fit the convection factor alone, or measure "
                            "points at very different temperatures")
    p = first
    if not problems:
        solved = least_squares(lambda p: computed(*values(p)) - measured, first, bounds=(lo, hi), diff_step=STEP,
                               xtol=1e-4, ftol=1e-6, max_nfev=40)
        p = solved.x
        for k, name in enumerate(("convection factor", "emissivity")[:n_free]):
            if min(p[k] - lo[k], hi[k] - p[k]) < 1e-3 * (hi[k] - lo[k]):
                problems.append(f"the fit of the {name} ends at its limit: something else is wrong (power of a part, the "
                                "scenario, the point measured)")
    factor, emissivity = values(p)
    before, after = computed(1.0, start[1]), computed(factor, emissivity)
    rms = lambda t: float(np.sqrt(np.mean((t - measured) ** 2)))
    return {"convection_factor": factor, "emissivity": emissivity, "fitted": ["convection_factor", "emissivity"][:n_free],
            "rows": [{"name": n, "measured_c": float(m), "before_c": float(b), "after_c": float(a)}
                     for n, m, b, a in zip(names, measured, before, after)],
            "rms_before_k": rms(before), "rms_after_k": rms(after), "problems": problems}


def write(project, found, today=None):
    """Keep a fit in cuprum.toml as proposed values with their origin. Raises ValueError for one that has problems."""
    from .config import load_declared, save_declared
    if found["problems"]:
        raise ValueError("this fit is not to be kept: " + "; ".join(found["problems"]))
    declared = load_declared(project)
    env = declared.environment
    names = ", ".join(r["name"] for r in found["rows"])
    values = {k: round(found[k], 3) for k in found["fitted"]}
    values["calibration_source"] = (f"cuprum calibrate, {(today or date.today()).isoformat()}: fitted to {names}; rms difference "
                                    f"{found['rms_before_k']:.1f} K before, {found['rms_after_k']:.1f} K after")
    for key, value in values.items():
        setattr(env, key, value)
        if key not in env.proposed:
            env.proposed.append(key)
    save_declared(project, declared)
    return values
