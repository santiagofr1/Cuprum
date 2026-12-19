"""Cross sections of the copper of one layer, from the DC solution.

For every live cell: the straight chord through it across the current (perpendicular to J averaged over DIRECTION_MM,
tried up to 30 degrees to each side in 10 degree steps; the shortest wins), extended both ways until it leaves the live
copper, and the current that crosses it. A chord is drawn as a digital line, one cell per column (or per row when it is
steeper than 45 degrees), and its current is the signed sum of the network currents of all the grid edges that cross
it: the integral of J.n along the chord, exact on the grid, so the current of a cut from edge to edge is conserved.
All the cells of one digital line share their runs, so every orientation costs one sort of the live cells.

In copper a few cells wide the cells say little about its width. There `exact_sections` measures the same chords on the outline of the copper
and takes the current from the triangles of a mesh; `cross_sections` uses those instead when it is given them.
"""
import math
from dataclasses import dataclass

import numpy as np
import shapely
from scipy import ndimage

ORIENT_DEG = 10                 # line orientations 0, 10, ... 170 degrees
TILTS = 3                       # orientations tried on each side of the perpendicular to the current
DIRECTION_MM = 0.6              # J is averaged over a square of this side to get the direction of the current
N_ORIENT = 180 // ORIENT_DEG
NARROW_CELLS = 10               # copper narrower than this is measured on its outline
IDLE_A = 0.01                   # A across the widest narrow copper: less than this is not worth measuring
SAMPLES = 8                     # points along a chord where the current is read


@dataclass
class Sections:
    """Grid arrays, meaningful on live cells: the chord chosen for each of them."""
    width: np.ndarray           # mm, length of the chord (0 outside live copper)
    amps: np.ndarray            # A, |current crossing the chord|
    orient: np.ndarray          # orientation of the chord, in steps of ORIENT_DEG from the +x axis towards +y
    first: np.ndarray           # first and last cell of the chord along its major axis (columns when
    last: np.ndarray            # the orientation is within 45 degrees of x, rows otherwise)

    def cells(self, i, j):
        """(rows, columns) of the cells of the chord of cell (i, j), from one end to the other."""
        steep, m = _slope(int(self.orient[i, j]))
        u, v = (i, j) if steep else (j, i)                  # position along the major and the minor axis
        major = np.arange(self.first[i, j], self.last[i, j] + 1)
        minor = v + _rise(m, major) - _rise(m, u)
        return (major, minor) if steep else (minor, major)

    def middle(self, i, j):
        rows, cols = self.cells(i, j)
        return int(rows[len(rows) // 2]), int(cols[len(cols) // 2])


def _slope(k):
    """(steep, minor cells per major cell, in -1..1) of orientation k."""
    a = math.radians(k * ORIENT_DEG)
    c, s = math.cos(a), math.sin(a)
    steep = abs(s) > abs(c)
    return steep, (c / s if steep else s / c)


def _rise(m, major):
    return np.floor(m * np.asarray(major) + 0.5).astype(np.int64)


def _runs(live, iu, iv, m, step):
    """Chords of one orientation through every live cell, on a grid whose columns are the major axis. `iu`, `iv`:
    currents towards +column (ny, nx-1) and +row (ny-1, nx). Returns per live cell (np.nonzero order): length (mm),
    signed current (A) towards +row, first and last column."""
    ny, nx = live.shape
    y, x = np.nonzero(live)
    rise = _rise(m, np.arange(nx))
    jump = np.diff(rise, prepend=rise[:1])[x]                # minor step from the previous column on the line
    py = y - jump
    # joined to the previous cell of the line; a diagonal step needs copper in one of the two corner cells, so that a
    # chord cannot slip through a one cell diagonal gap
    px = np.maximum(x - 1, 0)
    inside = (x > 0) & (py >= 0) & (py < ny)
    py = np.clip(py, 0, ny - 1)
    joined = inside & live[py, px] & ((jump == 0) | live[py, x] | live[y, px])
    # edges crossing the line from the side at lower rows to the side at higher rows, booked on a cell of the line
    flux = np.where(y < ny - 1, iv[np.minimum(y, ny - 2), x], 0.0)
    flux -= np.where((jump > 0) & (x > 0), iu[y, px], 0.0)
    drops = np.diff(rise, append=rise[-1:])[x] < 0
    flux += np.where(drops & (x < nx - 1), iu[y, np.minimum(x, nx - 2)], 0.0)
    order = np.argsort((y - rise[x] + rise.max()) * nx + x)  # line by line, along the line
    run = np.cumsum(~joined[order]) - 1
    count = np.bincount(run)
    total = np.bincount(run, weights=flux[order])
    end = np.cumsum(count)
    xs = x[order]
    out = [np.empty(len(x)), np.empty(len(x)), np.empty(len(x), np.int32), np.empty(len(x), np.int32)]
    for a, values in zip(out, (count * step * math.hypot(1, m), total, xs[end - count], xs[end - 1])):
        a[order] = values[run]
    return out


def cross_sections(V, edges, jx, jy, step, progress=None, exact=None):
    """Sections of one layer from its potential V (NaN outside live copper), the currents between its cells (DCResult.edges) and J (A/mm).
    `exact`: what exact_sections gave for the layer."""
    say = progress or (lambda: None)
    live = np.isfinite(V)
    rows, cols = np.nonzero(live)
    n = len(rows)
    out = Sections(np.zeros(V.shape), np.zeros(V.shape), np.zeros(V.shape, np.int8),
                   np.zeros(V.shape, np.int32), np.zeros(V.shape, np.int32))
    if not n or min(V.shape) < 2:
        return out
    across = _across(jx, jy, step, (rows, cols))
    ix, iy = edges
    width, tilt = np.full(n, np.inf), np.full(n, TILTS + 1)
    amps, orient, first, last = np.zeros(n), np.zeros(n, np.int8), np.zeros(n, np.int32), np.zeros(n, np.int32)
    tr = np.lexsort((rows, cols))                           # live cells in the order np.nonzero gives on the transpose
    for k in range(N_ORIENT):
        say()
        off = (k - across + N_ORIENT // 2) % N_ORIENT - N_ORIENT // 2
        if not (np.abs(off) <= TILTS).any():
            continue
        steep, m = _slope(k)
        if steep:
            res = _runs(live.T, iy.T, ix.T, m, step)
            back = np.empty(n, np.int64)
            back[tr] = np.arange(n)
            res = [a[back] for a in res]
        else:
            res = _runs(live, ix, iy, m, step)
        length, flux, lo, hi = res
        off = np.abs(off)
        better = (off <= TILTS) & ((length < width - 1e-9) | ((length < width + 1e-9) & (off < tilt)))
        width[better], tilt[better], amps[better] = length[better], off[better], np.abs(flux[better])
        orient[better], first[better], last[better] = k, lo[better], hi[better]
    for a, values in ((out.width, width), (out.amps, amps), (out.orient, orient), (out.first, first), (out.last, last)):
        a[rows, cols] = values
    if exact is not None:
        i, j, width, amps = exact
        out.width[i, j], out.amps[i, j] = width, amps
    return out


def _across(jx, jy, step, at):
    """Orientation perpendicular to the current, in steps of ORIENT_DEG, at the cells `at`."""
    side = max(1, int(round(DIRECTION_MM / step))) | 1
    ax, ay = (ndimage.uniform_filter(j, side, mode="constant")[at] for j in (jx, jy))
    return np.round((np.degrees(np.arctan2(ay, ax)) + 90) / ORIENT_DEG).astype(int)


def narrow_cells(live):
    """Cells of copper less than NARROW_CELLS wide."""
    r = NARROW_CELLS / 2
    core = ndimage.distance_transform_edt(np.pad(live, 1))[1:-1, 1:-1] > r
    return live & ~(ndimage.distance_transform_edt(~core) <= r) if core.any() else live


def exact_sections(geom, mesh, flow, live, jx, jy, grid):
    """(rows, columns, width, amps) of the narrow cells: the shortest chord of the outline of `geom` through each one, of the same
    orientations as cross_sections, and the current across it. `flow`: J (A/mm) of each triangle of `mesh`."""
    i, j = np.nonzero(narrow_cells(live) & (np.hypot(jx, jy) * NARROW_CELLS * grid.step > IDLE_A))
    if not len(i):
        return None
    across = _across(jx, jy, grid.step, (i, j))
    centre = np.stack([grid.x0 + j * grid.step, grid.y0 + i * grid.step], axis=1)
    out = ~shapely.contains_xy(geom, *centre.T)                 # a cell that only touches the copper: the copper next to it
    if out.any():
        centre[out] = mesh.xy[mesh.tri[mesh.at(centre[out])]].mean(axis=1)
    parts = shapely.get_parts(shapely.boundary(geom))
    xy, part = shapely.get_coordinates(parts, return_index=True)
    same = part[:-1] == part[1:]
    a, b = xy[:-1][same], xy[1:][same]
    tree = shapely.STRtree(shapely.linestrings(np.stack([a, b], axis=1)))
    reach = 1.5 * NARROW_CELLS * grid.step
    width, low, way = np.full(len(i), np.inf), np.zeros(len(i)), np.zeros((len(i), 2))
    for tilt in sorted(range(-TILTS, TILTS + 1), key=abs):      # on a tie, the closest to the perpendicular
        angle = np.radians((across + tilt) * ORIENT_DEG)
        d = np.stack([np.cos(angle), np.sin(angle)], axis=1)
        line, side = tree.query(shapely.linestrings(np.stack([centre - reach * d, centre + reach * d], axis=1)))
        e, f, w = d[line], b[side] - a[side], a[side] - centre[line]
        cross = e[:, 0] * f[:, 1] - e[:, 1] * f[:, 0]
        ok = np.abs(cross) > 1e-12
        line, e, f, w, cross = line[ok], e[ok], f[ok], w[ok], cross[ok]
        t = (w[:, 0] * f[:, 1] - w[:, 1] * f[:, 0]) / cross     # along the chord, from the cell
        u = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / cross     # along the piece of outline
        ok = (u >= -1e-9) & (u <= 1 + 1e-9)
        line, t = line[ok], t[ok]
        hi, lo = np.full(len(i), np.inf), np.full(len(i), -np.inf)
        np.minimum.at(hi, line[t > 0], t[t > 0])
        np.maximum.at(lo, line[t <= 0], t[t <= 0])
        better = hi - lo < width - 1e-6
        width[better], low[better], way[better] = (hi - lo)[better], lo[better], d[better]
    ok = np.isfinite(width)
    i, j, width, low, way, centre = (v[ok] for v in (i, j, width, low, way, centre))
    s = low[:, None] + (np.arange(SAMPLES) + 0.5) / SAMPLES * width[:, None]
    xy = (centre[:, None] + s[..., None] * way[:, None]).reshape(-1, 2)
    flux = np.nan_to_num(flow[mesh.at(xy)]).reshape(len(i), SAMPLES, 2)
    amps = np.abs((flux[..., 1] * way[:, None, 0] - flux[..., 0] * way[:, None, 1]).mean(axis=1) * width)
    return i, j, width, amps
