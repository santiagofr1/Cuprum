"""DC solver: resistive network of the copper of one net on a grid, all copper layers joined by vias and plated holes.

One node per copper cell per layer; neighbouring cells are joined by the sheet conductance t/rho, vias and plated pad
holes by their barrel conductance. Injections are spread over the cells of a pad (or a free point); the first
injection is the 0 V reference. Only the copper connected to the reference is solved.
"""
import math
from dataclasses import dataclass, field
from typing import ClassVar, Dict, List, Optional

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from ..geometry import Grid
from .linear import solve_spd

RHO_CU = 1.72e-8        # ohm * m at 20 C
ALPHA_CU = 0.00393      # 1/K
PLATING_UM = 25.0
CG_THRESHOLD = 400_000  # unknowns above this use multigrid instead of a direct solve
POINT_RADIUS_MM = 0.3


def rho_at(temp_c):
    """Copper resistivity (ohm*m) at temp_c (scalar or array)."""
    return RHO_CU * (1 + ALPHA_CU * (np.asarray(temp_c, dtype=float) - 20.0))


@dataclass
class Stack:
    """Copper layers in stack order with thickness (um) and the dielectric gap (mm) between neighbours."""
    names: List[str]
    copper_um: Dict[str, float]
    gaps_mm: List[float]
    rho_factor: float = 1.0             # of the copper, over RHO_CU

    @classmethod
    def from_board(cls, board, copper_um, stackup=None, default_um=35.0):
        names = board.layer_names
        thick = {n: float(copper_um.get(n) or default_um) for n in names}
        stackup = stackup or {}
        total = float(stackup.get("board_thickness_mm", 1.6))
        diel = [d["thickness_mm"] for d in stackup.get("dielectrics", [])]
        n = len(names)
        if n < 2:
            gaps = []
        elif len(diel) == n - 1:
            gaps = diel
        else:
            gaps = [total / (n - 1)] * (n - 1)
        return cls(names, thick, gaps)


@dataclass
class Injection:
    label: str
    amps: float
    pads: list = field(default_factory=list)   # model pads (all pads of a pad number)
    point: Optional[tuple] = None              # (x, y, layer name) of a free point


@dataclass
class DCResult:
    """`mask`, `V`, `gs` and the numbers hold the solution; the fields of DERIVED follow from them (`derive`)."""
    DERIVED: ClassVar = ("live", "Js", "loss_cell", "Jx", "Jy")
    net: str
    grid: Grid
    stack: Stack
    step: float
    step_requested: float
    mask: Dict[str, np.ndarray]        # copper of the net
    V: Dict[str, np.ndarray]           # volts, NaN outside live copper
    gs: Dict[str, object]              # sheet conductance (S) per layer, scalar or array
    vias: List[dict] = field(default_factory=list)
    drops: List[dict] = field(default_factory=list)
    loss_w: float = 0.0
    via_loss_w: float = 0.0
    errors: List[str] = field(default_factory=list)
    flow: Dict[str, tuple] = field(default_factory=dict)       # layer: (Jx, Jy) in A/mm, from a mesh; empty: they follow from V
    exact: Dict[str, tuple] = field(default_factory=dict)      # layer: sections.exact_sections, with `flow`
    sheet_loss_w: Dict[str, float] = field(default_factory=dict)        # W of each layer, with `flow`
    live: Dict[str, np.ndarray] = field(default_factory=dict)  # copper connected to the reference
    Js: Dict[str, np.ndarray] = field(default_factory=dict)    # A/mm (current per unit width)
    loss_cell: Dict[str, np.ndarray] = field(default_factory=dict)   # W per cell (lateral copper loss)
    Jx: Dict[str, np.ndarray] = field(default_factory=dict)   # A/mm towards +x (columns)
    Jy: Dict[str, np.ndarray] = field(default_factory=dict)   # A/mm towards +y (rows)

    def derive(self):
        """Fill the fields of DERIVED from the potential. Returns the lateral copper loss (W)."""
        total = 0.0
        for name, V in self.V.items():
            gs = self.gs[name]
            self.live[name] = np.isfinite(V)
            if name in self.flow:
                self.Jx[name], self.Jy[name] = self.flow[name]
                self.Js[name] = np.hypot(self.Jx[name], self.Jy[name])
                lc = np.where(self.live[name], self.Js[name] ** 2 / np.where(np.isfinite(gs), gs, 1.0), 0.0)
                self.loss_cell[name] = lc * (self.sheet_loss_w[name] / lc.sum() if lc.any() else 0.0)
                total += self.sheet_loss_w[name]
                continue
            self.Jx[name], self.Jy[name] = current_density(V, gs, self.step)
            self.Js[name] = np.hypot(self.Jx[name], self.Jy[name])
            lc = np.zeros(V.shape)
            for axis in (0, 1):
                a, c = (V[:-1, :], V[1:, :]) if axis == 0 else (V[:, :-1], V[:, 1:])
                ok = np.isfinite(a) & np.isfinite(c)
                half = 0.5 * np.where(ok, _edge_g(gs, V.shape, axis) * np.nan_to_num(a - c) ** 2, 0.0)
                if axis == 0:
                    lc[:-1, :] += half; lc[1:, :] += half
                else:
                    lc[:, :-1] += half; lc[:, 1:] += half
            self.loss_cell[name] = lc
            total += float(lc.sum())
        return total

    def edges(self, name):
        """What edge_currents gives for a layer: the current from each cell to the next one at +x and at +y."""
        if name not in self.flow:
            return edge_currents(self.V[name], self.gs[name])
        (jx, jy), live = self.flow[name], self.live[name]
        return (np.where(live[:, :-1] & live[:, 1:], (jx[:, :-1] + jx[:, 1:]) / 2, 0.0) * self.step,
                np.where(live[:-1] & live[1:], (jy[:-1] + jy[1:]) / 2, 0.0) * self.step)

    def add_vias(self, holes, per, heat):
        """`per`: {number of a hole: {k: current from layer k to the next}}; `heat`: the same with the W lost in that segment."""
        for i, segments in per.items():
            b = holes[i]
            amps = [segments.get(k, 0.0) for k in range(b["span"][0], b["span"][-1])]
            watts = [heat.get(i, {}).get(k, 0.0) for k in range(b["span"][0], b["span"][-1])]
            self.vias.append(dict(kind=b["kind"], label=b["label"], x=b["x"], y=b["y"], drill=b["drill"],
                                  layers=[self.stack.names[k] for k in b["span"]], segments=amps, amps=max(abs(a) for a in amps),
                                  segment_loss_w=watts))

    def cell_xy(self, i, j):
        return self.grid.x0 + j * self.step, self.grid.y0 + i * self.step

    def image_bbox(self):
        g = self.grid
        return [g.x0 - self.step / 2, g.y0 - self.step / 2,
                g.x0 + (g.nx - 0.5) * self.step, g.y0 + (g.ny - 0.5) * self.step]

    def pad_potential(self, pads):
        """Mean potential (V) of the live cells under these pads, or None when they touch no solved copper."""
        vals = []
        for name, m in pad_cells(self.grid, self.stack, pads, self.live):
            vals.append(self.V[name][m])
        return float(np.nanmean(np.concatenate(vals))) if vals and sum(len(v) for v in vals) else None


def pad_cells(grid, stack, pads, avail):
    """[(layer name, bool mask)] of the grid cells under the pads that are available in `avail` (layer -> mask)."""
    out = []
    for name in stack.names:
        m = np.zeros((grid.ny, grid.nx), bool)
        for p in pads:
            if name not in p.shapes:
                continue
            pm = grid.raster(p.shapes[name]) & avail[name]
            if not pm.any():  # pad smaller than a cell
                i, j = grid.cell(p.x, p.y)
                if 0 <= i < grid.ny and 0 <= j < grid.nx and avail[name][i, j]:
                    pm[i, j] = True
            m |= pm
        if m.any():
            out.append((name, m))
    return out


def bridges(board, net, stack):
    """Vias and plated holes of a net (of every net when None) that join layers: dicts with position, drill, kind, label and the
    stack indices they span."""
    pos = {n: k for k, n in enumerate(stack.names)}
    out = [dict(kind="via", x=v.x, y=v.y, drill=v.drill, span=sorted(pos[n] for n in v.layers), label="via")
           for v in board.vias if net is None or v.net == net]
    out += [dict(kind="pad", x=p.x, y=p.y, drill=max(p.drill), span=sorted(pos[n] for n in p.layers), label=p.id)
            for p in board.pads() if p.plated_hole and (net is None or p.net == net)]
    return [b for b in out if len(b["span"]) >= 2]


def barrel_rho(temperature, names, k, grid, x, y):
    """Resistivity of the barrel segment between layers k and k+1 at (x, y): 20 C without `temperature`, else at the mean of
    what the two layers are at there."""
    if temperature is None:
        return RHO_CU
    if not isinstance(temperature, dict):
        return rho_at(float(temperature))
    i, j = grid.cell(x, y)
    i, j = min(max(i, 0), grid.ny - 1), min(max(j, 0), grid.nx - 1)
    at = lambda name: float(temperature[name] if np.isscalar(temperature[name]) else temperature[name][i, j])
    return float(rho_at((at(names[k]) + at(names[k + 1])) / 2))


def _edge_g(gs, shape_a, axis):
    """Conductance of the lateral edges between cell pairs along axis (0: vertical neighbours, 1: horizontal)."""
    if np.isscalar(gs):
        return gs
    a, c = (gs[:-1, :], gs[1:, :]) if axis == 0 else (gs[:, :-1], gs[:, 1:])
    return 2 * a * c / (a + c)


def _gradient(V, axis, step):
    P = np.pad(V, 1, constant_values=np.nan)
    lo, hi = (P[:-2, 1:-1], P[2:, 1:-1]) if axis == 0 else (P[1:-1, :-2], P[1:-1, 2:])
    fin = np.isfinite
    d = np.zeros(V.shape)
    both = fin(lo) & fin(hi) & fin(V)
    d[both] = (hi - lo)[both] / (2 * step)
    r = ~both & fin(hi) & fin(V)
    d[r] = (hi - V)[r] / step
    left = ~both & ~r & fin(lo) & fin(V)
    d[left] = (V - lo)[left] / step
    return d


def edge_currents(V, gs):
    """(current from each cell to its neighbour at +x (ny, nx-1), the same towards +y (ny-1, nx)) in A; 0 where an end
    is not live. These are the currents of the network itself: their sum over a cut is exactly what crosses it."""
    out = []
    for axis in (1, 0):
        a, c = (V[:-1, :], V[1:, :]) if axis == 0 else (V[:, :-1], V[:, 1:])
        ok = np.isfinite(a) & np.isfinite(c)
        out.append(np.where(ok, _edge_g(gs, V.shape, axis) * np.nan_to_num(a - c), 0.0))
    return out[0], out[1]


def current_density(V, gs, step):
    """(Jx, Jy) in A/mm per cell, from the potential gradient and the sheet conductance; 0 outside live copper."""
    s = gs if np.isscalar(gs) else np.nan_to_num(gs)
    return tuple(np.where(np.isfinite(V), -s * _gradient(V, axis, step), 0.0) for axis in (1, 0))


def solve(board, net, injections, stack, step=0.2, max_cells=3_000_000, temperature=None, progress=None,
          stop=None, triangles=False):
    """Solve one case, on the grid or, with `triangles`, on a mesh (dc_mesh.py). `temperature`: None, a scalar C, or {layer name: array} on the result grid (phase 4)."""
    say = progress or (lambda m: None)
    geoms = {n: board.copper(net, n) for n in stack.names}
    bounds = [g.bounds for g in geoms.values() if not g.is_empty]
    if not bounds:
        raise ValueError(f"net {net} has no copper")
    x0, y0 = min(b[0] for b in bounds) - 1.0, min(b[1] for b in bounds) - 1.0
    x1, y1 = max(b[2] for b in bounds) + 1.0, max(b[3] for b in bounds) + 1.0
    used = step
    cells = ((x1 - x0) / step + 1) * ((y1 - y0) / step + 1)
    if cells > max_cells:
        used = math.ceil(math.sqrt((x1 - x0) * (y1 - y0) / max_cells) / 0.05) * 0.05
    grid = Grid(used, (x0, y0, x1, y1))
    ny, nx = grid.ny, grid.nx
    mask = {n: grid.raster(geoms[n]) for n in stack.names}
    if triangles:
        from . import dc_mesh
        return dc_mesh.solve(board, net, injections, stack, step, grid, mask, geoms, temperature, say, stop)
    idx, n = {}, 0
    for name in stack.names:
        ii = np.full((ny, nx), -1, dtype=np.int64)
        m = mask[name]
        ii[m] = np.arange(n, n + int(m.sum()))
        n += int(m.sum())
        idx[name] = ii
    say(f"{net}: {n} nodes at {used:g} mm")

    gs = {}
    for name in stack.names:
        t = stack.copper_um[name] * 1e-6
        if temperature is None:
            gs[name] = t / (RHO_CU * stack.rho_factor)
        else:
            T = temperature[name] if isinstance(temperature, dict) else float(temperature)
            gs[name] = t / (rho_at(T) * stack.rho_factor)
    rows, cols, vals = [], [], []
    for name in stack.names:
        ii = idx[name]
        for axis in (0, 1):
            a, c = (ii[:-1, :], ii[1:, :]) if axis == 0 else (ii[:, :-1], ii[:, 1:])
            ok = (a >= 0) & (c >= 0)
            g = _edge_g(gs[name], ii.shape, axis)
            rows.append(a[ok]); cols.append(c[ok])
            vals.append(np.full(int(ok.sum()), g) if np.isscalar(g) else g[ok])
    rows_l = np.concatenate(rows) if rows else np.array([], int)
    cols_l = np.concatenate(cols) if cols else np.array([], int)
    vals_l = np.concatenate(vals) if vals else np.array([])

    # vias and plated holes: every pair of adjacent layers they span, split over the cells of the barrel
    holes = bridges(board, net, stack)
    brows, bcols, bvals, bmap = [], [], [], []
    for bi, b in enumerate(holes):
        radius = max(b["drill"] / 2 + 0.025, 0.55 * used)
        ci, cj = grid.cell(b["x"], b["y"])
        r = int(math.ceil(radius / used)) + 1
        for k in range(b["span"][0], b["span"][-1]):
            na, nb = stack.names[k], stack.names[k + 1]
            area = math.pi * b["drill"] * (PLATING_UM * 1e-3)
            g_tot = area / (barrel_rho(temperature, stack.names, k, grid, b["x"], b["y"]) * stack.rho_factor * 1e3 * stack.gaps_mm[k])  # rho in ohm*mm; areas and lengths in mm
            pairs = []
            for i in range(max(ci - r, 0), min(ci + r + 1, ny)):
                for j in range(max(cj - r, 0), min(cj + r + 1, nx)):
                    if idx[na][i, j] >= 0 and idx[nb][i, j] >= 0 and \
                            math.hypot(grid.x0 + j * used - b["x"], grid.y0 + i * used - b["y"]) <= radius:
                        pairs.append((idx[na][i, j], idx[nb][i, j]))
            if not pairs and 0 <= ci < ny and 0 <= cj < nx and idx[na][ci, cj] >= 0 and idx[nb][ci, cj] >= 0:
                pairs.append((idx[na][ci, cj], idx[nb][ci, cj]))
            for a_, b_ in pairs:
                brows.append(a_); bcols.append(b_); bvals.append(g_tot / len(pairs)); bmap.append((bi, k))
    brows, bcols, bvals = np.array(brows, int), np.array(bcols, int), np.array(bvals)
    A = sp.coo_matrix((np.concatenate([vals_l, bvals]), (np.concatenate([rows_l, brows]), np.concatenate([cols_l, bcols]))),
                      shape=(n, n))
    A = (A + A.T).tocsr()                        # symmetric adjacency with conductances
    deg = np.asarray(A.sum(axis=1)).ravel()
    L = (sp.diags(deg) - A).tocsr()

    # injections
    errors, inj_nodes = [], []
    avail = {name: mask[name] for name in stack.names}
    for inj in injections:
        nodes = []
        if inj.pads:
            for name, m in pad_cells(grid, stack, inj.pads, avail):
                nodes += list(idx[name][m])
        elif inj.point:
            x, y, lname = inj.point
            if lname in idx:
                i0, j0 = grid.cell(x, y)
                rr = int(math.ceil(POINT_RADIUS_MM / used)) + 1
                for i in range(max(i0 - rr, 0), min(i0 + rr + 1, ny)):
                    for j in range(max(j0 - rr, 0), min(j0 + rr + 1, nx)):
                        if idx[lname][i, j] >= 0 and math.hypot(grid.x0 + j * used - x, grid.y0 + i * used - y) <= POINT_RADIUS_MM:
                            nodes.append(idx[lname][i, j])
                if not nodes and 0 <= i0 < ny and 0 <= j0 < nx and idx[lname][i0, j0] >= 0:
                    nodes.append(idx[lname][i0, j0])
        inj_nodes.append(np.unique(np.array(nodes, dtype=np.int64)))
    if not injections or not len(inj_nodes[0]):
        raise ValueError(f"{injections[0].label if injections else 'the reference'} does not touch copper of {net}")
    ref = inj_nodes[0]
    _, comp = connected_components(A, directed=False)
    live_nodes = comp == comp[ref[0]]
    cur = np.zeros(n)
    kept = []
    for inj, nodes in zip(injections, inj_nodes):
        if len(nodes) and live_nodes[nodes].any():
            nodes = nodes[live_nodes[nodes]]
            cur[nodes] += inj.amps / len(nodes)
            kept.append((inj, nodes))
        else:
            errors.append(f"{inj.label} is not connected to {injections[0].label} through net {net}")
    free = live_nodes.copy()
    free[ref] = False
    unk = np.where(free)[0]
    say(f"{net}: solving {len(unk)} unknowns")
    v = np.full(n, np.nan)
    v[live_nodes] = 0.0
    if len(unk):
        Lr = L[unk][:, unk].tocsc()
        rhs = cur[unk]
        v[unk] = solve_spd(Lr, rhs, CG_THRESHOLD, rtol=1e-9, stop=stop)

    V = {name: np.where(idx[name] >= 0, v[np.maximum(idx[name], 0)], np.nan) for name in stack.names}
    res = DCResult(net, grid, stack, used, step, mask, V, gs, errors=errors)
    loss_total = res.derive()
    # via / hole barrels
    per, heat = {}, {}
    via_loss = 0.0
    for (bi, k), a_, b_, g in zip(bmap, brows, bcols, bvals):
        if not (live_nodes[a_] and live_nodes[b_]):
            continue
        dv = v[a_] - v[b_]
        per.setdefault(bi, {}).setdefault(k, 0.0)
        per[bi][k] += g * dv
        by = heat.setdefault(bi, {})
        by[k] = by.get(k, 0.0) + float(g * dv * dv)
        via_loss += g * dv * dv
    res.add_vias(holes, per, heat)
    res.via_loss_w = via_loss
    res.loss_w = loss_total + via_loss
    for inj, nodes in kept:
        res.drops.append(dict(label=inj.label, amps=inj.amps, mv=float(np.mean(v[nodes])) * 1000, ref=inj is injections[0]))
    return res
