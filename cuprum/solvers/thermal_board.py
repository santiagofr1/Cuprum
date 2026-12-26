"""Thermal solver on a real board: copper fill, vias, part heat and the two-pass copper loss, around solvers/thermal.py."""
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


def part_cells(board, grid, stack, inside, ref):
    """Boolean mask per layer of the cells under the pads of a part (None when the part has no pad inside the board)."""
    fp = board.footprint(ref)
    if fp is None:
        return None
    masks = [np.zeros(inside.shape, bool) for _ in stack.names]
    for p in fp.pads:
        for k, name in enumerate(stack.names):
            if name not in p.shapes:
                continue
            m = grid.raster(p.shapes[name])
            if not m.any():
                i, j = grid.cell(p.x, p.y)
                if 0 <= i < grid.ny and 0 <= j < grid.nx:
                    m[i, j] = True
            masks[k] |= m
    masks = [m & inside for m in masks]
    return masks if any(m.any() for m in masks) else None


def covered_by(box, grid):
    """Fraction of the area of each cell of the grid that lies in the box (x0, y0, x1, y1)."""
    h = grid.step / 2
    xs, ys = grid.x0 + np.arange(grid.nx) * grid.step, grid.y0 + np.arange(grid.ny) * grid.step
    wide = lambda at, lo, hi: np.clip(np.minimum(at + h, hi) - np.maximum(at - h, lo), 0, None) / grid.step
    return np.outer(wide(ys, box[1], box[3]), wide(xs, box[0], box[2]))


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
    model = th.Model(grid.step, inside, [stack.copper_um[n] * 1e-6 for n in stack.names], fill, list(stack.gaps_mm),
                    board_mm * 1e-3 / L, [np.zeros(inside.shape) for _ in range(L)], env["ambient"], env["airflow"],
                    env["speed"], board_vias(board, grid, stack), vertical_scale,
                    conv_factor=env.get("convection_factor", 1.0), emissivity=env.get("emissivity", th.EMISSIVITY))
    res = ThermalResult(name, env["ambient"], grid.step, grid.x0, grid.y0, list(stack.names), {}, None, inside)
    cells = {}
    for ref, w in sources.items():
        masks = part_cells(board, grid, stack, inside, ref)
        if masks is None:
            res.warnings.append(f"{ref}: no pad inside the board outline, its {w:.3g} W was not applied")
            res.parts_not_applied[ref] = w
            continue
        n = sum(int(m.sum()) for m in masks)
        pk = (packages or {}).get(ref)
        if pk:
            face, b = "bottom" if pk["side"] == "B" else "top", pk["box"]
            area = 0.0
            if b:
                area = (b[2] - b[0]) * (b[3] - b[1]) * 1e-6
                model.covered[face] = np.minimum(model.covered.get(face, 0) + covered_by(b, grid), 1.0)
            else:
                res.warnings.append(f"{ref}: no body drawn on its fabrication layer, so the heat from the top of its case to the "
                                    "air is left out (all its heat goes into the board)")
            model.packages.append(th.Package(ref, w, pk["theta_jb"], pk["theta_jc"], masks, area, face))
        else:
            for k, m in enumerate(masks):
                model.q[k][m] += w / n
        cells[ref] = masks
        res.heat_parts_w += w
    q_parts = [a.copy() for a in model.q]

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
                placed, lost = loss_to_grid(r, stack, grid, inside, model.q)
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
        model.q = [a.copy() for a in q_parts]
        res.lost_w = res.via_loss_w = 0.0
        res.second_pass = True
        for case in cases:
            r = dc1.get(case.name)
            if r is None:
                continue
            try:
                r2 = dc_solve(case, temperature_on(r, sol.T, env["ambient"], grid))
            except ValueError as e:
                res.warnings.append(f"Case '{case.name}' second pass failed: {e}")
                r2 = r
            placed, lost = loss_to_grid(r2, stack, grid, inside, model.q)
            res.via_loss_w += placed
            res.lost_w += lost
            res.loss[case.name]["pass2_w"] = r2.loss_w
        res.loss2_w = sum(v.get("pass2_w", 0.0) for v in res.loss.values())
        for k in range(L):
            net.q[net.idx[k][inside]] = model.q[k][inside]
        sol = th.solve(model, net, sol.rise, radiation=radiation, h_fixed=h_fixed, stop=stop, reuse=reuse)
    res.sol, res.nodes = sol, sol.n_nodes
    # superposition: with the final pass's coefficient of every cell held, the network is linear, so the copper's own rise is
    # the solve with only its sources (and the rest of the rise is the parts')
    cu_q = np.zeros(net.n)
    for k in range(L):
        cu_q[net.idx[k][inside]] = (model.q[k] - q_parts[k])[inside]
    only = th.solve(model, net, radiation=radiation, h_fixed=h_fixed, q=cu_q, hA=sol.hA, stop=stop, reuse=reuse) if cu_q.any() else None
    res.self_heat = {n: (only.T[k] - env["ambient"] if only else np.where(inside, 0.0, np.nan)) for k, n in enumerate(stack.names)}
    res.T = {n: sol.T[k] for k, n in enumerate(stack.names)}
    for ref, masks in cells.items():
        best = None
        for k, m in enumerate(masks):
            if m.any():
                v = np.where(m, sol.T[k], -np.inf)
                i, j = np.unravel_index(int(np.argmax(v)), v.shape)
                if best is None or v[i, j] > best[0]:
                    best = (float(v[i, j]), stack.names[k], *res.xy(i, j))
        res.parts[ref] = {**next(({k: v for k, v in p.items() if k != "ref"} for p in sol.packages if p["ref"] == ref), {}), "power_w": sources[ref], "t_board": best[0], "layer": best[1], "x": best[2], "y": best[3],
                          "cells": sum(int(m.sum()) for m in masks)}
    res.carry = {n: np.zeros(inside.shape, bool) for n in stack.names}
    for r in dc1.values():
        for k, n in enumerate(stack.names):
            ii, jj = np.nonzero(r.Js[n] > CARRY_JS)
            ti = np.clip(np.rint((r.grid.y0 + ii * r.step - grid.y0) / grid.step).astype(int), 0, grid.ny - 1)
            tj = np.clip(np.rint((r.grid.x0 + jj * r.step - grid.x0) / grid.step).astype(int), 0, grid.nx - 1)
            res.carry[n][ti, tj] = True
    res.seconds = time.time() - t0
    return res
