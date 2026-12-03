"""Shortest paths along the copper of one net: a raster graph over all layers with vias and plated holes as edges.

Used by the hot loop (path lengths and loop area) and by the decoupling check (distance along copper). The graph covers
only a window of the board, so the big ground pour is never rasterized whole.
"""
import math

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import box

from ..geometry import Grid, net_copper
from ..solvers.dc import _bridges, pad_cells

SQRT2 = math.sqrt(2.0)
NO_PRED = -9999


def net_layer_copper(ctx, net, layer_id):
    key = ("netcu", net, layer_id)
    if key not in ctx.cache:
        ctx.cache[key] = net_copper(ctx.board, net, layer_id)
    return ctx.cache[key]


def get_graph(ctx, net, bbox, step=0.1):
    """Cached NetGraph of `net` over bbox (x0, y0, x1, y1 in mm)."""
    key = ("graph", net, tuple(bbox), step)           # exact: a graph another check built must not stand in for this one
    if key not in ctx.cache:
        ctx.cache[key] = NetGraph(ctx, net, bbox, step)
    return ctx.cache[key]


def window(points, margin):
    """Bounding box of (x, y) points grown by margin."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)


class NetGraph:
    def __init__(self, ctx, net, bbox, step=0.1):
        stack = ctx.stack
        self.stack, self.step, self.net = stack, step, net
        self.grid = Grid(ctx.board, step, bbox)
        g = self.grid
        win = box(*bbox)
        self.mask, self.idx = {}, {}
        xs, ys = [], []
        n = 0
        for lid, name in zip(stack.ids, stack.names):
            m = g.raster(net_layer_copper(ctx, net, lid).intersection(win))
            ii = np.full(m.shape, -1, dtype=np.int64)
            ii[m] = np.arange(n, n + int(m.sum()))
            n += int(m.sum())
            i, j = np.nonzero(m)
            ys.append(g.y0 + i * step)
            xs.append(g.x0 + j * step)
            self.mask[name], self.idx[name] = m, ii
        self.n = n
        self.x = np.concatenate(xs) if xs else np.array([])
        self.y = np.concatenate(ys) if ys else np.array([])
        rows, cols, ws = [], [], []

        def link(a, c, w, extra=None):
            ok = (a >= 0) & (c >= 0)
            if extra is not None:
                ok &= extra
            rows.append(a[ok]); cols.append(c[ok]); ws.append(np.full(int(ok.sum()), w))
        for name in stack.names:
            ii = self.idx[name]
            link(ii[:-1, :], ii[1:, :], step)
            link(ii[:, :-1], ii[:, 1:], step)
            link(ii[:-1, :-1], ii[1:, 1:], step * SQRT2, (ii[:-1, 1:] >= 0) | (ii[1:, :-1] >= 0))
            link(ii[:-1, 1:], ii[1:, :-1], step * SQRT2, (ii[:-1, :-1] >= 0) | (ii[1:, 1:] >= 0))
        self._vias(ctx, rows, cols, ws)
        r = np.concatenate(rows) if rows else np.array([], int)
        c = np.concatenate(cols) if cols else np.array([], int)
        w = np.concatenate(ws) if ws else np.array([])
        self.A = sp.coo_matrix((w, (r, c)), shape=(n, n)).tocsr() if n else sp.csr_matrix((0, 0))

    def _vias(self, ctx, rows, cols, ws):
        st, g = self.stack, self.grid
        for b in _bridges(ctx.board, self.net, st):
            ci, cj = g.cell(b["x"], b["y"])
            radius = max(b["drill"] / 2 + 0.15, 1.2 * self.step)
            r = int(math.ceil(radius / self.step))
            for k in range(b["span"][0], b["span"][-1]):
                na, nb = self.idx[st.names[k]], self.idx[st.names[k + 1]]
                for i in range(max(ci - r, 0), min(ci + r + 1, g.ny)):
                    for j in range(max(cj - r, 0), min(cj + r + 1, g.nx)):
                        if na[i, j] >= 0 and nb[i, j] >= 0 and \
                                math.hypot((i - ci) * self.step, (j - cj) * self.step) <= radius:
                            rows.append(np.array([na[i, j]])); cols.append(np.array([nb[i, j]]))
                            ws.append(np.array([max(st.gaps_mm[k], 0.05)]))

    def nodes(self, pads):
        """Node indices under pcbnew pads (empty when the pads touch no copper of the net inside the window)."""
        out = [self.idx[name][m] for name, m in pad_cells(self.grid, self.stack, pads, self.mask)]
        return np.unique(np.concatenate(out)) if out else np.array([], dtype=np.int64)

    def dist(self, src, limit=np.inf):
        """Distance in mm from the nearest source node to every node (inf where unreachable)."""
        if not len(src):
            return np.full(self.n, np.inf)
        return dijkstra(self.A, directed=False, indices=src, min_only=True, limit=limit)

    def path(self, src, dst):
        """(length mm, [(x, y)] from a source node to a destination node) of the shortest path, or None."""
        if not len(src) or not len(dst):
            return None
        d, pred, _ = dijkstra(self.A, directed=False, indices=src, min_only=True, return_predecessors=True)
        k = int(np.argmin(d[dst]))
        if not np.isfinite(d[dst[k]]):
            return None
        node, pts = int(dst[k]), []
        while node >= 0:
            pts.append((float(self.x[node]), float(self.y[node])))
            node = int(pred[node]) if pred[node] != NO_PRED else -1
        return float(d[dst[k]]), pts[::-1]
