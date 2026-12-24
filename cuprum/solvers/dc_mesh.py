"""The DC solution of dc.py on a triangular mesh (mesh.py) instead of the grid: linear finite elements, the same holes and injections.

The network is solved on the mesh; the potential and the current density are then read at the cells of the grid, which is what the maps,
the cross sections and the thermal solve use."""
import math

import numpy as np
import scipy.sparse as sp
import shapely
from scipy.sparse.csgraph import connected_components

from . import dc
from .linear import solve_spd
from .mesh import triangulate
from .sections import exact_sections

EDGE_STEPS = 1.5                        # length of the triangles at the edges of the copper, in steps of the grid
RING = 8                                # points around a hole that join the layers


def _circle(x, y, r):
    a = np.arange(RING) * 2 * math.pi / RING
    return np.stack([x + r * np.cos(a), y + r * np.sin(a)], axis=1)


def _area_points(area):
    """Points that give the mesh the shape of the area where a current enters: its outline and a lattice inside."""
    x0, y0, x1, y1 = area.bounds
    s = max(min(x1 - x0, y1 - y0) / 6, 0.03)
    edge = shapely.get_coordinates(area.segmentize(s).boundary)
    xs, ys = np.meshgrid(np.arange(x0 + s / 2, x1, s), np.arange(y0 + s / 2, y1, s))
    inside = np.stack([xs.ravel(), ys.ravel()], axis=1)
    return np.concatenate([edge, inside[shapely.contains_xy(area.buffer(-s / 3), *inside.T)]])


def _entries(stack, geoms, inj):
    """[(layer, area of the copper)] where an injection enters."""
    if inj.pads:
        found = [(n, shapely.union_all([p.shapes[n] for p in inj.pads if n in p.shapes])) for n in stack.names]
    elif inj.point and inj.point[2] in geoms:
        found = [(inj.point[2], shapely.Point(inj.point[:2]).buffer(dc.POINT_RADIUS_MM, 8))]
    else:
        return []
    areas = [(n, a.intersection(geoms[n])) for n, a in found if not a.is_empty]
    return [(n, a) for n, a in areas if a.area > 1e-6]


def _hole_rings(stack, geoms, holes):
    """[(hole, k of the upper layer, points (RING, 2))]: where the barrel of each hole joins each pair of layers, with copper in both."""
    out = []
    for i, b in enumerate(holes):
        ring = _circle(b["x"], b["y"], b["drill"] / 2)
        for k in range(b["span"][0], b["span"][-1]):
            both = np.all([shapely.contains_xy(geoms[stack.names[m]], *ring.T) for m in (k, k + 1)], axis=0)
            if both.any():
                out.append((i, k, ring[both]))
    return out


def solve(board, net, injections, stack, step, grid, mask, geoms, temperature=None, say=None, stop=None):
    """DCResult; takes what dc.solve has worked out already. `grid` and `mask` are the cells the result is read at."""
    names = [n for n in stack.names if not geoms[n].is_empty]
    for n in names:
        shapely.prepare(geoms[n])
    holes = dc.bridges(board, net, stack)
    joints = _hole_rings(stack, geoms, holes)
    entries = [_entries(stack, geoms, inj) for inj in injections]
    # the points each layer must have
    wanted = {n: [] for n in names}
    for _i, k, ring in joints:
        for m in (k, k + 1):
            wanted[stack.names[m]].append(ring)
    for name, area in (e for found in entries for e in found):
        wanted[name].append(_area_points(area))
    meshes, start, at, n = {}, {}, {}, 0
    for name in names:
        meshes[name], numbers = triangulate(geoms[name], grid, mask[name], EDGE_STEPS * grid.step, np.concatenate([np.zeros((0, 2)), *wanted[name]]), stop)
        start[name] = n
        at[name] = iter(np.split(numbers + n, np.cumsum([len(w) for w in wanted[name]])[:-1]) if wanted[name] else [])
        n += len(meshes[name].xy)
    say(f"{net}: {n} nodes in triangles")

    # sheet conductance of each triangle, and the network
    rows, cols, vals, gs, own = [], [], [], {}, np.zeros(n)
    for name, m in meshes.items():
        t = stack.copper_um[name] * 1e-6
        if temperature is None:
            rho = dc.RHO_CU
        else:
            T = temperature[name] if isinstance(temperature, dict) else float(temperature)
            if not np.isscalar(T):
                c = m.xy[m.tri].mean(axis=1)
                T = T[np.clip(np.rint((c[:, 1] - grid.y0) / grid.step).astype(int), 0, grid.ny - 1),
                      np.clip(np.rint((c[:, 0] - grid.x0) / grid.step).astype(int), 0, grid.nx - 1)]
            rho = dc.rho_at(T)
        gs[name] = np.broadcast_to(t / (rho * stack.rho_factor), len(m.tri))
        k = np.einsum("mid,mjd->mij", m.grad, m.grad) * (gs[name] * m.area)[:, None, None]
        node = m.tri + start[name]
        rows.append(np.repeat(node, 3, axis=1).ravel()); cols.append(np.tile(node, 3).ravel()); vals.append(k.ravel())
        np.add.at(own, node.ravel(), np.repeat(m.area / 3, 3))
    barrels = []                                                # (hole, k, upper points, lower points, conductance of each pair)
    for i, k, ring in joints:
        a, b = next(at[stack.names[k]]), next(at[stack.names[k + 1]])
        rho = dc.barrel_rho(temperature, stack.names, k, grid, holes[i]["x"], holes[i]["y"])
        whole = math.pi * holes[i]["drill"] * (dc.PLATING_UM * 1e-3) / (rho * stack.rho_factor * 1e3 * stack.gaps_mm[k])
        g = np.full(len(a), whole / len(a))
        barrels.append((i, k, a, b, g))
        rows += [a, b, a, b]; cols += [a, b, b, a]; vals += [g, g, -g, -g]
    L = sp.coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)).tocsr()

    # injections: the triangles inside the area, and how much of it belongs to each of their points
    shares = []
    for found in entries:
        share = np.zeros(n)
        for name, area in found:
            m = meshes[name]
            shapely.prepare(area)
            under = shapely.contains_xy(area, *m.xy[m.tri].mean(axis=1).T)
            np.add.at(share, (m.tri[under] + start[name]).ravel(), np.repeat(m.area[under] / 3, 3))
        shares.append(share)
    nodes = [np.flatnonzero(s) for s in shares]
    if not injections or not len(nodes[0]):
        raise ValueError(f"{injections[0].label if injections else 'the reference'} does not touch copper of {net}")
    _, comp = connected_components(L, directed=False)
    live = (comp == comp[nodes[0][0]]) & (own > 0)
    current, kept, errors = np.zeros(n), [], []
    for inj, ids, share in zip(injections, nodes, shares):
        ids = ids[live[ids]]
        if len(ids):
            current[ids] += inj.amps * share[ids] / share[ids].sum()
            kept.append((inj, ids, share[ids]))
        else:
            errors.append(f"{inj.label} is not connected to {injections[0].label} through net {net}")
    free = live.copy()
    free[nodes[0]] = False
    unknown = np.flatnonzero(free)
    say(f"{net}: solving {len(unknown)} unknowns")
    v = np.where(live, 0.0, np.nan)
    if len(unknown):
        v[unknown] = solve_spd(L[unknown][:, unknown], current[unknown], dc.CG_THRESHOLD, rtol=1e-9, stop=stop)

    # read at the cells
    res = dc.DCResult(net, grid, stack, grid.step, step, mask, {}, {}, errors=errors)
    loss = 0.0
    for name in stack.names:
        V, Jx, Jy = np.full(mask[name].shape, np.nan), np.zeros(mask[name].shape, np.float32), np.zeros(mask[name].shape, np.float32)
        g_cell = stack.copper_um[name] * 1e-6 / (dc.RHO_CU * stack.rho_factor)
        here = 0.0
        if name in meshes:
            m, s = meshes[name], start[name]
            part = v[s:s + len(m.xy)]
            slope = m.gradient(part)
            j = -slope * gs[name][:, None]                       # A/mm
            here = float(np.nansum((j ** 2).sum(axis=1) / gs[name] * m.area))
            ii, jj = np.nonzero(mask[name])
            xy = np.stack([grid.x0 + jj * grid.step, grid.y0 + ii * grid.step], axis=1)
            t = m.at(xy)
            corner = m.tri[t]
            # a cell that only touches the copper reads the edge of the triangle next to it
            share = np.clip(1 / 3 + np.einsum("cd,ckd->ck", xy - m.xy[corner].mean(axis=1), m.grad[t]), 0, 1)
            share /= share.sum(axis=1, keepdims=True)
            V[ii, jj] = (part[corner] * share).sum(axis=1)
            Jx[ii, jj], Jy[ii, jj] = (m.smooth(np.nan_to_num(j))[corner] * share[..., None]).sum(axis=1).T
            if temperature is not None:
                g_cell = np.full(mask[name].shape, np.nan)
                g_cell[ii, jj] = gs[name][t]
            if temperature is None:
                if stop:
                    stop()
                res.exact[name] = exact_sections(geoms[name], m, j, np.isfinite(V), Jx, Jy, grid)
        res.V[name], res.gs[name], res.flow[name], res.sheet_loss_w[name] = V, g_cell, (Jx, Jy), here
        loss += here
    res.derive()
    per, heat = {}, {}
    for i, k, a, b, g in barrels:
        if live[a[0]] and live[b[0]]:
            dv = v[a] - v[b]
            per.setdefault(i, {})[k] = float((g * dv).sum())
            heat.setdefault(i, {})[k] = float((g * dv * dv).sum())
            res.via_loss_w += heat[i][k]
    res.add_vias(holes, per, heat)
    res.loss_w = loss + res.via_loss_w
    for inj, ids, share in kept:
        res.drops.append(dict(label=inj.label, amps=inj.amps, mv=float(np.average(v[ids], weights=share)) * 1000, ref=inj is injections[0]))
    return res
