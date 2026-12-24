"""Current checks: density, capacity without data, vias, fusing."""
import math

import numpy as np
from scipy import ndimage

from ..geometry import Grid
from ..solvers import width as W
from ..solvers.dc import pad_cells
from ..solvers.sections import cross_sections

from . import Check, Finding, Result, filters, fmt, register
from ..engine.registry import Artifact, register_artifact
from .context import Context, case_indices
from .maps import RATIO_STOPS, arrows, overlay

WARN_RATIO = 0.8
DEDUP_MM = 2.0
MAX_FINDINGS = 40
INJECTION_MARGIN_MM = 1.0
CONCENTRATION = 2.5      # a cell this many times denser than the average of its section is a concentration peak
MAX_PEAKS = 10


def layer_fields(sec, js, copper_um, dt, k, zone=False):
    """Maps of one layer from its cross sections and current density: section width and current, the IPC-2221 current
    of that width, their ratio, and the concentration peaks (cell density / the density IPC allows on average across
    the section, only on cells CONCENTRATION times denser than that average). Both maps are 0 inside `zone`."""
    w, amps = sec.width, sec.amps
    allowed = W.ipc_current(w, copper_um, dt, k)
    ratio = np.where(w > 0, amps / np.maximum(allowed, 1e-12), 0.0)
    wide = np.maximum(w, 1e-12)
    peak = np.where((w > 0) & (js >= CONCENTRATION * amps / wide), js * wide / np.maximum(allowed, 1e-12), 0.0)
    zone = np.zeros(w.shape, bool) | zone
    ratio[zone] = 0.0
    peak[zone] = 0.0
    return dict(sec=sec, w=w, amps=amps, allowed=allowed, ratio=ratio, js=js, peak=peak)


def _case_sections(ctx, index):
    case = ctx.case(index)
    res = ctx.dc(case)
    out = {}
    for name in res.stack.names:
        def say(msg=f"Cross sections of {name} ({case.name})"):
            ctx.progress(msg)
        say()
        out[name] = cross_sections(res.V[name], res.edges(name), res.Jx[name], res.Jy[name], res.step, say, res.exact.get(name))
    return out


def case_fields(ctx: Context, case):
    """layer_fields of every layer from the DC solution of a case; see solvers/sections.py."""
    key = ("fields", case.index)
    ctx.note("settings.environment", "board")
    if key not in ctx.cache:
        res, sections = ctx.dc(case), ctx.artifact("sections", case.index)
        skip = _source_zones(ctx, case, res)
        ctx.cache[key] = {name: layer_fields(sections[name], res.Js[name], res.stack.copper_um[name], ctx.env("copper_rise_c"), ctx.k_ipc(name),
                                             skip.get(name, False)) for name in res.stack.names}
    return ctx.cache[key]


def _source_zones(ctx, case, res):
    """Cells around the injection pads (and free points), left out of the verdict: there the current spreads from copper
    that the pad, its lead and solder carry, and the model only assumes how it enters. Sections of cells outside may run
    through these zones: their current is still the one that crosses them."""
    zones = {}
    iters = max(1, int(round(INJECTION_MARGIN_MM / res.step)))
    for inj in case.injections:
        if inj.pads:
            cells = pad_cells(res.grid, res.stack, inj.pads, res.live)
        elif inj.point:
            x, y, lname = inj.point
            m = np.zeros((res.grid.ny, res.grid.nx), bool)
            i, j = res.grid.cell(x, y)
            if 0 <= i < m.shape[0] and 0 <= j < m.shape[1]:
                m[i, j] = True
            cells = [(lname, m)]
        else:
            cells = []
        for name, m in cells:
            zones[name] = zones.get(name, False) | ndimage.binary_dilation(m, iterations=iters)
    return zones


def hotspots(res, per_layer, thresh, limit=MAX_FINDINGS, dist=DEDUP_MM, sections=None):
    """Worst cell of each connected region above `thresh` (map per layer), deduplicated within `dist` mm. With
    `sections` ({layer: Sections}) two cells whose sections have their middles that close are also one finding, and the
    cell given is the middle of the section when it is as bad as the worst one."""
    cands = []
    for name, arr in per_layer.items():
        lab, n = ndimage.label(arr > thresh, structure=np.ones((3, 3)))
        if not n:
            continue
        idx = np.arange(1, n + 1)
        peaks = ndimage.maximum_position(arr, lab, idx)
        for (i, j) in peaks:
            mid = (i, j)
            if sections:
                mid = sections[name].middle(i, j)
                if arr[mid] >= arr[i, j] - 1e-9:
                    i, j = mid
            cands.append((float(arr[i, j]), name, int(i), int(j), *res.cell_xy(i, j), *res.cell_xy(*mid)))
    cands.sort(reverse=True)
    kept = []
    for c in cands:
        if all(k[1] != c[1] or (math.hypot(k[4] - c[4], k[5] - c[5]) > dist
                                and (not sections or math.hypot(k[6] - c[6], k[7] - c[7]) > dist)) for k in kept):
            kept.append(c)
        if len(kept) >= limit:
            break
    return [k[:6] for k in kept]


def _where(ctx, case, name, x, y):
    near = ctx.nearest_pad(x, y, case.net)
    return (f", near {near} at ({fmt(x, 4)}, {fmt(y, 4)})" if near else "",
            {"x": round(x, 3), "y": round(y, 3), "layer": name, "net": case.net})


def _density(ctx):
    findings, overlays, rows, peaks = [], [], [], []
    worst = (0.0, None, None)
    for case in ctx.judged_cases():
        try:
            res = ctx.dc(case)
        except ValueError as e:
            findings.append(Finding("error", f"Case '{case.name}': {e}", {"net": case.net}, ctx.case_prov(case)))
            continue
        for e in res.errors:
            findings.append(Finding("error", f"Case '{case.name}': {e}", {"net": case.net}, ctx.case_prov(case)))
        fl = case_fields(ctx, case)
        for name, f in fl.items():
            mx = float(f["ratio"].max()) if f["ratio"].size else 0.0
            rows.append({"case": case.name, "layer": name, "max_ratio": mx})
            if mx > worst[0]:
                worst = (mx, case.name, name)
            if res.live[name].any():
                shown = overlay(f"density:{case.index}:{name}", f"Current density · {case.name} · {name}", name,
                                case.name, f["ratio"], res.live[name],
                                res.image_bbox(), 0, 1.5, "", "I section / I allowed (IPC-2221)", RATIO_STOPS)
                flow = arrows(res.Jx[name], res.Jy[name], res.live[name], *res.cell_xy(0, 0), res.step)
                if flow:
                    shown["arrows"] = flow
                overlays.append(shown)
        sections = {n: f["sec"] for n, f in fl.items()}
        for ratio, name, i, j, x, y in hotspots(res, {n: f["ratio"] for n, f in fl.items()}, WARN_RATIO, sections=sections):
            f = fl[name]
            w, amps, al = float(f["w"][i, j]), float(f["amps"][i, j]), float(f["allowed"][i, j])
            near, where = _where(ctx, case, name, x, y)
            msg = (f"{fmt(ratio, 3)} x the allowed current: section of {fmt(w, 2)} mm in {name} carries {fmt(amps, 3)} A "
                   f"and IPC-2221 allows {fmt(al, 3)} A at +{fmt(ctx.env('copper_rise_c'))} C (case '{case.name}'){near}")
            prov = ctx.case_prov(case, name) + [ctx.env_prov("copper_rise_c", "allowed copper rise")]
            findings.append(Finding("error" if ratio > 1 else "warning", msg, where, prov,
                                    {"ratio": ratio, "width_mm": w, "amps": amps, "allowed_amps": al}))
        for excess, name, i, j, x, y in hotspots(res, {n: f["peak"] for n, f in fl.items()}, 1.0, limit=MAX_PEAKS):
            f = fl[name]
            js, w, amps = float(f["js"][i, j]), float(f["w"][i, j]), float(f["amps"][i, j])
            times = js * w / max(amps, 1e-12)
            near, where = _where(ctx, case, name, x, y)
            many = f"{fmt(times, 2)} times" if times < 100 else "over 100 times"
            msg = f"current concentration: {fmt(js, 3)} A/mm here, {many} the average of its section, in {name} (case '{case.name}'){near}"
            prov = ctx.case_prov(case, name) + [ctx.env_prov("copper_rise_c", "allowed copper rise")]
            peaks.append((excess, Finding("info", msg, where, prov,
                                          {"density_a_mm": js, "times_average": times, "section_mm": w, "section_amps": amps})))
    findings += [f for _, f in sorted(peaks, key=lambda p: -p[0])[:MAX_PEAKS]]
    mx = worst[0]
    status = "fail" if mx > 1 else "warn" if mx > WARN_RATIO else "pass"
    summary = (f"maximum {fmt(mx, 3)} x the allowed current ({worst[1]}, {worst[2]})" if worst[1] else "no solvable cases")
    if any(f.severity == "error" and "ratio" not in f.data for f in findings):
        status = "fail"
    return Result(status, summary, findings, overlays, {"rows": rows})


def _tree(ctx):
    """What the power tree computed and what it could not."""
    tree = ctx.merged["tree"]
    if not (tree["nodes"] or tree["errors"] or tree["problems"]):
        return Result("info", "no power tree: declare [sources] and [loads] in cuprum.toml")
    findings = [Finding("error", e, {}, [ctx.prov("power tree of cuprum.toml", "declared")]) for e in tree["errors"]]
    findings += [Finding("warning", p, {}, [ctx.prov("power tree of cuprum.toml", "declared")]) for p in tree["problems"]]
    findings += [Finding("info", f"Case '{c['name']}': {c['why']}", {"net": c["net"]}, [ctx.prov(f"currents of case '{c['name']}'", c["source"])])
                 for c in tree["cases"]]
    n = len(tree["cases"])
    summary = f"{n} current case{'' if n == 1 else 's'} computed"
    if tree["errors"]:
        summary += f"; {len(tree['errors'])} errors"
    if tree["problems"]:
        summary += f"; {len(tree['problems'])} not computed or to check"
    status = "fail" if tree["errors"] else "warn" if tree["problems"] else "pass"
    return Result(status, summary, findings, [], {"nodes": tree["nodes"], "scenarios": tree["scenarios"]})


def _bare_power_nets(ctx, declared):
    return [n["name"] for n in ctx.merged["nets"] if n["kind"]["value"] == "power" and n["name"] not in declared]


def _capacity(ctx):
    """Narrowest neck along each power net without a current case."""
    declared = {c.net for c in ctx.cases()}
    dt = ctx.env("copper_rise_c")
    findings, rows = [], []
    nets = [n for n in _bare_power_nets(ctx, declared) if ctx.judges_net(n)]
    for net in nets:
        ctx.progress(f"Narrowest neck of {net}")
        best = None
        for name in ctx.stack.names:
            geom = ctx.board.copper(net, name)
            if geom.is_empty:
                continue
            b = geom.bounds
            step = 0.2
            if ((b[2] - b[0]) / step) * ((b[3] - b[1]) / step) > 2_000_000:
                step = 0.5
            grid = Grid(step, (b[0] - 1, b[1] - 1, b[2] + 1, b[3] + 1))
            mask = grid.raster(geom)
            term = np.zeros_like(mask)
            for p in ctx.board.pads():
                if p.net == net and name in p.shapes:
                    term |= grid.raster(p.shapes[name])
            for v in ctx.board.vias:
                if v.net == net:
                    i, j = grid.cell(v.x, v.y)
                    if 0 <= i < grid.ny and 0 <= j < grid.nx:
                        term[i, j] = True
            term &= mask
            _, edt = W.local_width(mask, step)
            sk = W.prune_to_terminals(W.medial_cells(edt), term)
            cand = sk & ~term if (sk & ~term).any() else sk
            if not cand.any():
                continue
            vals = np.where(cand, edt, np.inf)
            i, j = np.unravel_index(np.argmin(vals), vals.shape)
            wmm = float(2 * edt[i, j] * step)
            amps = float(W.ipc_current(wmm, ctx.stack.copper_um[name], dt, ctx.k_ipc(name)))
            if best is None or wmm < best[0]:
                best = (wmm, name, grid.x0 + j * step, grid.y0 + i * step, amps)
        if best is None:
            continue
        wmm, name, x, y, amps = best
        rows.append({"net": net, "width_mm": wmm, "layer": name, "amps": amps})
        msg = (f"{net}: its narrowest neck ({fmt(wmm, 2)} mm in {name} near {x:.1f}; {y:.1f}) "
               f"carries about {fmt(amps, 3)} A at +{fmt(dt)} C")
        prov = [ctx.copper_prov(name), ctx.env_prov("copper_rise_c", "allowed copper rise"),
                ctx.prov(f"kind of {net}", ctx.net(net)["kind"]["source"])]
        findings.append(Finding("info", msg, {"x": round(x, 3), "y": round(y, 3), "layer": name, "net": net}, prov,
                                {"width_mm": wmm, "amps": amps}))
    summary = (f"{len(rows)} power nets without a current case" if rows else "every power net has a case")
    return Result("info", summary, findings, [], {"rows": rows})


def _vias(ctx):
    dt = ctx.env("copper_rise_c")
    findings, worst, count = [], (0.0, None), 0
    holes = {}                  # one row per via or plated hole: its worst case
    for case in ctx.judged_cases():
        try:
            res = ctx.dc(case)
        except ValueError:
            continue
        for v in res.vias:
            count += 1
            cap = W.via_ipc_current(v["drill"], dt)
            ratio = v["amps"] / cap
            if ratio > worst[0]:
                worst = (ratio, f"{v['label']} ({case.name})")
            where = (v["kind"], v["label"], round(v["x"], 3), round(v["y"], 3), case.net)
            if where not in holes or ratio > holes[where]["ratio"]:
                holes[where] = {"kind": v["kind"], "label": v["label"], "x": where[2], "y": where[3], "net": case.net,
                                "layers": list(v["layers"]), "drill_mm": v["drill"], "amps": v["amps"], "allowed_amps": cap,
                                "ratio": ratio, "case": case.name}
            if ratio > WARN_RATIO:
                what = "via" if v["kind"] == "via" else f"plated hole {v['label']}"
                findings.append(Finding("error" if ratio > 1 else "warning",
                    f"{what} with {fmt(v['drill'], 2)} mm drill carries {fmt(v['amps'], 3)} A and allows {fmt(cap, 3)} A "
                    f"({fmt(ratio, 3)} x, case '{case.name}')",
                    {"x": round(v["x"], 3), "y": round(v["y"], 3), "net": case.net, "layer": v["layers"][0]},
                    [ctx.prov(f"currents of case '{case.name}'", case.source), ctx.env_prov("copper_rise_c", "allowed copper rise")],
                    {"ratio": ratio, "amps": v["amps"], "allowed_amps": cap}))
    if not count:
        return Result("info", "the cases have no vias or plated holes", data={"rows": []})
    rows = sorted(holes.values(), key=lambda r: (-r["amps"], -r["ratio"], r["x"], r["y"]))
    status = "fail" if worst[0] > 1 else "warn" if worst[0] > WARN_RATIO else "pass"
    return Result(status, f"{count} vias/holes; worst {fmt(worst[0], 3)} x ({worst[1]})", findings, [], {"rows": rows})


def _fusing(ctx):
    findings, rows = [], []
    ta = ctx.env("ambient_c")
    for case in ctx.judged_cases():
        fault = case.fault["value"]
        if not fault:
            continue
        try:
            res = ctx.dc(case)
        except ValueError:
            continue
        scale = fault / case.amps if case.amps else 0
        fl = case_fields(ctx, case)
        ratios = {}
        for name, f in fl.items():
            area = f["w"] * ctx.stack.copper_um[name] * 1e-3
            i_f = W.onderdonk_current(np.maximum(area, 1e-12), ta)
            ratios[name] = np.where(f["w"] > 0, f["amps"] * scale / i_f, 0.0)
        mx = max((float(r.max()) for r in ratios.values()), default=0.0)
        rows.append({"case": case.name, "fault_amps": fault, "max_ratio": mx})
        sections = {n: f["sec"] for n, f in fl.items()}
        for ratio, name, i, j, x, y in hotspots(res, ratios, 0.8, limit=10, sections=sections):
            f = fl[name]
            w, t = float(f["w"][i, j]), ctx.stack.copper_um[name]
            il = float(f["amps"][i, j]) * scale
            area = w * t * 1e-3
            i_f = float(W.onderdonk_current(area, ta))
            findings.append(Finding("error" if ratio > 1 else "warning",
                f"{'Does not survive' if ratio > 1 else 'Close to the limit at'} {fmt(fault)} A fault for 1 s in {name}: "
                f"section of {fmt(w, 2)} mm x {fmt(t)} um carries {fmt(il, 3)} A and Onderdonk gives {fmt(i_f, 3)} A (case '{case.name}')",
                {"x": round(x, 3), "y": round(y, 3), "layer": name, "net": case.net},
                ctx.case_prov(case, name) + [ctx.prov(f"fault current {fmt(fault)} A", case.fault["source"]),
                                             ctx.env_prov("ambient_c", "ambient")],
                {"formula": "I = A_cmil * sqrt(log10(1 + (1083 - Ta)/(234 + Ta)) / (33 t))", "A_mm2": area,
                 "A_cmil": area * 1973.5, "Ta": ta, "t_s": 1, "T_melt": 1083, "I_fuse": i_f, "I_local": il}))
    if not rows:
        return Result("info", "no case has a fault current (declare one or put a fuse in the schematic)")
    mx = max(r["max_ratio"] for r in rows)
    status = "fail" if mx > 1 else "warn" if mx > WARN_RATIO else "pass"
    return Result(status, f"worst section at {fmt(mx, 3)} x its fusing current", findings, [], {"rows": rows})


register_artifact(Artifact("sections", case_indices, lambda ctx, i: ctx.artifact_key("dc", i), _case_sections,
                           needs=lambda ctx, i: [("dc", i)]))
def _case_nets(ctx):
    return [c.net for c in ctx.cases()]


def _capacity_nets(ctx):
    return _bare_power_nets(ctx, set(_case_nets(ctx)))


def _fault_nets(ctx):
    return [c.net for c in ctx.cases() if c.fault["value"]]


CASES = ("board", "settings.stackup", "settings.environment", "settings.currents", "dc")
register(
    Check("current.tree", "Current", "Power tree", [], _tree, inputs=("settings.currents",)),
    Check("current.density", "Current", "Current density", ["currents"], _density, inputs=(*CASES, "sections"), cost="slow", corners=True,
          scope=filters.nets(_case_nets)),
    Check("current.capacity", "Current", "Capacity without data", [], _capacity, cost="slow",
          inputs=("board", "settings.nets", "settings.stackup", "settings.environment", "settings.currents"), corners=True,
          scope=filters.nets(_capacity_nets)),
    Check("current.vias", "Current", "Vias", ["currents"], _vias, inputs=CASES, corners=True, scope=filters.nets(_case_nets)),
    Check("current.fusing", "Current", "Fusing (Onderdonk)", ["currents"], _fusing, inputs=(*CASES, "sections"), cost="slow", corners=True,
          scope=filters.nets(_fault_nets)),
)
