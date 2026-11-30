"""Current checks: density, capacity without data, vias, fusing."""
import math

import numpy as np
from scipy import ndimage

from ..geometry import MM, Grid, net_copper, pad_geom
from ..solvers import width as W
from ..solvers.dc import pad_cells

from . import Check, Finding, Result, fmt, register
from .context import Context
from .maps import RATIO_STOPS, colorize, overlay

WARN_RATIO = 0.8
DEDUP_MM = 2.0
MAX_FINDINGS = 40
INJECTION_MARGIN_MM = 1.0


def case_fields(ctx: Context, case):
    """Per layer: local width, local current, allowed current and ratio, from the DC solution (cached)."""
    key = ("fields", case.index)
    if key not in ctx.cache:
        res = ctx.dc(case)
        dt = ctx.env("copper_rise_c")
        out = {}
        skip = _source_zones(ctx, case, res)
        for name in res.stack.names:
            ctx.progress(f"Local width of {name} ({case.name})")
            w, _ = W.local_width(res.live[name], res.step)
            i_loc = res.Js[name] * w
            allowed = W.ipc_current(w, res.stack.copper_um[name], dt, ctx.k_ipc(name))
            ratio = np.where(w > 0, i_loc / np.maximum(allowed, 1e-12), 0.0)
            ratio[skip.get(name, False)] = 0.0
            out[name] = dict(w=w, i_loc=i_loc, allowed=allowed, ratio=ratio)
        ctx.cache[key] = out
    return ctx.cache[key]


def _source_zones(ctx, case, res):
    """Cells around the injection pads (and free points): current spreads radially there, so I = Js x width does not apply."""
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


def hotspots(res, per_layer, thresh, limit=MAX_FINDINGS, dist=DEDUP_MM):
    """Worst cell of each connected region above `thresh` (map per layer), deduplicated within `dist` mm."""
    cands = []
    for name, arr in per_layer.items():
        lab, n = ndimage.label(arr > thresh, structure=np.ones((3, 3)))
        if not n:
            continue
        idx = np.arange(1, n + 1)
        peaks = ndimage.maximum_position(arr, lab, idx)
        for (i, j) in peaks:
            x, y = res.cell_xy(i, j)
            cands.append((float(arr[i, j]), name, i, j, x, y))
    cands.sort(reverse=True)
    kept = []
    for c in cands:
        if all(k[1] != c[1] or math.hypot(k[4] - c[4], k[5] - c[5]) > dist for k in kept):
            kept.append(c)
        if len(kept) >= limit:
            break
    return kept


def _density(ctx):
    findings, overlays, rows = [], [], []
    worst = (0.0, None, None)
    for case in ctx.cases():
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
                overlays.append(overlay(f"density:{case.index}:{name}", f"Current density · {case.name} · {name}", name,
                                        case.name, colorize(f["ratio"], res.live[name], 0, 1.5, RATIO_STOPS),
                                        res.image_bbox(), 0, 1.5, "", "I local / I allowed (IPC-2221)", RATIO_STOPS))
        for ratio, name, i, j, x, y in hotspots(res, {n: f["ratio"] for n, f in fl.items()}, WARN_RATIO):
            f = fl[name]
            w, il, al = float(f["w"][i, j]), float(f["i_loc"][i, j]), float(f["allowed"][i, j])
            sev = "error" if ratio > 1 else "warning"
            msg = (f"{fmt(ratio, 3)} x the allowed current in {name}: local width {fmt(w, 2)} mm, carries {fmt(il, 3)} A "
                   f"and IPC-2221 allows {fmt(al, 3)} A at +{fmt(ctx.env('copper_rise_c'))} C (case '{case.name}')")
            near = ctx.nearest_pad(x, y, case.net)
            if near:
                msg += f", near {near} at ({fmt(x, 4)}, {fmt(y, 4)})"
            prov = ctx.case_prov(case, name) + [ctx.env_prov("copper_rise_c", "allowed copper rise")]
            findings.append(Finding(sev, msg, {"x": round(x, 3), "y": round(y, 3), "layer": name, "net": case.net}, prov,
                                    {"ratio": ratio, "width_mm": w, "amps": il, "allowed_amps": al}))
    mx = worst[0]
    status = "fail" if mx > 1 else "warn" if mx > WARN_RATIO else "pass"
    summary = (f"maximum {fmt(mx, 3)} x the allowed current ({worst[1]}, {worst[2]})" if worst[1] else "no solvable cases")
    if any(f.severity == "error" and "ratio" not in f.data for f in findings):
        status = "fail"
    return Result(status, summary, findings, overlays, {"rows": rows})


def _capacity(ctx):
    """Narrowest neck along each power net without a current case."""
    declared = {c.net for c in ctx.cases()}
    dt = ctx.env("copper_rise_c")
    findings, rows = [], []
    nets = [n["name"] for n in ctx.merged["nets"] if n["kind"]["value"] == "power" and n["name"] not in declared]
    for net in nets:
        ctx.progress(f"Narrowest neck of {net}")
        best = None
        for lid, name in zip(ctx.stack.ids, ctx.stack.names):
            geom = net_copper(ctx.board, net, lid)
            if geom.is_empty:
                continue
            b = geom.bounds
            step = 0.2
            if ((b[2] - b[0]) / step) * ((b[3] - b[1]) / step) > 2_000_000:
                step = 0.5
            grid = Grid(ctx.board, step, (b[0] - 1, b[1] - 1, b[2] + 1, b[3] + 1))
            mask = grid.raster(geom)
            term = np.zeros_like(mask)
            for fp in ctx.board.GetFootprints():
                for p in fp.Pads():
                    if p.GetNetname() == net and p.IsOnLayer(lid):
                        term |= grid.raster(pad_geom(p, lid))
            for t in ctx.board.GetTracks():
                if t.GetClass() == "PCB_VIA" and t.GetNetname() == net:
                    i, j = grid.cell(MM(t.GetPosition().x), MM(t.GetPosition().y))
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
    for case in ctx.cases():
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
            if ratio > WARN_RATIO:
                what = "via" if v["kind"] == "via" else f"plated hole {v['label']}"
                findings.append(Finding("error" if ratio > 1 else "warning",
                    f"{what} with {fmt(v['drill'], 2)} mm drill carries {fmt(v['amps'], 3)} A and allows {fmt(cap, 3)} A "
                    f"({fmt(ratio, 3)} x, case '{case.name}')",
                    {"x": round(v["x"], 3), "y": round(v["y"], 3), "net": case.net, "layer": v["layers"][0]},
                    [ctx.prov(f"currents of case '{case.name}'", "declared"), ctx.env_prov("copper_rise_c", "allowed copper rise")],
                    {"ratio": ratio, "amps": v["amps"], "allowed_amps": cap}))
    if not count:
        return Result("info", "the cases have no vias or plated holes")
    status = "fail" if worst[0] > 1 else "warn" if worst[0] > WARN_RATIO else "pass"
    return Result(status, f"{count} vias/holes; worst {fmt(worst[0], 3)} x ({worst[1]})", findings, [], {})


def _fusing(ctx):
    findings, rows = [], []
    ta = ctx.env("ambient_c")
    for case in ctx.cases():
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
            ratios[name] = np.where(f["w"] > 0, f["i_loc"] * scale / i_f, 0.0)
        mx = max((float(r.max()) for r in ratios.values()), default=0.0)
        rows.append({"case": case.name, "fault_amps": fault, "max_ratio": mx})
        for ratio, name, i, j, x, y in hotspots(res, ratios, 0.8, limit=10):
            f = fl[name]
            w, t = float(f["w"][i, j]), ctx.stack.copper_um[name]
            il = float(f["i_loc"][i, j]) * scale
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


register(
    Check("current.density", "Current", "Current density", ["currents"], _density),
    Check("current.capacity", "Current", "Capacity without data", [], _capacity),
    Check("current.vias", "Current", "Vias", ["currents"], _vias),
    Check("current.fusing", "Current", "Fusing (Onderdonk)", ["currents"], _fusing),
)
