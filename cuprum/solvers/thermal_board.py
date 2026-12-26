"""Thermal solver on a real board: copper fill, vias, part heat and the two-pass copper loss, around solvers/thermal.py."""
import copy
import math
import time
from dataclasses import dataclass, field
from typing import Dict, List

import numpy as np

from ..geometry import Grid
from . import thermal as th
from .dc import bridges
from .linear import Reuse

MAX_CELLS = 400_000
STEP_MM = 0.5
# around the pads of a heated part the cells are cut in two, and next to them in four (#173): (mm around the pads, cuts)
REFINE = ((4.0, 2), (1.0, 4))
FINE_MM = 0.125          # no cell is cut below this
MAX_QUARTERED = 80_000   # boards with more cells than this are only cut in two: the pixels of the whole board are in memory
MIN_REFINE_W = 0.02      # parts making less are not refined: their rise is a fraction of a kelvin
MIN_EXTRA = 16_000       # cells the refinement may add to a layer: this many, or this share of the board, the parts with
EXTRA_SHARE = 0.15       # the most watts per mm2 of pad first
SAMPLES = 8              # per cell and axis, to measure how much of it a pad covers
CARRY_JS = 1e-3          # A/mm: copper cells carrying at least this much current count as "carrying current"
CASE_LOSS_KEYS = ("pass1_w", "pass2_w")


@dataclass
class ThermalResult:
    scenario: str
    ambient: float
    step: float
    x0: float
    y0: float
    layers: List[str]
    T: Dict[str, np.ndarray]                  # C per layer on the thermal grid, NaN outside the outline
    sol: th.Solution
    inside: np.ndarray
    parts: Dict[str, dict] = field(default_factory=dict)       # ref -> {power_w, t_board, x, y, layer, cells}
    self_heat: Dict[str, np.ndarray] = field(default_factory=dict)  # K per layer: rise caused by the copper I2R alone
    carry: Dict[str, np.ndarray] = field(default_factory=dict)  # cells carrying current, per layer
    loss: Dict[str, dict] = field(default_factory=dict)         # case -> {pass1_w, pass2_w}
    loss1_w: float = 0.0
    loss2_w: float = 0.0
    lost_w: float = 0.0                       # copper loss that fell outside the outline
    via_loss_w: float = 0.0                   # barrel loss of the vias in the final pass, part of loss1_w / loss2_w
    parts_not_applied: Dict[str, float] = field(default_factory=dict)   # ref -> W of parts without a pad inside the outline
    heatsinks: List[str] = field(default_factory=list)          # parts on a heatsink, left out of the board heat (set by the caller)
    second_pass: bool = False
    heat_parts_w: float = 0.0
    warnings: List[str] = field(default_factory=list)
    seconds: float = 0.0
    nodes: int = 0

    def bbox(self):
        ny, nx = self.inside.shape
        return [self.x0 - self.step / 2, self.y0 - self.step / 2,
                self.x0 + (nx - 0.5) * self.step, self.y0 + (ny - 0.5) * self.step]

    def xy(self, i, j):
        return self.x0 + j * self.step, self.y0 + i * self.step

    def cell(self, x, y):
        ny, nx = self.inside.shape
        return (min(max(int(round((y - self.y0) / self.step)), 0), ny - 1),
                min(max(int(round((x - self.x0) / self.step)), 0), nx - 1))

    def temp_at(self, x, y, layer):
        i, j = self.cell(x, y)
        v = self.T[layer][i, j]
        return float(v) if np.isfinite(v) else self.ambient

    def hottest(self, mask=None, maps=None):
        """(value, layer, x, y) of the hottest cell of `maps` (default: the temperatures), optionally restricted to {layer: bool mask}."""
        best = None
        for name, t in (maps or self.T).items():
            a = np.where(np.isfinite(t) & (mask[name] if mask else True), t, -np.inf)
            i, j = np.unravel_index(int(np.argmax(a)), a.shape)
            if np.isfinite(a[i, j]) and (best is None or a[i, j] > best[0]):
                best = (float(a[i, j]), name, *self.xy(i, j))
        return best

    def balance(self):
        """Energy balance of the final pass, in watts: what goes in (the copper loss split into the sheets and the via barrels),
        what the solver placed, what leaves through each face, and the heat that is not in the board."""
        s = self.sol
        copper = (self.loss2_w if self.second_pass else self.loss1_w) - (self.lost_w if self.second_pass else 0.0)
        parts = self.heat_parts_w
        in_total = parts + copper
        barrels = min(self.via_loss_w, copper)
        out = {}
        for face, q, rad in (("top", s.q_top_w, s.rad_top_w), ("bottom", s.q_bottom_w, s.rad_bottom_w)):
            out[f"{face}_convection"], out[f"{face}_radiation"] = q - rad, rad
        out["part_cases"] = s.q_case_w
        return {"in": {"parts": parts, "copper": copper - barrels, "via_barrels": barrels}, "in_total": in_total, "solver_in": s.q_in, "unplaced": in_total - s.q_in,
                "out": out, "out_total": s.q_out, "error": abs(s.q_out - in_total) / in_total if in_total > 0 else 0.0,
                "not_included": {"outside_outline": self.lost_w,
                                 "parts_not_applied": dict(self.parts_not_applied), "heatsinks": list(self.heatsinks)}}

    def summary(self):
        s = self.sol
        return {"scenario": self.scenario, "ambient_c": self.ambient, "step_mm": self.step, "nodes": self.nodes,
                "h": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.h.items()},
                "heat_in_w": round(s.q_in, 4), "heat_out_w": round(s.q_out, 4), "balance_error": s.balance_err, "balance": self.balance(),
                "heat_parts_w": round(self.heat_parts_w, 4),
                "copper_self_heating_k": (lambda m: round(m[0], 3) if m else 0.0)(self.hottest(self.carry, self.self_heat)), "loss_pass1_w": round(self.loss1_w, 4),
                "loss_pass2_w": round(self.loss2_w, 4), "lost_w": round(self.lost_w, 5),
                "loss_by_case": self.loss, "warnings": self.warnings, "seconds": round(self.seconds, 2)}


def grid_for(board, step=STEP_MM, max_cells=MAX_CELLS):
    """Grid over the whole board, coarsened until it has at most max_cells cells."""
    g = Grid(step, board.bbox)
    if g.nx * g.ny > max_cells:
        w, h = g.bbox[2] - g.bbox[0], g.bbox[3] - g.bbox[1]
        g = Grid(math.ceil(math.sqrt(w * h / max_cells) / 0.05) * 0.05, board.bbox)
    return g


def copper_fill(board, grid, stack):
    """Copper fraction per cell and layer: every net rasterized at 2x resolution and averaged."""
    s = grid.step
    bb = (grid.x0 - s / 4, grid.y0 - s / 4, grid.x0 - s / 4 + (2 * grid.nx - 1.5) * s / 2,
          grid.y0 - s / 4 + (2 * grid.ny - 1.5) * s / 2)
    fine = Grid(s / 2, bb)
    out = []
    for name in stack.names:
        m = fine.raster(board.copper(None, name))[:2 * grid.ny, :2 * grid.nx]
        out.append(m.reshape(grid.ny, 2, grid.nx, 2).mean(axis=(1, 3)))
    return out


def board_vias(board, grid, stack):
    """(i, j, k0, k1, drill_mm) of every via and plated hole spanning at least two copper layers."""
    out = [(*grid.cell(b["x"], b["y"]), b["span"][0], b["span"][-1], b["drill"]) for b in bridges(board, None, stack)]
    return [v for v in out if 0 <= v[0] < grid.ny and 0 <= v[1] < grid.nx]


def part_cover(board, grid, stack, inside, ref):
    """Per layer, (indices (i, j), share of each of those cells that is under a pad of the part); None when the part has no pad
    inside the board. The share is of the area, so that the heat of a part does not depend on where its pads fall on the grid."""
    fp = board.footprint(ref)
    if fp is None:
        return None
    n, s = SAMPLES, grid.step
    out = [{} for _ in stack.names]
    for p in fp.pads:
        for k, name in enumerate(stack.names):
            if name not in p.shapes:
                continue
            x0, y0, x1, y1 = p.shapes[name].bounds
            (i0, j0), (i1, j1) = grid.cell(x0, y0), grid.cell(x1, y1)
            i0, j0, i1, j1 = max(i0, 0), max(j0, 0), min(i1, grid.ny - 1), min(j1, grid.nx - 1)
            if i0 > i1 or j0 > j1:
                continue
            fine = copy.copy(grid)          # the samples of the cells around the pad
            fine.step, fine.nx, fine.ny = s / n, (j1 - j0 + 1) * n, (i1 - i0 + 1) * n
            fine.x0, fine.y0 = grid.x0 + (j0 - 0.5) * s + s / n / 2, grid.y0 + (i0 - 0.5) * s + s / n / 2
            share = block_mean(fine._inside([g for g in getattr(p.shapes[name], "geoms", [p.shapes[name]])
                                             if g.geom_type == "Polygon"]).astype(float), n)
            ii, jj = np.nonzero(share)
            found = list(zip(ii + i0, jj + j0, share[ii, jj]))
            if not found:                   # smaller than the samples
                i, j = grid.cell(p.x, p.y)
                found = [(i, j, 1.0 / n ** 2)] if 0 <= i < grid.ny and 0 <= j < grid.nx else []
            for i, j, f in found:
                if inside[i, j]:
                    out[k][i, j] = min(out[k].get((i, j), 0.0) + f, 1.0)
    if not any(out):
        return None
    return [(tuple(np.array(list(c), int).reshape(-1, 2).T), np.array(list(c.values()), float)) for c in out]


def covered_by(box, grid):
    """Fraction of the area of each cell of the grid that lies in the box (x0, y0, x1, y1)."""
    h = grid.step / 2
    xs, ys = grid.x0 + np.arange(grid.nx) * grid.step, grid.y0 + np.arange(grid.ny) * grid.step
    wide = lambda at, lo, hi: np.clip(np.minimum(at + h, hi) - np.maximum(at - h, lo), 0, None) / grid.step
    return np.outer(wide(ys, box[1], box[3]), wide(xs, box[0], box[2]))


def pixels(grid, b):
    """The grid with every cell of `grid` cut into b x b."""
    fine = copy.copy(grid)
    fine.step = grid.step / b
    fine.x0, fine.y0 = grid.x0 - (b - 1) * fine.step / 2, grid.y0 - (b - 1) * fine.step / 2
    fine.nx, fine.ny = grid.nx * b, grid.ny * b
    fine.bbox = (fine.x0, fine.y0, fine.x0 + (fine.nx - 1) * fine.step, fine.y0 + (fine.ny - 1) * fine.step)
    return fine


def blocks(a, b):
    """Each value of `a` repeated over b x b pixels."""
    return np.repeat(np.repeat(a, b, 0), b, 1) if b > 1 else a


def block_mean(a, b):
    ny, nx = a.shape
    return a.reshape(ny // b, b, nx // b, b).mean(axis=(1, 3)) if b > 1 else a


def refined_cells(board, grid, inside, sources, finest):
    """(int (ny, nx): the parts every cell of the grid is cut into along each side, up to `finest`, around the pads of the
    heated parts; the parts left out for lack of room)."""
    out = np.ones(inside.shape, np.int8)
    budget = max(MIN_EXTRA, int(EXTRA_SHARE * inside.sum()))
    wanted = []
    for ref, w in sources.items():
        fp = board.footprint(ref)
        if fp is None or w < MIN_REFINE_W:
            continue
        boxes = [g.bounds for p in fp.pads for g in p.shapes.values()]
        if boxes:
            wanted.append((w / max(sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes), 1e-9), ref, boxes))
    left = []
    for _, ref, boxes in sorted(wanted, reverse=True):
        new = out.copy()
        for margin, cuts in REFINE:
            for x0, y0, x1, y1 in boxes:
                i0, j0 = grid.cell(x0 - margin, y0 - margin)
                i1, j1 = grid.cell(x1 + margin, y1 + margin)
                window = new[max(i0, 0):max(i1 + 1, 0), max(j0, 0):max(j1 + 1, 0)]
                np.maximum(window, min(cuts, finest), out=window)
        more = int((new[inside].astype(np.int64) ** 2 - 1).sum())
        if more > budget:
            left.append(ref)
        else:
            out = new
    return out, left


def loss_to_grid(res, stack, grid, inside, q):
    """Add the copper loss of a DC result to q (layer arrays): the sheet loss (W per cell on its own grid) and that of each
    via barrel segment, half to each of the two layers it joins (exact for heat made evenly along a 1D conductor between two
    nodes). Returns (W of barrels placed, W lost outside the outline)."""
    lost, ny, nx = 0.0, grid.ny, grid.nx
    for k, name in enumerate(stack.names):
        ii, jj = np.nonzero(res.loss_cell[name])
        if not len(ii):
            continue
        ti = np.rint((res.grid.y0 + ii * res.step - grid.y0) / grid.step).astype(int)
        tj = np.rint((res.grid.x0 + jj * res.step - grid.x0) / grid.step).astype(int)
        w = res.loss_cell[name][ii, jj]
        ok = (ti >= 0) & (ti < ny) & (tj >= 0) & (tj < nx)
        ok[ok] &= inside[ti[ok], tj[ok]]
        q[k] += np.bincount(ti[ok] * nx + tj[ok], weights=w[ok], minlength=ny * nx).reshape(ny, nx)
        lost += float(w[~ok].sum())
    placed = 0.0
    for v in res.vias:
        i, j = grid.cell(v["x"], v["y"])
        top = stack.names.index(v["layers"][0])
        for s, w in enumerate(v["segment_loss_w"]):
            if 0 <= i < ny and 0 <= j < nx and inside[i, j]:
                q[top + s][i, j] += w / 2
                q[top + s + 1][i, j] += w / 2
                placed += w
            else:
                lost += w
    return placed, lost


def temperature_on(res, Ts, ambient, grid):
    """Thermal field sampled on the cells of a DC result grid, as {layer: array} for dc.solve(temperature=...)."""
    ti = np.clip(np.rint((res.grid.y0 + np.arange(res.grid.ny) * res.step - grid.y0) / grid.step).astype(int), 0, grid.ny - 1)
    tj = np.clip(np.rint((res.grid.x0 + np.arange(res.grid.nx) * res.step - grid.x0) / grid.step).astype(int), 0, grid.nx - 1)
    return {name: np.nan_to_num(Ts[k][np.ix_(ti, tj)], nan=ambient) for k, name in enumerate(res.stack.names)}


def run_scenario(name, board, stack, board_mm, sources, cases, dc_solve, env, *, step=STEP_MM, progress=None,
                 copper_loss=True, radiation=True, h_fixed=None, vertical_scale=1.0, max_cells=MAX_CELLS,
                 stop=None, packages=None) -> ThermalResult:
    """Solve one scenario.

    sources: {ref: watts} heat that goes into the board; cases: the scenario's cases; dc_solve(case, temperature=None)
    returns a DCResult (ValueError when a case cannot be solved); env: {ambient, airflow, speed} and optionally
    convection_factor and emissivity.
    packages: {ref: {theta_jb, theta_jc, box (x0, y0, x1, y1 of the body, or None), side}} of the sources that are solved as
    two-resistor packages; the others put all their heat into the board under their pads.
    """
    say = progress or (lambda m: None)
    t0 = time.time()
    grid = grid_for(board, step, max_cells)
    inside = grid.raster(board.outline)
    say(f"Thermal grid {grid.nx} x {grid.ny} cells of {grid.step:g} mm, {len(stack.names)} layers")
    fill = copper_fill(board, grid, stack)
    L = len(stack.names)
    finest = 1
    while finest < (4 if inside.sum() <= MAX_QUARTERED else 2) and grid.step / (2 * finest) >= FINE_MM - 1e-9:
        finest *= 2
    cuts, left = refined_cells(board, grid, inside, sources, finest)
    b = int(cuts.max())
    if left:
        say(f"Not refined for lack of room: {', '.join(left)}")
    # the model is solved on pixels: cells of the grid, cut into b x b where refined
    mesh, m_inside = pixels(grid, b), blocks(inside, b)
    if b > 1:
        cuts_at, finer = blocks(cuts, b), copper_fill(board, mesh, stack)
        for k, coarse in enumerate(fill):
            out = blocks(coarse, b)
            for n in (2, 4):                # a cell cut into n x n has the copper of its pixels
                if n <= b:
                    out = np.where(cuts_at == n, blocks(block_mean(finer[k], b // n), b // n), out)
            fill[k] = out.astype(np.float32)
    model = th.Model(mesh.step, m_inside, [stack.copper_um[n] * 1e-6 for n in stack.names], fill, list(stack.gaps_mm),
                    board_mm * 1e-3 / L, [np.zeros(m_inside.shape) for _ in range(L)], env["ambient"], env["airflow"],
                    env["speed"], board_vias(board, mesh, stack), vertical_scale,
                    conv_factor=env.get("convection_factor", 1.0), emissivity=env.get("emissivity", th.EMISSIVITY),
                    block=b, side=b // cuts if b > 1 else None)
    res = ThermalResult(name, env["ambient"], grid.step, grid.x0, grid.y0, list(stack.names), {}, None, inside)
    cells = {}
    for ref, w in sources.items():
        cover = part_cover(board, mesh, stack, m_inside, ref)
        if cover is None:
            res.warnings.append(f"{ref}: no pad inside the board outline, its {w:.3g} W was not applied")
            res.parts_not_applied[ref] = w
            continue
        masks, shares = [c[0] for c in cover], [c[1] for c in cover]          # indices, not an image per part and layer
        total = sum(float(f.sum()) for f in shares)
        pk = (packages or {}).get(ref)
        if pk:
            face, box = "bottom" if pk["side"] == "B" else "top", pk["box"]
            area = 0.0
            if box:
                area = (box[2] - box[0]) * (box[3] - box[1]) * 1e-6
                model.covered[face] = np.minimum(model.covered.get(face, 0) + covered_by(box, mesh), 1.0)
            else:
                res.warnings.append(f"{ref}: no body drawn on its fabrication layer, so the heat from the top of its case to the "
                                    "air is left out (all its heat goes into the board)")
            model.packages.append(th.Package(ref, w, pk["theta_jb"], pk["theta_jc"], masks, area, face, shares))
        else:
            for k, (m, f) in enumerate(cover):
                model.q[k][m] += w * f / total
        cells[ref] = (masks, total)
        res.heat_parts_w += w
    model.heated = tuple(any(len(masks[k][0]) for masks, _ in cells.values()) for k in (0, -1))
    q_parts = [(at, a[at]) for a in model.q for at in [np.nonzero(a)]]      # of the parts alone, kept sparse

    def parts_only():
        out = [np.zeros(m_inside.shape) for _ in q_parts]
        for a, (at, w) in zip(out, q_parts):
            a[at] = w
        return out

    dc1 = {}
    if copper_loss:
        for case in cases:
            try:
                dc1[case.name] = dc_solve(case, None)
            except ValueError as e:
                res.warnings.append(f"Case '{case.name}' has no copper loss: {e}")
        for case in cases:
            r = dc1.get(case.name)
            if r is not None:
                placed, lost = loss_to_grid(r, stack, mesh, m_inside, model.q)
                res.via_loss_w += placed
                res.lost_w += lost
                res.loss[case.name] = {"pass1_w": r.loss_w}
        res.loss1_w = sum(v["pass1_w"] for v in res.loss.values())
    net = th.Network(model)
    reuse = Reuse()
    sol = th.solve(model, net, radiation=radiation, h_fixed=h_fixed, stop=stop, reuse=reuse)
    if dc1 and copper_loss:
        reuse = Reuse()                  # not held while the currents are solved again: it is the larger part of the memory
        say("Second pass: copper resistance at the first temperature map")
        model.q = parts_only()
        res.lost_w = res.via_loss_w = 0.0
        res.second_pass = True
        for case in cases:
            r = dc1.get(case.name)
            if r is None:
                continue
            try:
                r2 = dc_solve(case, temperature_on(r, sol.T, env["ambient"], mesh))
            except ValueError as e:
                res.warnings.append(f"Case '{case.name}' second pass failed: {e}")
                r2 = r
            placed, lost = loss_to_grid(r2, stack, mesh, m_inside, model.q)
            res.via_loss_w += placed
            res.lost_w += lost
            res.loss[case.name]["pass2_w"] = r2.loss_w
        res.loss2_w = sum(v.get("pass2_w", 0.0) for v in res.loss.values())
        net.q[:net.cells_n] = net.spread(model.q)[:net.cells_n]
        sol = th.solve(model, net, sol.rise, radiation=radiation, h_fixed=h_fixed, stop=stop, reuse=reuse)
    res.sol, res.nodes = sol, sol.n_nodes
    # superposition: with the final pass's coefficient of every cell held, the network is linear, so the copper's own rise is
    # the solve with only its sources (and the rest of the rise is the parts')
    cu_q = net.spread(model.q) - net.spread(parts_only())
    only = th.solve(model, net, radiation=radiation, h_fixed=h_fixed, q=cu_q, hA=sol.hA, stop=stop, reuse=reuse) if cu_q.any() else None
    res.self_heat = {n: (block_mean(only.T[k], b) - env["ambient"] if only else np.where(inside, 0.0, np.nan))
                     for k, n in enumerate(stack.names)}
    res.T = {n: block_mean(sol.T[k], b) for k, n in enumerate(stack.names)}
    for ref, (masks, total) in cells.items():
        best = None
        for k, m in enumerate(masks):
            if len(m[0]):
                at = int(np.argmax(sol.T[k][m]))
                i, j = m[0][at], m[1][at]
                if best is None or sol.T[k][i, j] > best[0]:
                    best = (float(sol.T[k][i, j]), stack.names[k], float(mesh.x0 + j * mesh.step), float(mesh.y0 + i * mesh.step))
        res.parts[ref] = {**next(({k: v for k, v in p.items() if k != "ref"} for p in sol.packages if p["ref"] == ref), {}), "power_w": sources[ref], "t_board": best[0], "layer": best[1], "x": best[2], "y": best[3],
                          "cells": round(total / b ** 2)}
    sol.T = [res.T[n] for n in stack.names]      # on the grid from here on: the pixels are not kept
    res.carry = {n: np.zeros(inside.shape, bool) for n in stack.names}
    for r in dc1.values():
        for k, n in enumerate(stack.names):
            ii, jj = np.nonzero(r.Js[n] > CARRY_JS)
            ti = np.clip(np.rint((r.grid.y0 + ii * r.step - grid.y0) / grid.step).astype(int), 0, grid.ny - 1)
            tj = np.clip(np.rint((r.grid.x0 + jj * r.step - grid.x0) / grid.step).astype(int), 0, grid.nx - 1)
            res.carry[n][ti, tj] = True
    res.seconds = time.time() - t0
    return res
