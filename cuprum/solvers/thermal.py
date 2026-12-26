"""Thermal network of the board (steady state), pure numpy/scipy.

One node per grid cell per copper layer inside the outline, and per plane that cuts a dielectric into slabs of at most
SLAB_MM; under a face where a part puts its heat there is also a slab of OUTER_MM: the heat of a small pad spreads in three
dimensions from the first tenths of a millimetre, and thick slabs there spread it too well (#173). Joined by
  - in-plane conductance: k_Cu*t_cu*fill of the copper layers, plus on every level k_FR4_XY times its share of the board
    thickness (half of each slab next to it);
  - through each slab: k_FR4_Z*A/d, plus the plated barrel of every via and hole;
  - the outer faces, where every cell loses heat to the ambient by convection + radiation according to its own temperature.
Cells may be refined where heat is made (#173): a Model is drawn on a grid of pixels, and `side` says how many pixels wide
the cells are in every block of `block` x `block` of them. Two neighbouring cells of any size are joined by their two half
cells in series.
FR4 is a woven laminate and conducts better along the weave than across it: k_FR4_XY = 0.8 W/m.K in-plane and
k_FR4_Z = 0.3 W/m.K through the thickness. Measured: K. Azar and J. E. Graebner, "Experimental determination of thermal
conductivity of printed wiring boards", SEMI-THERM XII, 1996, 0.81 and 0.29; F. Sarvar, N. J. Poole and P. A. Witting,
J. Electron. Mater. 19 (1990) 1345, 1.06 and 0.34. The lower pair is used.
"""
import math
from dataclasses import dataclass, field
from typing import List

import numpy as np
import scipy.sparse as sp

from .linear import Reuse, solve_spd

K_CU = 385.0                    # W/m.K
K_FR4_XY, K_FR4_Z = 0.8, 0.3    # W/m.K, along the laminate and across it
SIGMA = 5.670374419e-8
EMISSIVITY = 0.9
PLATING_M = 25e-6
SLAB_MM = 0.5                   # a dielectric is cut into slabs no thicker than this: under a heated area not much wider
                                # than the board is thick the heat spreads in three dimensions, and one slab reads low
OUTER_MM = 0.1                  # the slab next to a face with a heated part; against slabs of 0.05 mm all over: within 4 %
CG_THRESHOLD = 100_000          # unknowns above this use multigrid: the layers on top of each other make a direct solve slow
NATURAL_C = 1.32                # h_top = C * (dT / L)^0.25, bottom face half of it
FORCED_C = 3.9                  # h = C * sqrt(v / L_flow)
MIN_DT = 0.5                    # K, floor of a cell's dT inside the natural-convection law
TOL_K = 0.05                    # K, Newton stops when no node moves more than this
MAX_ITERATIONS = 40


def slab_thicknesses(gap, top, bottom):
    """The slabs (mm, from the top) a dielectric of `gap` mm is cut into; `top` and `bottom`: it lies under a face with a
    heated part, and has a thin slab on that side."""
    first, last = [OUTER_MM] * bool(top), [OUTER_MM] * bool(bottom)
    rest = gap - sum(first) - sum(last)
    if rest < OUTER_MM - 1e-9:          # too thin for both: even slabs no thicker than two of them
        parts = max(int(math.ceil(gap / (2 * OUTER_MM if first + last else SLAB_MM) - 1e-9)), 1)
        return [gap / parts] * parts
    parts = max(int(math.ceil(rest / SLAB_MM - 1e-9)), 1)
    return first + [rest / parts] * parts + last


@dataclass
class Package:
    """A part as the JEDEC two-resistor model (JESD15-3): its junction is a node of its own, joined to the board through
    theta_jb and to the top of its case through theta_jc; the case loses heat like a cell of the face it is on."""
    ref: str
    power: float                      # W made at the junction
    theta_jb: float                   # K/W, above 0
    theta_jc: float                   # K/W, junction to the top of the case
    cells: List                       # per layer, the pixels under its pads (bool (ny, nx) or their indices): the board end of theta_jb
    area_m2: float = 0.0              # top of the case; 0: not known, so no heat leaves it to the air
    face: str = "top"
    weights: List = None              # per layer, the share of each of those pixels that is under a pad; None: all of it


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
    packages: List[Package] = field(default_factory=list)
    covered: dict = field(default_factory=dict)   # face -> fraction (ny, nx) of each cell under the case of a package
    conv_factor: float = 1.0          # multiplies both convection correlations ([environment] convection_factor)
    emissivity: float = EMISSIVITY
    heated: tuple = (True, True)      # the top and the bottom face have parts that put heat into them: a thin slab there
    block: int = 1                    # pixels along the side of the largest cells
    side: np.ndarray = None           # int (ny/block, nx/block): pixels along the side of the cells of each block, a divisor
                                      # of `block`; None: every pixel is a cell. `inside` and `fill` are the same all over a cell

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
    T: List[np.ndarray]               # C per layer on the pixels of the model, NaN outside the outline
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
    q_case_w: float = 0.0             # heat leaving from the cases of the packages, and the part of it that is radiation
    rad_case_w: float = 0.0
    packages: List[dict] = field(default_factory=list)   # per Package: {ref, t_junction, t_case, to_board_w, to_air_w}


class Network:
    """Conductance matrix (without the faces) and the node numbering of a Model."""

    def __init__(self, m: Model):
        self.m = m
        L = len(m.fill)
        leaf, size = self._cells(m)                       # cell of each inside pixel (-1 outside), pixels along its side
        pixel_leaf = leaf[m.inside]
        count = np.bincount(pixel_leaf)
        inner = len(count)
        level_layer, slabs = [0], []        # the copper layer of each level (None: inside a dielectric); (m, gap) of each slab
        for k, gap in enumerate(m.gaps_mm[:L - 1]):
            cut = slab_thicknesses(gap, k == 0 and m.heated[0], k == L - 2 and m.heated[1])
            slabs += [(d * 1e-3, k) for d in cut]
            level_layer += [None] * (len(cut) - 1) + [k + 1]
        share = np.zeros(len(level_layer))
        for i, (d, _) in enumerate(slabs):
            share[i:i + 2] += d / 2
        share = share * (m.t_share_m * L / share.sum()) if slabs else np.array([m.t_share_m])
        n = inner * len(level_layer)
        self.idx = [np.where(leaf >= 0, leaf + i * inner, -1) for i, k in enumerate(level_layer) if k is not None]
        area = count * (m.step_mm * 1e-3) ** 2            # m2 of each cell
        rows, cols, vals = [], [], []
        diag = np.zeros(n + len(m.packages))

        def edge(a, b, g):              # a conductance g between the nodes a and b: its two diagonal terms are summed here
            a, b = a.astype(np.int32), b.astype(np.int32)     # half the memory of the matrix while it is built
            rows.extend([a, b])
            cols.extend([b, a])
            vals.extend([-g, -g])
            np.add.at(diag, a, g)
            np.add.at(diag, b, g)

        a, c, length, sa, sc = self._sides(leaf, size)
        for i, (k, t) in enumerate(zip(level_layer, share)):
            gs = np.full(inner, K_FR4_XY * t)
            if k is not None:
                gs[pixel_leaf] += K_CU * m.t_cu_m[k] * m.fill[k][m.inside]      # the same on every pixel of a cell
            ga, gc = gs[a], gs[c]
            edge(a + i * inner, c + i * inner, length * (2 * ga * gc / (sa * gc + sc * ga)))     # the two half cells in series
        every_cell = np.arange(inner)
        for i, (d, k) in enumerate(slabs):
            edge(every_cell + i * inner, every_cell + (i + 1) * inner, m.vertical_scale * K_FR4_Z * area / d)
            sel = [v for v in m.vias if v[2] <= k < v[3] and m.inside[v[0], v[1]]]
            if sel:
                via = leaf[[v[0] for v in sel], [v[1] for v in sel]]
                dr = np.array([v[4] for v in sel])
                edge(via + i * inner, via + (i + 1) * inner, K_CU * math.pi * dr * 1e-3 * PLATING_M / d)
        self.junction, self.under = np.arange(n, n + len(m.packages)), []
        for j, p in zip(self.junction, m.packages):      # theta_jb, shared evenly by the area under the pads
            nodes = np.concatenate([self.idx[k][mask] for k, mask in enumerate(p.cells)])
            share = np.ones(len(nodes)) if p.weights is None else np.concatenate(p.weights)
            share = share / share.sum()
            self.under.append((nodes, share))
            edge(np.full(len(nodes), j), nodes, share / p.theta_jb)
        self.cells_n, n = n, n + len(m.packages)
        self.n = n
        every = np.arange(n, dtype=np.int32)
        r, c_, v = np.concatenate(rows + [every]), np.concatenate(cols + [every]), np.concatenate(vals + [diag])
        rows.clear(), cols.clear(), vals.clear()
        self.lap = sp.coo_matrix((v, (r, c_)), shape=(n, n)).tocsr()
        self.area = area                                  # per cell, in the order of the nodes of a layer
        first = [ii[m.inside].min() if inner else 0 for ii in (self.idx[0], self.idx[-1])]
        self.top, self.bottom = (np.arange(a, a + inner) for a in first)
        self.open = {face: area - np.bincount(pixel_leaf, weights=cov[m.inside], minlength=inner) * (m.step_mm * 1e-3) ** 2
                     for face, cov in m.covered.items()}
        self.q = self.spread(m.q)
        self.q[self.junction] = [p.power for p in m.packages]

    @staticmethod
    def _cells(m):
        """(cell of each pixel inside the outline, -1 outside; pixels along the side of its cell)."""
        ny, nx = m.inside.shape
        if m.side is None:
            leaf = np.full((ny, nx), -1, np.int32)
            leaf[m.inside] = np.arange(int(m.inside.sum()))
            return leaf, np.ones((ny, nx), np.int8)
        size = np.repeat(np.repeat(m.side.astype(np.int8), m.block, 0), m.block, 1)
        i, j = (x.astype(np.int32) for x in np.ogrid[:ny, :nx])
        first = (i % size == 0) & (j % size == 0) & m.inside                    # the pixel that names each cell
        number = (np.cumsum(first, dtype=np.int32) - 1).reshape(ny, nx)
        leaf = np.where(m.inside, number[i - i % size, j - j % size], -1)
        return leaf, size

    @staticmethod
    def _sides(leaf, size):
        """(cell, cell, pixels of side shared, pixels along the side of each) of every two cells that touch."""
        out = [[] for _ in range(5)]
        for axis in (0, 1):
            a, c = (np.s_[:-1, :], np.s_[1:, :]) if axis == 0 else (np.s_[:, :-1], np.s_[:, 1:])
            ok = (leaf[a] >= 0) & (leaf[c] >= 0) & (leaf[a] != leaf[c])
            length = np.minimum(size[a], size[c])
            # the shared side is as long as the smaller cell: taken once, at its first pixel
            ok &= (np.arange(ok.shape[1 - axis]) % length if axis == 0 else np.arange(ok.shape[0])[:, None] % length) == 0
            for part, v in zip(out, (leaf[a], leaf[c], length, size[a], size[c])):
                part.append(v[ok])
        return [np.concatenate(p) for p in out]

    def spread(self, maps):
        """Node vector of the sum over each cell of `maps`, one pixel map of watts per layer."""
        out = np.zeros(self.n)
        for k, q in enumerate(maps):
            out += np.bincount(self.idx[k][self.m.inside], weights=q[self.m.inside], minlength=self.n)
        return out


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


def case_h(m: Model, p: Package, rise_j, radiation=True, h_fixed=None):
    """(rise of the case, convection W/K, radiation W/K, dq/dT of the junction node) of the path junction -> theta_jc -> case
    -> ambient, for a junction `rise_j` K over the ambient."""
    if not p.area_m2:
        return rise_j, 0.0, 0.0, 0.0
    x = rise_j
    for _ in range(50):              # x + theta_jc q(x) = rise_j: monotone and convex, Newton comes down to it
        conv, rad, slope = face_h(m, x, p.face, radiation, h_fixed)
        step = (x + p.theta_jc * p.area_m2 * float(conv + rad) * x - rise_j) / (1 + p.theta_jc * p.area_m2 * float(slope))
        x -= step
        if abs(step) < 1e-9:
            break
    conv, rad, slope = face_h(m, x, p.face, radiation, h_fixed)
    q1 = p.area_m2 * float(conv + rad)
    share = x / rise_j if rise_j else 1.0 / (1 + p.theta_jc * q1)
    series = p.area_m2 * float(slope)
    return float(x), p.area_m2 * float(conv) * share, p.area_m2 * float(rad) * share, series / (1 + p.theta_jc * series)


def convection_model(m: Model, h_fixed=None):
    return "fixed" if h_fixed is not None else "forced" if m.airflow == "forced" and m.speed_ms > 0 else "natural"


def _linsolve(A, q, stop=None, reuse=None, x0=None):
    return solve_spd(A, q, CG_THRESHOLD, 1e-10, stop, reuse, x0)


def solve(m: Model, net: Network = None, start=10.0, radiation=True, h_fixed=None, q=None, hA=None, stop=None,
          reuse: Reuse = None) -> Solution:
    """Solve the temperature field. Every outer cell loses heat according to its own temperature (face_h), so the balance is
    not linear: it is solved by Newton's method from `start` (a rise in K, or the `rise` of an earlier Solution) until no node
    moves more than TOL_K. The loss grows faster than the temperature, so Newton does not overshoot for long.

    With `hA` (W/K per node, the `hA` of a Solution) the network is linear and solved once with those coefficients.

    The matrices of a network differ only in the losses of the outer faces, so the preconditioner of the first serves the
    rest; a `reuse` object carries it into later solves of the same network."""
    net = net or Network(m)
    reuse = reuse or Reuse()
    L = len(m.fill)
    qv = net.q if q is None else q

    def faces(rise):
        """[(nodes, conv W/K, rad W/K, slope W/K)] of the two outer faces (one layer: both are on the same nodes) and of the
        cases of the packages."""
        out = []
        for face, nodes in (("top", net.top), ("bottom", net.bottom)):
            conv, rad, slope = face_h(m, rise[nodes], face, radiation, h_fixed)
            open_ = net.open.get(face, net.area)
            out.append((nodes, conv * open_, rad * open_, slope * open_))
        if m.packages:
            cases = [case_h(m, p, float(rise[j]), radiation, h_fixed) for j, p in zip(net.junction, m.packages)]
            out.append((net.junction, *(np.array([c[i] for c in cases]) for i in (1, 2, 3))))
        return out

    def add(pairs):
        total = np.zeros(net.n)
        for nodes, values in pairs:
            total[nodes] += values
        return total

    if hA is not None:
        rise, iterations = _linsolve(net.lap + sp.diags(hA), qv, stop, reuse), 1
    else:
        rise = np.full(net.n, float(start)) if np.isscalar(start) else np.asarray(start, float)
        linear = not radiation and convection_model(m, h_fixed) != "natural"
        for iterations in range(1, MAX_ITERATIONS + 1):
            if stop:
                stop()
            now = faces(rise)
            lost = add((n, (c + r) * rise[n]) for n, c, r, _ in now)
            slope = add((n, s) for n, _, _, s in now)
            new = _linsolve(net.lap + sp.diags(slope), qv - lost + slope * rise, stop, reuse, rise)
            moved, rise = float(np.abs(new - rise).max()), new
            if linear or moved < TOL_K:
                break
        else:
            raise ValueError(f"the thermal solve did not converge in {MAX_ITERATIONS} iterations")
    now = faces(rise)
    if hA is None:
        hA = add((n, c + r) for n, c, r, _ in now)
        lost_w = [(float(((c + r) * rise[n]).sum()), float((r * rise[n]).sum())) for n, c, r, _ in now]
    else:                                        # the caller's coefficients: what each face loses is not asked for
        lost_w = [(float((hA[n] * rise[n]).sum()) / (2 if L == 1 and i < 2 else 1), 0.0) for i, (n, _, _, _) in enumerate(now)]
    (q_top, rad_top), (q_bot, rad_bot) = lost_w[:2]
    q_case, rad_case = lost_w[2] if m.packages else (0.0, 0.0)
    q_out = q_top + q_bot + q_case
    q_in = float(qv.sum())
    T = []
    for k in range(L):
        t = np.full(m.inside.shape, np.nan)
        t[m.inside] = m.ambient + rise[net.idx[k][m.inside]]
        T.append(t)
    h = {"model": convection_model(m, h_fixed), "area_m2": m.area_m2, "perimeter_m": m.perimeter_m, "length_m": m.length_m}
    for name, nodes in (("top", net.top), ("bottom", net.bottom)):     # of the surface, under a package case or not
        conv, rad, _ = face_h(m, rise[nodes], name, radiation, h_fixed)
        mean = lambda v: float(np.average(v, weights=net.area))
        h.update({f"conv_{name}": mean(conv), f"rad_{name}": mean(rad), name: mean(conv + rad),
                  f"{name}_min": float((conv + rad).min()), f"{name}_max": float((conv + rad).max())})
    dT = tuple(float(np.average(rise[n], weights=net.area)) for n in (net.top, net.bottom))
    packages = []
    for j, p, under in zip(net.junction, m.packages, net.under):
        x_case, conv, rad, _ = case_h(m, p, float(rise[j]), radiation, h_fixed)
        packages.append({"ref": p.ref, "t_junction": m.ambient + float(rise[j]), "t_case": m.ambient + x_case,
                         "to_board_w": float(((rise[j] - rise[under[0]]) * under[1]).sum() / p.theta_jb), "to_air_w": float((conv + rad) * rise[j])})
    return Solution(T, h, dT, q_in, q_out, abs(q_out - q_in) / q_in if q_in > 0 else 0.0, iterations, net.n, q_top, q_bot,
                    rad_top, rad_bot, rise, hA, q_case, rad_case, packages)
