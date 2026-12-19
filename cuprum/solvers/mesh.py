"""Triangular mesh of a piece of copper: small triangles where it is narrow or near an edge, large ones inside planes.

The points are the outline (split where it needs to be), a lattice that gets coarser away from the edges, and whatever else the solver
asks for. scipy joins them (Delaunay) and the triangles outside the copper are dropped. A piece of outline that is not a side of some
triangle is split until there is none to speak of, so the mesh has the shape of the copper."""
from dataclasses import dataclass

import numpy as np
import shapely
from scipy import ndimage
from scipy.spatial import Delaunay

OUTLINE_MM = 0.005                      # the outline may move this much (KiCad draws circles with hundreds of points)
COARSEST = 4                            # the largest triangles, in times `size`
SPLITS = 6                              # rounds
SHORTEST_MM = 0.03                      # a piece this short may be missing


@dataclass
class Mesh:
    xy: np.ndarray                      # (n, 2) mm; points that no triangle uses are possible
    tri: np.ndarray                     # (m, 3) point numbers, counterclockwise
    area: np.ndarray                    # mm2 of each triangle
    grad: np.ndarray                    # (m, 3, 2): gradient of the shape function of each corner (1/mm)
    delaunay: Delaunay
    kept: np.ndarray                    # triangle of the Delaunay -> number in `tri`, or -1 outside the copper

    def at(self, xy):
        """Number of the triangle at each point, or of one near it when the point is outside the copper."""
        found = self.delaunay.find_simplex(xy)
        out = np.where(found >= 0, self.kept[found], -1)
        lost = np.flatnonzero(out < 0)
        if len(lost):
            from scipy.spatial import cKDTree
            centre = self.xy[self.tri].mean(axis=1)
            out[lost] = cKDTree(centre).query(xy[lost])[1]
        return out

    def gradient(self, v):
        """Gradient (m, 2) in each triangle of the values `v` of the points."""
        return np.einsum("mk,mkd->md", v[self.tri], self.grad)


    def smooth(self, flow):
        """Values (n, 2) at the points: the mean of `flow` (m, 2) over the triangles around each one. Read between the points, it is much closer
        to the truth than the constant value of a triangle."""
        out, weight = np.zeros(self.xy.shape), np.zeros(len(self.xy))
        for corner in self.tri.T:
            np.add.at(weight, corner, self.area)
            np.add.at(out, corner, flow * self.area[:, None])
        return out / np.maximum(weight, 1e-300)[:, None]


def _rings(polys):
    for p in polys:
        for ring in (p.exterior, *p.interiors):
            yield np.asarray(ring.coords)[:-1, :2]


def _outline(polys, size):
    """(points, pairs of them joined by a piece of outline): no piece is longer than `size`."""
    points, pairs, n = [], [], 0
    for c in _rings(polys):
        d = np.roll(c, -1, axis=0) - c
        parts = np.maximum(1, np.ceil(np.hypot(d[:, 0], d[:, 1]) / size - 1e-9)).astype(int)
        k = np.repeat(np.arange(len(c)), parts)
        t = (np.arange(len(k)) - np.repeat(np.cumsum(parts) - parts, parts)) / parts[k]
        points.append(c[k] + t[:, None] * d[k])
        i = np.arange(len(k))
        pairs.append(np.stack([i, np.roll(i, -1)], axis=1) + n)
        n += len(k)
    return np.concatenate(points), np.concatenate(pairs)


def _inside(grid, mask, size):
    """Points of a lattice that doubles its step with the distance to the edge of the copper. `mask`: the copper on `grid`."""
    far = ndimage.distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1] * grid.step
    if not mask.any():
        return np.zeros((0, 2))
    out, s = [], size
    while True:
        last = s >= COARSEST * size
        xs = np.arange(grid.x0, grid.x0 + grid.nx * grid.step, s)
        ys = np.arange(grid.y0, grid.y0 + grid.ny * grid.step, s * 0.866)
        x, y = np.meshgrid(xs, ys)
        x = x + (np.arange(len(ys)) % 2)[:, None] * s / 2              # rows half a step apart: triangles with equal sides
        j = np.clip(np.rint((x - grid.x0) / grid.step).astype(int), 0, grid.nx - 1)
        i = np.clip(np.rint((y - grid.y0) / grid.step).astype(int), 0, grid.ny - 1)
        d = far[i, j]
        ok = (d >= 0.9 * s) & (last | (d < 1.8 * s))
        out.append(np.stack([x[ok], y[ok]], axis=1))
        if last or not (far >= 1.8 * s).any():
            return np.concatenate(out)
        s *= 2


def _sides(tri, n):
    a = np.sort(tri[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    return np.unique(a[:, 0] * n + a[:, 1])


def triangulate(geom, grid, mask, size, extra=(), stop=None):
    """Mesh of `geom` (shapely, of any number of pieces) with sides of about `size` mm at its edges. `grid`, `mask`: the same copper on a
    grid. `extra`: points (n, 2) that must be in the mesh; returns (Mesh, number of the point of each of them)."""
    shape = geom.simplify(OUTLINE_MM)
    polys = [g for g in getattr(shape, "geoms", [shape]) if g.geom_type == "Polygon" and not g.is_empty]
    edge, pairs = _outline(polys, size)
    extra = np.asarray(extra, float).reshape(-1, 2)
    points = np.concatenate([edge, extra, _inside(grid, mask, size)])
    origin = np.array([grid.x0, grid.y0])
    _, first, number = np.unique(np.rint((points - origin) * 1e4).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    number = number.reshape(-1)
    points, pairs = points[first], number[pairs]
    pairs = pairs[pairs[:, 0] != pairs[:, 1]]
    of_extra = number[len(edge):len(edge) + len(extra)]
    for _ in range(SPLITS):
        if stop:
            stop()
        d = Delaunay(points)
        n = len(points)
        s = np.sort(pairs, axis=1)
        missing = ~np.isin(s[:, 0] * n + s[:, 1], _sides(d.simplices.astype(np.int64), n))
        length = np.hypot(*(points[pairs[:, 0]] - points[pairs[:, 1]]).T)
        missing &= length > SHORTEST_MM
        if not missing.any():
            break
        a, b = pairs[missing].T
        one, two = np.arange(n, n + len(a)), np.arange(n + len(a), n + 2 * len(a))
        points = np.concatenate([points, (2 * points[a] + points[b]) / 3, (points[a] + 2 * points[b]) / 3])
        pairs = np.concatenate([pairs[~missing], np.stack([a, one], 1), np.stack([one, two], 1), np.stack([two, b], 1)])
    tri = d.simplices.astype(np.int64)      # of the last round: the points it added are not in it
    p = points[tri]
    u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    twice = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    back = twice < 0
    tri[back] = tri[back][:, [0, 2, 1]]
    whole = shapely.union_all(polys)
    shapely.prepare(whole)
    centre = p.mean(axis=1)
    keep = (np.abs(twice) > 1e-9) & shapely.contains_xy(whole, centre[:, 0], centre[:, 1])
    kept = np.full(len(tri), -1)
    kept[keep] = np.arange(int(keep.sum()))
    tri, twice = tri[keep], np.abs(twice[keep])
    p = points[tri]
    q, r = np.roll(p, -1, axis=1), np.roll(p, -2, axis=1)
    grad = np.stack([q[..., 1] - r[..., 1], r[..., 0] - q[..., 0]], axis=-1) / twice[:, None, None]
    return Mesh(points, tri, twice / 2, grad, d, kept), of_extra
