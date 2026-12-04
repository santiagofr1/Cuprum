"""Local conductor width, medial axis and IPC formulas on rasterized copper."""
import math

import numpy as np
from scipy import ndimage

MIL_MM = 0.0254


def local_width(mask, step):
    """(width in mm per copper cell, EDT in cells). The width is the local thickness: 2 x the largest radius among the
    inscribed disks that contain the cell (a disk centred at c has radius EDT(c) and holds the cells closer than that).

    So a cell on the side of a conductor has the width of the conductor, not of the small disk that fits there. True
    corners stay narrower: no large inscribed disk reaches into them (a right-angle corner cell gets 6 x step
    whatever the width of the conductor, and the full width returns about half a width away from the corner)."""
    edt = ndimage.distance_transform_edt(mask)
    radius = np.zeros(mask.shape)                       # cells; filled from the largest disks to the smallest
    left = int(np.count_nonzero(mask))
    for r in _levels(edt):
        if not left:
            break
        centres = edt >= r
        reach = int(math.ceil(r))
        win = tuple(slice(max(k.min() - reach, 0), k.max() + reach + 1) for k in np.nonzero(centres))
        covered = (ndimage.distance_transform_edt(~centres[win]) < r) & mask[win] & (radius[win] == 0)
        radius[win][covered] = r
        left -= int(np.count_nonzero(covered))
    return 2.0 * radius * step, edt


def _levels(edt):
    """Disk radii (cells) to try, largest first: every distinct EDT value up to 8 cells, above that the values rounded
    down to half a cell (up to 24), one cell (up to 64) and 3 % steps. A width is low by less than twice that step."""
    v = edt[edt > 0]
    if not v.size:
        return []
    q = np.where(v <= 8, v, np.where(v <= 24, np.floor(v * 2) / 2, np.floor(v)))
    wide = v > 64
    q[wide] = np.floor(64 * 1.03 ** np.floor(np.log(v[wide] / 64) / math.log(1.03)))
    return np.unique(q)[::-1]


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
