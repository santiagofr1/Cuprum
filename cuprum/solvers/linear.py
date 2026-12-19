"""Sparse symmetric positive definite solve shared by the DC and thermal solvers: direct, or conjugate gradients
preconditioned with algebraic multigrid for large systems."""
import inspect

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl

MAXITER = 500           # multigrid needs some tens
# SciPy 1.12 renamed `tol` of cg to `rtol`; in older ones atol=0 keeps the tolerance relative to the right-hand side
_NEW_CG = "rtol" in inspect.signature(spl.cg).parameters


def solve_spd(A, b, cg_threshold, rtol, stop=None):
    """x of A x = b; by conjugate gradients above `cg_threshold` unknowns. Raises ValueError if they do not converge.
    `stop()` (it raises to abort the run) is called before a direct solve and at every conjugate gradient iteration."""
    if stop:
        stop()
    if A.shape[0] <= cg_threshold:
        # SymmetricMode keeps the pivots on the diagonal, safe for these matrices: 5 times faster than spsolve, which cannot ask for it
        return spl.splu(A.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True}).solve(b)
    tolerance = {"rtol": rtol} if _NEW_CG else {"tol": rtol, "atol": 0.0}
    x, info = spl.cg(A, b, maxiter=MAXITER, M=_multigrid(A), callback=(lambda _xk: stop()) if stop else None, **tolerance)
    if info:
        raise ValueError(f"the solver did not converge on {A.shape[0]} unknowns in {MAXITER} iterations; "
                         "use a coarser grid")
    return x


def _multigrid(A):
    """Copper conducts a thousand times more than FR4: with a diagonal preconditioner the iterations grow with the board until they
    do not end; with this one they stay about the same."""
    import pyamg            # slow to import, and only large boards need it
    A = sp.csr_matrix(A)
    if max(A.nnz, A.shape[0]) < 2 ** 31:            # pyamg wants 32-bit indices
        A = sp.csr_matrix((A.data, A.indices.astype(np.int32), A.indptr.astype(np.int32)), shape=A.shape)
    return pyamg.ruge_stuben_solver(A).aspreconditioner()
