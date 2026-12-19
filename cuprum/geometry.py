"""Rasterizing copper onto a grid, in board millimetres (y down)."""
import numpy as np
from shapely.ops import unary_union

THIN = 1.5      # cells: copper narrower than this is rasterized with this width


def _polygons(geom):
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


class Grid:
    """Raster grid over `bbox` = (x0, y0, x1, y1) in mm; `step` in mm.

    Cell (i, j) is centred at (x0 + j*step, y0 + i*step)."""
    STORED = ("step", "bbox")       # what the engine keeps of it: the arguments of __init__

    def __init__(self, step, bbox):
        self.bbox = tuple(bbox)
        self.x0, self.y0 = self.bbox[0], self.bbox[1]
        self.step = step
        self.nx = int(np.ceil((bbox[2] - bbox[0]) / step)) + 1
        self.ny = int(np.ceil((bbox[3] - bbox[1]) / step)) + 1

    def cell(self, x, y):
        return int(round((y - self.y0) / self.step)), int(round((x - self.x0) / self.step))

    def raster(self, geom):
        """Boolean mask (ny, nx) of the cells whose centre falls inside geom.

        Copper narrower than THIN cells could lose its continuity that way (neighbours are joined by their sides, and a
        diagonal track needs 1.41 cells), so those parts are widened to THIN cells first."""
        polys = _polygons(geom)
        mask = self._inside(polys)
        r = THIN / 2 * self.step
        whole = unary_union(polys)
        thin = [g for g in _polygons(whole.difference(whole.buffer(-r).buffer(r * 1.01))) if g.area > 0.3 * self.step ** 2]
        if thin:
            mask |= self._inside([g for t in thin for g in _polygons(t.buffer(max(0.0, r - t.area / t.length)))])
        return mask

    def _inside(self, polys):
        """Even-odd scan: in each row, every edge that crosses it flips the cells to its right."""
        flips = np.zeros((self.ny, self.nx + 1), np.int32)
        for g in polys:
            for ring in (g.exterior, *g.interiors):
                c = np.asarray(ring.coords)[:, :2]
                x, y = (c[:, 0] - self.x0) / self.step, (c[:, 1] - self.y0) / self.step
                xa, ya, xb, yb = x[:-1], y[:-1], x[1:], y[1:]
                first = np.clip(np.ceil(np.minimum(ya, yb)), 0, self.ny).astype(int)      # rows first <= i < last
                last = np.clip(np.ceil(np.maximum(ya, yb)), 0, self.ny).astype(int)
                n = last - first
                k = np.repeat(np.arange(len(n)), n)
                if len(k):
                    rows = first[k] + np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n)
                    at = xa[k] + (rows - ya[k]) * (xb - xa)[k] / (yb - ya)[k]
                    np.add.at(flips, (rows, np.clip(np.ceil(at), 0, self.nx).astype(int)), 1)
        return (np.cumsum(flips, axis=1)[:, :-1] & 1).astype(bool)
