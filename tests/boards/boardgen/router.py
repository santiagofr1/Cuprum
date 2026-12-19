"""Grid router for the few signal nets of the small boards.

Deterministic A* on a 0.25 mm grid with two layers and 8 directions: a via costs 8 cells, a bend 1 cell, and a path never turns
by 90 degrees or more. Copper the board already has (tracks, vias, zones) counts as connected, and only what is left open gets
routed. A net that cannot be routed rips up the nets in its way and retries; if it still fails after 20 attempts the generator
stops: a board is never written with an open net. (The board Load is not routed here: its copper is frozen in load_routes.json.)
"""
import heapq
import math

import numpy as np

LAYERS = ("F.Cu", "B.Cu")
ORTH, DIAG, BEND, VIA = 10, 14, 10, 80
DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


class RoutingError(Exception):
    pass


def _rect_dist(px, py, cx, cy, hw, hh):
    return np.hypot(np.maximum(np.abs(px - cx) - hw, 0), np.maximum(np.abs(py - cy) - hh, 0))


def _seg_dist(px, py, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = np.clip(((px - a[0]) * dx + (py - a[1]) * dy) / n, 0, 1) if n else 0
    return np.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def _in_poly(px, py, pts):
    inside = np.zeros(px.shape, bool)
    for (xi, yi), (xj, yj) in zip(pts, pts[-1:] + pts[:-1]):
        if yi != yj:
            inside ^= ((yi > py) != (yj > py)) & (px < (xj - xi) * (py - yi) / (yj - yi) + xi)
    return inside


class Router:
    def __init__(self, project, pitch=0.25, clearance=0.2, width=0.3, via=(0.6, 0.3), edge=0.5):
        self.p = project
        self.pitch, self.clr, self.w, self.via_d, self.via_drill, self.edge = pitch, clearance, width, via[0], via[1], edge
        xs = [x for x, _ in project.outline]
        ys = [y for _, y in project.outline]
        self.x0, self.y0 = min(xs), min(ys)
        self.nx = int(round((max(xs) - self.x0) / pitch)) + 1
        self.ny = int(round((max(ys) - self.y0) / pitch)) + 1
        self.gx = self.x0 + np.arange(self.nx)[:, None] * pitch + np.zeros((1, self.ny))
        self.gy = self.y0 + np.arange(self.ny)[None, :] * pitch + np.zeros((self.nx, 1))
        self.halo = {}          # (net, layer) -> cells a track of another net may not use
        self.halo_via = {}      # the same for a via
        self.nopad = {}         # layer -> cells too close to a pad for a via
        self.routed = {}        # net -> {"tracks": [(layer, pts)], "vias": [(x, y)]}
        self.failed = None

    # ------------------------------------------------------------------ obstacles
    def _window(self, x0, y0, x1, y1, m):
        i0 = max(int(math.floor((x0 - m - self.x0) / self.pitch)), 0)
        i1 = min(int(math.ceil((x1 + m - self.x0) / self.pitch)) + 1, self.nx)
        j0 = max(int(math.floor((y0 - m - self.y0) / self.pitch)), 0)
        j1 = min(int(math.ceil((y1 + m - self.y0) / self.pitch)) + 1, self.ny)
        return slice(i0, i1), slice(j0, j1)

    def _mark(self, store, key, kind, shape, thr):
        arr = store.setdefault(key, np.zeros((self.nx, self.ny), bool))
        if kind == "rect":
            cx, cy, hw, hh = shape
            sl = self._window(cx - hw, cy - hh, cx + hw, cy + hh, thr)
            arr[sl] |= _rect_dist(self.gx[sl], self.gy[sl], cx, cy, hw, hh) < thr
        elif kind == "seg":
            a, b = shape
            sl = self._window(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]), thr)
            arr[sl] |= _seg_dist(self.gx[sl], self.gy[sl], a, b) < thr
        else:
            xs = [x for x, _ in shape]
            ys = [y for _, y in shape]
            sl = self._window(min(xs), min(ys), max(xs), max(ys), thr)
            px, py = self.gx[sl], self.gy[sl]
            near = _in_poly(px, py, shape)
            for a, b in zip(shape, shape[1:] + shape[:1]):
                near |= _seg_dist(px, py, a, b) < thr
            arr[sl] |= near

    def _add_pad(self, pad):
        shape = (pad["x"], pad["y"], pad["w"] / 2, pad["h"] / 2)
        for layer in pad["layers"]:
            self._mark(self.halo, (pad["net"], layer), "rect", shape, self.clr + self.w / 2)
            self._mark(self.halo_via, (pad["net"], layer), "rect", shape, self.clr + self.via_d / 2)
            self._mark(self.nopad, layer, "rect", shape, self.via_d / 2 + 0.1)

    def _add_track(self, net, layer, pts, width):
        for a, b in zip(pts, pts[1:]):
            self._mark(self.halo, (net, layer), "seg", (a, b), self.clr + self.w / 2 + width / 2)
            self._mark(self.halo_via, (net, layer), "seg", (a, b), self.clr + self.via_d / 2 + width / 2)

    def _add_via(self, net, x, y, size):
        for layer in LAYERS:
            self._mark(self.halo, (net, layer), "seg", ((x, y), (x, y)), self.clr + self.w / 2 + size / 2)
            self._mark(self.halo_via, (net, layer), "seg", ((x, y), (x, y)), self.clr + self.via_d / 2 + size / 2)
            self._mark(self.nopad, layer, "seg", ((x, y), (x, y)), self.via_d / 2 + size / 2 + 0.1)

    def _add_zone(self, z):
        clr = max(self.clr, z["clearance"])
        self._mark(self.halo, (z["net"], z["layer"]), "poly", z["pts"], clr + self.w / 2)
        self._mark(self.halo_via, (z["net"], z["layer"]), "poly", z["pts"], clr + self.via_d / 2)

    def build(self):
        xs = [x for x, _ in self.p.outline]
        ys = [y for _, y in self.p.outline]
        self.edge_bad, self.edge_bad_via = (
            (self.gx < min(xs) + m) | (self.gx > max(xs) - m) | (self.gy < min(ys) + m) | (self.gy > max(ys) - m)
            for m in (self.edge + self.w / 2, self.edge + self.via_d / 2))
        for pad in self.p.pads():
            if pad["net"]:
                self._add_pad(pad)
        for net, layer, pts, width in self.p.tracks:
            self._add_track(net, layer, pts, width)
        for net, x, y, size, _d in self.p.vias:
            self._add_via(net, x, y, size)
        for z in self.p.zones:
            self._add_zone(z)

    def blocked(self, net, layer, via=False):
        store = self.halo_via if via else self.halo
        out = (self.edge_bad_via if via else self.edge_bad).copy()
        for (n, l), arr in store.items():
            if l == layer and n != net:
                out |= arr
        if via:
            out |= self.nopad.get(layer, False)
        return out

    # ------------------------------------------------------------------ what the net already has
    def _cell(self, p):
        return int(round((p[0] - self.x0) / self.pitch)), int(round((p[1] - self.y0) / self.pitch))

    def _pad_cells(self, pad):
        hw, hh = pad["w"] / 2, pad["h"] / 2
        sl = self._window(pad["x"] - hw, pad["y"] - hh, pad["x"] + hw, pad["y"] + hh, 0.0)
        out = []
        for l in pad["layers"]:
            ii, jj = np.nonzero(_rect_dist(self.gx[sl], self.gy[sl], pad["x"], pad["y"], hw, hh) <= 0)
            cells = [(l, int(i) + sl[0].start, int(j) + sl[1].start) for i, j in zip(ii, jj)]
            out += cells or [(l,) + self._cell((pad["x"], pad["y"]))]
        return out

    @staticmethod
    def _dist_point(kind, shape, p):
        px, py = np.array([p[0]]), np.array([p[1]])
        if kind == "rect":
            return float(_rect_dist(px, py, *shape)[0])
        if kind == "seg":
            return float(_seg_dist(px, py, *shape)[0])
        if _in_poly(px, py, shape)[0]:
            return 0.0
        return min(float(_seg_dist(px, py, a, b)[0]) for a, b in zip(shape, shape[1:] + shape[:1]))

    def groups(self, net):
        """Connected groups of the net's copper, each with the grid cells a path can start from or end on: [{"cells": [...]}].
        Two items are connected when a point of one (centre of a pad or via, end of a track) lies in the copper of the other."""
        pads = [q for q in self.p.pads() if q["net"] == net]
        tracks = [(l, pts, w) for n, l, pts, w in self.p.tracks if n == net]
        vias = [(x, y, s) for n, x, y, s, _d in self.p.vias if n == net]
        zones = [z for z in self.p.zones if z["net"] == net]
        geo = [[(l, "rect", (q["x"], q["y"], q["w"] / 2, q["h"] / 2), 0.0) for l in q["layers"]] for q in pads]
        geo += [[(l, "seg", (a, b), w / 2) for a, b in zip(pts, pts[1:])] for l, pts, w in tracks]
        geo += [[(l, "seg", ((x, y), (x, y)), s / 2) for l in LAYERS] for x, y, s in vias]
        geo += [[(z["layer"], "poly", z["pts"], 0.0)] for z in zones]
        parent = list(range(len(geo)))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def points(g):
            _l, k, s, _m = g
            return [(s[0], s[1])] if k == "rect" else [] if k == "poly" else [s[0], s[1]]

        def touch(g1, g2):
            if g1[0] != g2[0]:
                return False
            if any(self._dist_point(g2[1], g2[2], p) <= g2[3] + 1e-6 for p in points(g1)) or \
                    any(self._dist_point(g1[1], g1[2], p) <= g1[3] + 1e-6 for p in points(g2)):
                return True
            kinds = {g1[1], g2[1]}
            if kinds == {"rect", "poly"}:       # a pad that lies in a zone
                rect, poly = (g1, g2) if g1[1] == "rect" else (g2, g1)
                cx, cy, hw, hh = rect[2]
                return any(_in_poly(np.array([x]), np.array([y]), poly[2])[0] for x in (cx - hw, cx, cx + hw) for y in (cy - hh, cy, cy + hh))
            return False
        for a in range(len(geo)):
            for b in range(a + 1, len(geo)):
                if any(touch(g1, g2) for g1 in geo[a] for g2 in geo[b]):
                    parent[find(a)] = find(b)
        comps = {}
        for k in range(len(geo)):
            comps.setdefault(find(k), []).append(k)
        out = []
        for ids in comps.values():
            cells = []
            for k in ids:
                if k < len(pads):
                    cells += self._pad_cells(pads[k])
                elif k < len(pads) + len(tracks):
                    l, tp, _w = tracks[k - len(pads)]
                    cells += [(l,) + self._cell(q) for q in (tp[0], tp[-1])]
                elif k < len(pads) + len(tracks) + len(vias):
                    x, y, _s = vias[k - len(pads) - len(tracks)]
                    cells += [(l,) + self._cell((x, y)) for l in LAYERS]
                else:
                    z = zones[k - len(pads) - len(tracks) - len(vias)]
                    xs = [x for x, _ in z["pts"]]
                    ys = [y for _, y in z["pts"]]
                    sl = self._window(min(xs), min(ys), max(xs), max(ys), 0.0)
                    ii, jj = np.nonzero(_in_poly(self.gx[sl], self.gy[sl], z["pts"]))
                    keep = (ii % 3 == 0) & (jj % 3 == 0)
                    cells += [(z["layer"], int(i) + sl[0].start, int(j) + sl[1].start) for i, j in zip(ii[keep], jj[keep])]
            if cells:
                out.append({"cells": sorted(set(cells))})
        return sorted(out, key=lambda g: g["cells"][0])

    # ------------------------------------------------------------------ search
    def search(self, net, sources, targets, soft=None):
        """Path from any source cell to any target cell: list of (layer, i, j), or None. `soft`: {(layer, i, j): extra cost}
        for cells of other nets, used to find what a failed net would have to rip up."""
        block = {l: self.blocked(net, l) for l in LAYERS}
        blockv = {l: self.blocked(net, l, True) for l in LAYERS}
        if soft is not None:
            block = {l: np.zeros_like(b) | self.edge_bad for l, b in block.items()}
        tset = set(targets)
        lo_i, hi_i = min(c[1] for c in targets), max(c[1] for c in targets)
        lo_j, hi_j = min(c[2] for c in targets), max(c[2] for c in targets)

        def h(i, j):
            di, dj = max(lo_i - i, 0, i - hi_i), max(lo_j - j, 0, j - hi_j)
            return ORTH * (max(di, dj) - min(di, dj)) + DIAG * min(di, dj)
        heap, best, parent, counter = [], {}, {}, 0
        for c in sources:
            st = (c[0], c[1], c[2], -1)
            best[st] = 0
            heapq.heappush(heap, (h(c[1], c[2]), counter, 0, st))
            counter += 1
        while heap:
            _f, _c, g, st = heapq.heappop(heap)
            if best.get(st, 1 << 60) < g:
                continue
            layer, i, j, d = st
            if (layer, i, j) in tset:
                path = [(layer, i, j)]
                while st in parent:
                    st = parent[st]
                    path.append((st[0], st[1], st[2]))
                return path[::-1]
            for nd in (range(8) if d < 0 else (d, (d + 1) % 8, (d - 1) % 8)):
                di, dj = DIRS[nd]
                ni, nj = i + di, j + dj
                if not (0 <= ni < self.nx and 0 <= nj < self.ny) or block[layer][ni, nj]:
                    continue
                if di and dj and block[layer][ni, j] and block[layer][i, nj]:
                    continue
                cost = (DIAG if di and dj else ORTH) + (BEND if d >= 0 and nd != d else 0)
                if soft is not None:
                    cost += soft.get((layer, ni, nj), 0)
                ns, ng = (layer, ni, nj, nd), g + cost
                if ng < best.get(ns, 1 << 60):
                    best[ns], parent[ns] = ng, st
                    counter += 1
                    heapq.heappush(heap, (ng + h(ni, nj), counter, ng, ns))
            other = LAYERS[1 - LAYERS.index(layer)]
            ns, ng = (other, i, j, -1), g + VIA
            if not blockv[layer][i, j] and not blockv[other][i, j] and not block[other][i, j] and ng < best.get(ns, 1 << 60):
                best[ns], parent[ns] = ng, st
                counter += 1
                heapq.heappush(heap, (ng + h(i, j), counter, ng, ns))
        return None

    # ------------------------------------------------------------------ commit
    def commit(self, net, path):
        """Turn a path into tracks and vias, register their obstacles, return what was added."""
        tracks, vias = [], []
        pts = [(self.x0 + i * self.pitch, self.y0 + j * self.pitch) for _l, i, j in path]
        run_layer, run = path[0][0], [pts[0]]
        for k in range(1, len(path)):
            if path[k][0] != path[k - 1][0]:
                tracks.append((run_layer, run))
                vias.append(pts[k])
                run_layer, run = path[k][0], [pts[k]]
            else:
                run.append(pts[k])
        tracks.append((run_layer, run))
        tracks = [(l, self._simplify(self._snap(net, l, r))) for l, r in tracks if len(r) > 1]
        for l, r in tracks:
            self._add_track(net, l, r, self.w)
        for x, y in vias:
            self._add_via(net, x, y, self.via_d)
        return tracks, vias

    def _snap(self, net, layer, run):
        """The ends of a run that sit on a pad of the net move to the exact centre of that pad."""
        run = list(run)
        for k in (0, -1):
            x, y = run[k]
            for pad in self.p.pads():
                if pad["net"] == net and layer in pad["layers"] and abs(x - pad["x"]) <= pad["w"] / 2 and abs(y - pad["y"]) <= pad["h"] / 2:
                    run[k] = (pad["x"], pad["y"])
                    break
        return run

    @staticmethod
    def _simplify(pts):
        out = [pts[0]]
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            if abs((b[0] - out[-1][0]) * (c[1] - b[1]) - (b[1] - out[-1][1]) * (c[0] - b[0])) > 1e-9:
                out.append(b)
        return out + [pts[-1]]

    def rip(self, net):
        """Remove the copper the router put on a net and rebuild every obstacle without it."""
        r = self.routed.pop(net, None)
        if not r:
            return
        for l, pts in r["tracks"]:
            self.p.tracks.remove((net, l, pts, self.w))
        for x, y in r["vias"]:
            self.p.vias.remove((net, x, y, self.via_d, self.via_drill))
        self.halo.clear()
        self.halo_via.clear()
        self.nopad.clear()
        self.build()

    def route_net(self, net, soft=False):
        """Connect every group of the net. Returns True when done, False when there is no path; with `soft` it returns the set
        of nets the first missing connection would have to cross."""
        while True:
            groups = self.groups(net)
            if len(groups) <= 1:
                return set() if soft else True
            a = groups[0]
            ca = a["cells"][::max(len(a["cells"]) // 60, 1)]

            def gap(g):
                cb = g["cells"][::max(len(g["cells"]) // 60, 1)]
                return min(abs(c1[1] - c2[1]) + abs(c1[2] - c2[2]) for c1 in ca for c2 in cb)
            b = min(groups[1:], key=gap)
            if soft:
                cost = {(l, int(i), int(j)): 60 for (n, l), arr in self.halo.items() if n != net for i, j in zip(*np.nonzero(arr))}
                path = self.search(net, a["cells"], b["cells"], soft=cost)
            else:
                path = self.search(net, a["cells"], b["cells"])
            if path is None:
                self.failed = [a["cells"][0], b["cells"][0]]
                return None if soft else False
            if soft:
                return {n for c in path for (n, l), arr in self.halo.items() if n != net and l == c[0] and arr[c[1], c[2]]}
            tracks, vias = self.commit(net, path)
            r = self.routed.setdefault(net, {"tracks": [], "vias": []})
            for l, pts in tracks:
                pts = [(round(x, 6), round(y, 6)) for x, y in pts]
                r["tracks"].append((l, pts))
                self.p.tracks.append((net, l, pts, self.w))
            for x, y in vias:
                r["vias"].append((round(x, 6), round(y, 6)))
                self.p.vias.append((net, round(x, 6), round(y, 6), self.via_d, self.via_drill))


def route(project, attempts=20):
    """Route every net of the project that is still open. Raises RoutingError when one cannot be done."""
    r = Router(project)
    r.build()
    pads = project.pads()
    names = sorted({p["net"] for p in pads if p["net"] and not p["net"].startswith("unconnected-")})

    def span(n):
        xs = [p["x"] for p in pads if p["net"] == n]
        ys = [p["y"] for p in pads if p["net"] == n]
        return (max(xs) - min(xs)) * (max(ys) - min(ys)), (max(xs) - min(xs)) + (max(ys) - min(ys)), n
    queue, tries = sorted(names, key=span), {}
    while queue:
        net = queue.pop(0)
        if r.route_net(net):
            continue
        tries[net] = tries.get(net, 0) + 1
        if tries[net] > attempts:
            raise RoutingError(f"{project.name}: net {net} cannot be routed after {attempts} attempts")
        crossed = r.route_net(net, soft=True)
        victims = sorted(n for n in crossed or () if n in r.routed)
        if not victims:
            raise RoutingError(f"{project.name}: net {net} is blocked by copper that is not the router's, between {r.failed}")
        for v in victims:
            r.rip(v)
        if not r.route_net(net):
            raise RoutingError(f"{project.name}: net {net} cannot be routed even after ripping up {victims}")
        queue = victims + queue
    return r
