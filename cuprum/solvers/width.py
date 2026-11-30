"""Local conductor width, medial axis and IPC formulas on rasterized copper."""
import math

import numpy as np
from scipy import ndimage

RADIUS_LEVELS = (1, 2, 3, 4, 6, 8, 12, 16, 24)
MIL_MM = 0.0254


def local_width(mask, step):
    """Width (mm) of the conductor at each copper cell: 2 x the largest EDT inside a disk of radius EDT(cell).

    Disk radii are rounded up to RADIUS_LEVELS (cells); cells farther than the last level from any edge keep
    2 x their own EDT (they are in a conductor wider than 2 x 24 cells, where the exact value does not matter)."""
    edt = ndimage.distance_transform_edt(mask)
    w = 2.0 * edt * step
    need = mask & (edt < RADIUS_LEVELS[-1])
    r = np.ceil(edt).astype(int)
    prev = 0
    for level in RADIUS_LEVELS:
        sel = need & (r > prev) & (r <= level)
        prev = level
        if not sel.any():
            continue
        rows, cols = np.where(sel)
        r0, r1 = max(rows.min() - level, 0), min(rows.max() + level + 1, mask.shape[0])
        c0, c1 = max(cols.min() - level, 0), min(cols.max() + level + 1, mask.shape[1])
        yy, xx = np.ogrid[-level:level + 1, -level:level + 1]
        mx = ndimage.maximum_filter(edt[r0:r1, c0:c1], footprint=(yy * yy + xx * xx) <= level * level,
                                    mode="constant", cval=0.0)
        s = sel[r0:r1, c0:c1]
        w[r0:r1, c0:c1][s] = 2.0 * mx[s] * step
    w[~mask] = 0.0
    return w, edt


def medial_cells(edt):
    """Ridge cells of the EDT: a local maximum along at least one of the four axes (strict on one side)."""
    P = np.pad(edt, 1, constant_values=0.0)
    c = edt
    ridge = np.zeros(edt.shape, bool)
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = P[1 + dy:1 + dy + edt.shape[0], 1 + dx:1 + dx + edt.shape[1]]
        b = P[1 - dy:1 - dy + edt.shape[0], 1 - dx:1 - dx + edt.shape[1]]
        ridge |= (c >= a) & (c >= b) & ((c > a) | (c > b))
    return ridge & (edt > 0)


def prune_to_terminals(medial, terminals, max_iter=3000):
    """Remove dead-end branches of the medial axis that do not end in a terminal cell (pad or via)."""
    sk = medial.copy()
    kernel = np.ones((3, 3), int)
    kernel[1, 1] = 0
    for _ in range(max_iter):
        nb = ndimage.convolve(sk.astype(int), kernel, mode="constant")
        ends = sk & (nb <= 1) & ~terminals
        if not ends.any():
            break
        sk &= ~ends
    return sk


def ipc_current(w_mm, t_um, dt, k=0.048):
    """IPC-2221 current (A) of a conductor w_mm wide, t_um thick, for a rise of dt degrees."""
    area = np.asarray(w_mm, dtype=float) / MIL_MM * (t_um / 25.4)
    return k * dt ** 0.44 * np.power(np.maximum(area, 1e-12), 0.725)


def via_ipc_current(drill_mm, dt, plating_um=25.0, k=0.048):
    """Barrel of a via as a conductor of area pi * drill * plating."""
    return float(ipc_current(math.pi * drill_mm, plating_um, dt, k))


def onderdonk_current(area_mm2, ambient_c, seconds=1.0, melt_c=1083.0):
    """Fusing current (A) of a copper cross-section (Onderdonk): I = A_cmil * sqrt(log10(1 + (Tm-Ta)/(234+Ta)) / (33 t))."""
    cmil = np.asarray(area_mm2, dtype=float) * 1973.5
    return cmil * math.sqrt(math.log10(1 + (melt_c - ambient_c) / (234 + ambient_c)) / (33 * seconds))
