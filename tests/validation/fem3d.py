"""The `heat` board as a 3D finite element model (scikit-fem, linear bricks): an independent answer for the thermal solver, which
lumps every copper layer into a sheet. Same materials and the same fixed coefficient on both faces; nothing of Cuprum's solver."""
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
import skfem as fem
from skfem.helpers import dot, grad


def rises(dims, points, k_cu, k_fr4, t_cu_m, gap_m, h, step_mm=1.0, layers=4):
    """{(x, y): (rise on the top, rise on the bottom)} in K, for heat_dims() and points in mm."""
    mm = 1e-3
    side, centre = dims["board"] * mm, dims["board"] / 2 * mm
    xy = np.linspace(0, side, int(round(dims["board"] / step_mm)) + 1)
    z = np.r_[0, t_cu_m + np.linspace(0, gap_m, layers + 1), 2 * t_cu_m + gap_m]
    mesh, brick = fem.MeshHex.init_tensor(xy, xy, z), fem.ElementHex1()
    cx, cy, cz = mesh.p[:, mesh.t].mean(axis=1)
    within = lambda half: (abs(cx - centre) < half * mm) & (abs(cy - centre) < half * mm)
    copper = ((cz < t_cu_m) & within(dims["pour"] / 2)) | ((cz > t_cu_m + gap_m) & within(dims["board"] / 2 - 0.5))

    conduction = fem.BilinearForm(lambda u, v, w: dot(grad(u), grad(v)))
    surface = fem.BilinearForm(lambda u, v, w: u * v)
    load = fem.LinearForm(lambda v, w: 1.0 * v)
    A = sum(k * conduction.assemble(fem.Basis(mesh, brick, elements=np.nonzero(sel)[0])) for k, sel in ((k_cu, copper), (k_fr4, ~copper)))
    for face in (0.0, z[-1]):
        A = A + h * surface.assemble(fem.FacetBasis(mesh, brick, facets=mesh.facets_satisfying(lambda x: abs(x[2] - face) < 1e-9)))
    half = dims["pad"] / 2 * mm
    pad = mesh.facets_satisfying(lambda x: (abs(x[2]) < 1e-9) & (abs(x[0] - centre) < half) & (abs(x[1] - centre) < half))
    b = dims["watts"] / (2 * half) ** 2 * load.assemble(fem.FacetBasis(mesh, brick, facets=pad))
    T, info = spl.cg(A, b, M=sp.diags(1 / A.diagonal()), maxiter=20000, atol=1e-9 * np.linalg.norm(b))
    if info:
        raise RuntimeError("the 3D model did not converge")
    at = lambda x, y, zz: float(T[np.argmin(abs(mesh.p[0] - x * mm) + abs(mesh.p[1] - y * mm) + abs(mesh.p[2] - zz))])
    return {(x, y): (at(x, y, 0.0), at(x, y, z[-1])) for x, y in points}
