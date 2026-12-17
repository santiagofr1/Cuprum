"""Thermal network of the board (steady state), pure numpy/scipy: no pcbnew in here.

One node per grid cell per copper layer inside the outline. Joined by
  - in-plane conductance of each layer: k_Cu*t_cu*fill + k_FR4*t_share (the layer's share of the board thickness),
    harmonic mean between neighbours (square cells, so the conductance of an edge equals the sheet conductance);
  - through the dielectric between adjacent layers: k_FR4*A/d, plus the plated barrel of every via and hole;
  - the outer faces, which lose heat to the ambient by convection + radiation.
k_FR4 is 0.3 W/m.K both in-plane and through-plane (in-plane FR4 is really ~0.8: the copper dominates anyway, and
0.3 keeps the figure comparable with the old 2D tool; the difference is below 1 % on a board with copper pours).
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
CG_THRESHOLD = 400_000          # unknowns above this use Jacobi-preconditioned CG instead of a direct solve
NATURAL_C = 1.32                # h_top = C * (dT / L)^0.25, bottom face half of it
FORCED_C = 3.9                  # h = C * sqrt(v / L_flow)
MIN_DT = 0.5                    # K, floor of the face dT inside the natural-convection law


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
    vertical_scale: float = 1.0       # multiplies the dielectric conductance (tests only: 1e9 lumps the layers like the old 2D tool)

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
    h: dict                           # {model, conv_top, conv_bottom, rad_top, rad_bottom, ...} W/m2K
    dT_faces: tuple                   # mean top and bottom face rise (K)
    q_in: float
    q_out: float
    balance_err: float
    iterations: int
    n_nodes: int
    q_top_w: float = 0.0              # heat leaving through the top face (convection + radiation); with one layer both faces
    q_bottom_w: float = 0.0           # share the nodes, each loses through its own coefficients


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


def face_h(m: Model, dT_top, dT_bot, radiation=True, h_fixed=None):
    """Heat transfer coefficients (W/m2K) of both outer faces for the given mean face rises (K)."""
    amb_k = m.ambient + 273.15
    if h_fixed is not None:
        model, ct, cb = "fixed", h_fixed, h_fixed
    elif m.airflow == "forced" and m.speed_ms > 0:
        ct = cb = FORCED_C * math.sqrt(m.speed_ms / max(m.length_m, 1e-3))
        model = "forced"
    else:
        L = m.area_m2 / max(m.perimeter_m, 1e-6)
        ct = NATURAL_C * (max(dT_top, MIN_DT) / L) ** 0.25
        cb = 0.5 * NATURAL_C * (max(dT_bot, MIN_DT) / L) ** 0.25
        model = "natural"
    rad = lambda dT: 4 * EMISSIVITY * SIGMA * (amb_k + dT / 2) ** 3 if radiation else 0.0
    return {"model": model, "conv_top": ct, "conv_bottom": cb, "rad_top": rad(dT_top), "rad_bottom": rad(dT_bot)}


def _linsolve(A, q, stop=None):
    return solve_spd(A, q, CG_THRESHOLD, rtol=1e-10, stop=stop)


def solve(m: Model, net: Network = None, iterations=3, dT0=(10.0, 10.0), radiation=True, h_fixed=None, q=None, h_use=None,
          stop=None) -> Solution:
    """Solve the temperature field. The face coefficients depend on the face temperature: they are updated
    `iterations` times (natural convection only; forced and fixed h converge in one solve)."""
    net = net or Network(m)
    L = len(m.fill)
    qv = net.q if q is None else q
    dT = tuple(dT0)
    if h_use or h_fixed is not None or (m.airflow == "forced" and m.speed_ms > 0):
        iterations = 1
    for it in range(iterations):
        if stop:
            stop()
        h = dict(h_use) if h_use else face_h(m, dT[0], dT[1], radiation, h_fixed)
        hA = np.zeros(net.n)
        tot_top = (h["conv_top"] + h["rad_top"]) * net.cell_area
        tot_bot = (h["conv_bottom"] + h["rad_bottom"]) * net.cell_area
        hA[net.top] += tot_top
        hA[net.bottom] += tot_bot                # one layer: both faces end up on the same nodes
        rise = _linsolve(net.lap + sp.diags(hA), qv, stop)
        top_rise, bot_rise = rise[net.top], rise[net.bottom]
        dT = (float(top_rise.mean()), float(bot_rise.mean()))
    q_top, q_bot = float(tot_top * top_rise.sum()), float(tot_bot * bot_rise.sum())
    q_out = q_top + q_bot
    q_in = float(qv.sum())
    T = []
    for k in range(L):
        t = np.full(m.inside.shape, np.nan)
        t[m.inside] = m.ambient + rise[net.idx[k][m.inside]]
        T.append(t)
    h = dict(h, area_m2=m.area_m2, perimeter_m=m.perimeter_m, length_m=m.length_m,
             top=h["conv_top"] + h["rad_top"], bottom=h["conv_bottom"] + h["rad_bottom"])
    return Solution(T, h, dT, q_in, q_out, abs(q_out - q_in) / q_in if q_in > 0 else 0.0, iterations, net.n, q_top, q_bot)
