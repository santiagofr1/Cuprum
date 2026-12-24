"""The `heat` board as a 3D finite element model (scikit-fem, linear bricks): an independent answer for the thermal solver, which
lumps every copper layer into a sheet. Same materials and the same fixed coefficient on both faces; nothing of Cuprum's solver."""
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
import skfem as fem


SIGMA = 5.670374419e-8


def still_air(factor, ambient, side_m, emissivity=0.9):
    """h(rise, top) in W/m2K of a square board of side `side_m` flat in still air: the simplified laminar correlation of air,
    1.32 (dT/L)^0.25 up and half of it down with L = area / perimeter, times `factor`, plus grey body radiation. The same law
    Cuprum declares, written here again so that the model shares no code with it."""
    ta = ambient + 273.15

    def h(rise, top):
        ts = ta + rise
        conv = factor * 1.32 * (np.maximum(rise, 0.5) / (side_m / 4)) ** 0.25 * (1.0 if top else 0.5)
        return conv + emissivity * SIGMA * (ts ** 2 + ta ** 2) * (ts + ta)
    return h


def rises(dims, points, k_cu, k_fr4_xy, k_fr4_z, t_cu_m, gap_m, h, step_mm=1.0, layers=4):
    """{(x, y): (rise on the top, rise on the bottom)} in K, for heat_dims() and points in mm. `h` is the coefficient of both
    faces, or a function h(rise, top) of the local rise, solved by successive substitution."""
    mm = 1e-3
    side, centre = dims["board"] * mm, dims["board"] / 2 * mm
    xy = np.linspace(0, side, int(round(dims["board"] / step_mm)) + 1)
    z = np.r_[0, t_cu_m + np.linspace(0, gap_m, layers + 1), 2 * t_cu_m + gap_m]
    mesh, brick = fem.MeshHex.init_tensor(xy, xy, z), fem.ElementHex1()
    cx, cy, cz = mesh.p[:, mesh.t].mean(axis=1)
    within = lambda half: (abs(cx - centre) < half * mm) & (abs(cy - centre) < half * mm)
    copper = ((cz < t_cu_m) & within(dims["pour"] / 2)) | ((cz > t_cu_m + gap_m) & within(dims["board"] / 2 - 0.5))

    def conduction(kxy, kz):
        return fem.BilinearForm(lambda u, v, w: kxy * (u.grad[0] * v.grad[0] + u.grad[1] * v.grad[1]) + kz * u.grad[2] * v.grad[2])
    surface = fem.BilinearForm(lambda u, v, w: u * v)
    load = fem.LinearForm(lambda v, w: 1.0 * v)
    A = sum(conduction(*k).assemble(fem.Basis(mesh, brick, elements=np.nonzero(sel)[0]))
            for k, sel in (((k_cu, k_cu), copper), ((k_fr4_xy, k_fr4_z), ~copper)))
    faces = [fem.FacetBasis(mesh, brick, facets=mesh.facets_satisfying(lambda x, f=f: abs(x[2] - f) < 1e-9)) for f in (0.0, z[-1])]
    half = dims["pad"] / 2 * mm
    pad = mesh.facets_satisfying(lambda x: (abs(x[2]) < 1e-9) & (abs(x[0] - centre) < half) & (abs(x[1] - centre) < half))
    b = dims["watts"] / (2 * half) ** 2 * load.assemble(fem.FacetBasis(mesh, brick, facets=pad))
    film = fem.BilinearForm(lambda u, v, w: w.h * u * v)
    T = np.full(mesh.p.shape[1], 10.0)
    for _ in range(100):
        K = A
        for basis, top in zip(faces, (True, False)):         # z = 0 is the top face, where the pad is
            K = K + (film.assemble(basis, h=h(np.asarray(basis.interpolate(T)), top)) if callable(h) else h * surface.assemble(basis))
        new, info = spl.cg(K, b, x0=T, M=sp.diags(1 / K.diagonal()), maxiter=20000, atol=1e-9 * np.linalg.norm(b))
        if info:
            raise RuntimeError("the 3D model did not converge")
        moved, T = np.abs(new - T).max(), new
        if not callable(h) or moved < 0.01:
            break
    else:
        raise RuntimeError("the 3D model did not converge")
    at = lambda x, y, zz: float(T[np.argmin(abs(mesh.p[0] - x * mm) + abs(mesh.p[1] - y * mm) + abs(mesh.p[2] - zz))])
    return {(x, y): (at(x, y, 0.0), at(x, y, z[-1])) for x, y in points}
