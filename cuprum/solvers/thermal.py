"""Thermal network of the board (steady state), pure numpy/scipy.

One node per grid cell per copper layer inside the outline. Joined by
  - in-plane conductance of each layer: k_Cu*t_cu*fill + k_FR4*t_share (the layer's share of the board thickness),
    harmonic mean between neighbours (square cells, so the conductance of an edge equals the sheet conductance);
  - through the dielectric between adjacent layers: k_FR4*A/d, plus the plated barrel of every via and hole;
  - the outer faces, where every cell loses heat to the ambient by convection + radiation according to its own temperature.
k_FR4 is 0.3 W/m.K both in-plane and through-plane (in-plane FR4 is really ~0.8: the copper dominates anyway, and
0.3 is on the safe side; the difference is below 1 % on a board with copper pours).
"""
import math
from dataclasses import dataclass, field
from typing import List

import numpy as np
import scipy.sparse as sp

from .linear import solve_spd

K_CU, K_FR4 = 385.0, 0.3        # W/m.K
SIGMA = 5.670374419e-8
EMISSIVITY = 0.9
PLATING_M = 25e-6
CG_THRESHOLD = 100_000          # unknowns above this use multigrid: the layers on top of each other make a direct solve slow
NATURAL_C = 1.32                # h_top = C * (dT / L)^0.25, bottom face half of it
FORCED_C = 3.9                  # h = C * sqrt(v / L_flow)
MIN_DT = 0.5                    # K, floor of a cell's dT inside the natural-convection law
TOL_K = 0.05                    # K, Newton stops when no node moves more than this
MAX_ITERATIONS = 40


@dataclass
class Model:
    step_mm: float
    inside: np.ndarray                # bool (ny, nx): cells inside the board outline
    t_cu_m: List[float]               # copper thickness per layer
    fill: List[np.ndarray]            # copper fraction per layer and cell (0..1)
    gaps_mm: List[float]              # dielectric between layer k and k+1
    t_share_m: float                  # board thickness / number of layers
    q: List[np.ndarray]               # heat per layer and cell (W)
    ambient: float = 25.0
    airflow: str = "natural"
    speed_ms: float = 0.0
    vias: List[tuple] = field(default_factory=list)   # (i, j, k0, k1, drill_mm), k0..k1 layer indices spanned
    vertical_scale: float = 1.0       # multiplies the dielectric conductance (tests only: 1e9 lumps the layers)
    conv_factor: float = 1.0          # multiplies both convection correlations ([environment] convection_factor)
    emissivity: float = EMISSIVITY

    @property
    def area_m2(self):
        return float(self.inside.sum()) * (self.step_mm * 1e-3) ** 2

    @property
    def perimeter_m(self):
        m = np.pad(self.inside, 1)
        edges = sum(int((m[a] != m[b]).sum()) for a, b in (
            (np.s_[1:, :], np.s_[:-1, :]), (np.s_[:, 1:], np.s_[:, :-1])))
        return edges * self.step_mm * 1e-3

    @property
    def length_m(self):
        """Board length along x (the flow direction assumed for forced convection)."""
        cols = np.where(self.inside.any(axis=0))[0]
        return (cols.max() - cols.min() + 1) * self.step_mm * 1e-3 if len(cols) else 0.1


@dataclass
class Solution:
    T: List[np.ndarray]               # C per layer, NaN outside the outline
    h: dict                           # {model, conv_top, ... means over the face; top, top_min, top_max} W/m2K
    dT_faces: tuple                   # mean top and bottom face rise (K)
    q_in: float
    q_out: float
    balance_err: float
    iterations: int
    n_nodes: int
    q_top_w: float = 0.0              # heat leaving through the top face (convection + radiation); with one layer both faces
    q_bottom_w: float = 0.0           # share the nodes, each loses through its own coefficients
    rad_top_w: float = 0.0            # the part of q_top_w that is radiation
    rad_bottom_w: float = 0.0
    rise: np.ndarray = None           # K over ambient of every node
    hA: np.ndarray = None             # W/K from every node to the ambient at the solution


class Network:
    """Conductance matrix (without the faces) and the node numbering of a Model."""

    def __init__(self, m: Model):
        self.m = m
        L = len(m.fill)
        ny, nx = m.inside.shape
        self.idx, n = [], 0
        for _ in range(L):
            ii = np.full((ny, nx), -1, np.int64)
            ii[m.inside] = np.arange(n, n + int(m.inside.sum()))
            n += int(m.inside.sum())
            self.idx.append(ii)
        self.n = n
        self.cell_area = (m.step_mm * 1e-3) ** 2
        rows, cols, vals = [], [], []

        def edge(a, b, g):
            rows.extend([a, b, a, b])
            cols.extend([b, a, a, b])
            vals.extend([-g, -g, g, g])

        for k in range(L):
            gs = K_CU * m.t_cu_m[k] * m.fill[k] + K_FR4 * m.t_share_m
            ii = self.idx[k]
            for a, c, ga, gc in ((ii[:-1, :], ii[1:, :], gs[:-1, :], gs[1:, :]),
                                 (ii[:, :-1], ii[:, 1:], gs[:, :-1], gs[:, 1:])):
                ok = (a >= 0) & (c >= 0)
                edge(a[ok], c[ok], (2 * ga * gc / (ga + gc))[ok])
        for k in range(L - 1):
            a, c = self.idx[k][m.inside], self.idx[k + 1][m.inside]
            edge(a, c, np.full(len(a), m.vertical_scale * K_FR4 * self.cell_area / (m.gaps_mm[k] * 1e-3)))
        for k in range(L - 1):
            sel = [v for v in m.vias if v[2] <= k < v[3] and m.inside[v[0], v[1]]]
            if sel:
                ii = np.array([v[0] for v in sel])
                jj = np.array([v[1] for v in sel])
                dr = np.array([v[4] for v in sel])
                g = K_CU * math.pi * dr * 1e-3 * PLATING_M / (m.gaps_mm[k] * 1e-3)
                edge(self.idx[k][ii, jj], self.idx[k + 1][ii, jj], g)
        r, c_, v = np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)
        self.lap = sp.coo_matrix((v, (r, c_)), shape=(n, n)).tocsr()
        self.q = np.zeros(n)
        for k in range(L):
            self.q[self.idx[k][m.inside]] = m.q[k][m.inside]
        self.top = self.idx[0][m.inside]
        self.bottom = self.idx[-1][m.inside]


def face_h(m: Model, rise, face, radiation=True, h_fixed=None):
    """(convection, radiation, dq/dT) in W/m2K of the outer face `face` ("top" or "bottom") for cells `rise` kelvin over the
    ambient, each at its own temperature. q = (convection + radiation) * rise is the heat flux they lose; dq/dT is its slope.

    Natural convection is the laminar correlation of a horizontal plate, h = C (dT/L)^0.25, taken with the rise of the cell
    itself; forced does not depend on the temperature. Radiation is the exact exchange of a small grey surface with
    surroundings at the ambient, eps sigma (Ts^4 - Ta^4)."""
    ta = m.ambient + 273.15
    rise = np.asarray(rise, float)
    slope = 0.0
    if h_fixed is not None:
        conv = np.full(rise.shape, float(h_fixed))
        slope = conv
    elif m.airflow == "forced" and m.speed_ms > 0:
        conv = np.full(rise.shape, m.conv_factor * FORCED_C * math.sqrt(m.speed_ms / max(m.length_m, 1e-3)))
        slope = conv
    else:
        L = m.area_m2 / max(m.perimeter_m, 1e-6)
        c = m.conv_factor * NATURAL_C * (1.0 if face == "top" else 0.5)
        conv = c * (np.maximum(rise, MIN_DT) / L) ** 0.25
        slope = np.where(rise > MIN_DT, 1.25, 1.0) * conv
    if not radiation:
        return conv, np.zeros(rise.shape), slope + 0.0 * rise
    ts = ta + rise
    rad = m.emissivity * SIGMA * (ts ** 2 + ta ** 2) * (ts + ta)
    return conv, rad, slope + 4 * m.emissivity * SIGMA * ts ** 3


def convection_model(m: Model, h_fixed=None):
    return "fixed" if h_fixed is not None else "forced" if m.airflow == "forced" and m.speed_ms > 0 else "natural"


def _linsolve(A, q, stop=None):
    return solve_spd(A, q, CG_THRESHOLD, rtol=1e-10, stop=stop)


def solve(m: Model, net: Network = None, start=10.0, radiation=True, h_fixed=None, q=None, hA=None, stop=None) -> Solution:
    """Solve the temperature field. Every outer cell loses heat according to its own temperature (face_h), so the balance is
    not linear: it is solved by Newton's method from `start` (a rise in K, or the `rise` of an earlier Solution) until no node
    moves more than TOL_K. The loss grows faster than the temperature, so Newton does not overshoot for long.

    With `hA` (W/K per node, the `hA` of a Solution) the network is linear and solved once with those coefficients."""
    net = net or Network(m)
    L = len(m.fill)
    qv = net.q if q is None else q
    cell = net.cell_area

    def faces(rise):
        """[(nodes, conv W/K, rad W/K, slope W/K)] of the two outer faces (one layer: both are on the same nodes)."""
        out = []
        for face, nodes in (("top", net.top), ("bottom", net.bottom)):
            conv, rad, slope = face_h(m, rise[nodes], face, radiation, h_fixed)
            out.append((nodes, conv * cell, rad * cell, slope * cell))
        return out

    def add(pairs):
        total = np.zeros(net.n)
        for nodes, values in pairs:
            total[nodes] += values
        return total

    if hA is not None:
        rise, iterations = _linsolve(net.lap + sp.diags(hA), qv, stop), 1
    else:
        rise = np.full(net.n, float(start)) if np.isscalar(start) else np.asarray(start, float)
        linear = not radiation and convection_model(m, h_fixed) != "natural"
        for iterations in range(1, MAX_ITERATIONS + 1):
            if stop:
                stop()
            now = faces(rise)
            lost = add((n, (c + r) * rise[n]) for n, c, r, _ in now)
            slope = add((n, s) for n, _, _, s in now)
            new = _linsolve(net.lap + sp.diags(slope), qv - lost + slope * rise, stop)
            moved, rise = float(np.abs(new - rise).max()), new
            if linear or moved < TOL_K:
                break
        else:
            raise ValueError(f"the thermal solve did not converge in {MAX_ITERATIONS} iterations")
    now = faces(rise)
    if hA is None:
        hA = add((n, c + r) for n, c, r, _ in now)
        face_w = [(float(((c + r) * rise[n]).sum()), float((r * rise[n]).sum())) for n, c, r, _ in now]
    else:                                        # the caller's coefficients: what each face loses is not asked for
        face_w = [(float((hA[n] * rise[n]).sum()) / (2 if L == 1 else 1), 0.0) for n, _, _, _ in now]
    (q_top, rad_top), (q_bot, rad_bot) = face_w
    q_out = q_top + q_bot
    q_in = float(qv.sum())
    T = []
    for k in range(L):
        t = np.full(m.inside.shape, np.nan)
        t[m.inside] = m.ambient + rise[net.idx[k][m.inside]]
        T.append(t)
    h = {"model": convection_model(m, h_fixed), "area_m2": m.area_m2, "perimeter_m": m.perimeter_m, "length_m": m.length_m}
    for name, (_, conv, rad, _) in zip(("top", "bottom"), now):
        h.update({f"conv_{name}": float(conv.mean()) / cell, f"rad_{name}": float(rad.mean()) / cell,
                  name: float((conv + rad).mean()) / cell, f"{name}_min": float((conv + rad).min()) / cell,
                  f"{name}_max": float((conv + rad).max()) / cell})
    dT = (float(rise[net.top].mean()), float(rise[net.bottom].mean()))
    return Solution(T, h, dT, q_in, q_out, abs(q_out - q_in) / q_in if q_in > 0 else 0.0, iterations, net.n, q_top, q_bot,
                    rad_top, rad_bot, rise, hA)
