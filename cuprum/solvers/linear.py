"""Sparse symmetric positive definite solve shared by the DC and thermal solvers: direct, or conjugate gradients
preconditioned with algebraic multigrid for large systems."""
import inspect

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl

MAXITER = 500           # multigrid needs some tens
# SciPy 1.12 renamed `tol` of cg to `rtol`; in older ones atol=0 keeps the tolerance relative to the right-hand side
_NEW_CG = "rtol" in inspect.signature(spl.cg).parameters


REBUILD = 2.0           # a reused preconditioner that needs this many times its first iterations is built again


class Reuse:
    """The multigrid of an earlier system, for later ones that differ little from it (the steps of a Newton iteration). It
    is kept in single precision, half the memory: it only steers the conjugate gradients, which work in double and go on to
    the same tolerance. A system too ill-conditioned for single precision turns it to double for good."""

    def __init__(self):
        self.shape, self.M, self.first = None, None, 0
        self.dtype = np.float32


def solve_spd(A, b, cg_threshold, rtol, stop=None, reuse: Reuse = None, x0=None):
    """x of A x = b; by conjugate gradients above `cg_threshold` unknowns. Raises ValueError if they do not converge.
    `stop()` (it raises to abort the run) is called before a direct solve and at every conjugate gradient iteration.
    With `reuse` the preconditioner is kept for the next call; `x0` is a first guess."""
    if stop:
        stop()
    if A.shape[0] <= cg_threshold:
        # SymmetricMode keeps the pivots on the diagonal, safe for these matrices: 5 times faster than spsolve, which cannot ask for it
        return spl.splu(A.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True}).solve(b)
    tolerance = {"rtol": rtol} if _NEW_CG else {"tol": rtol, "atol": 0.0}
    kept = reuse is not None and reuse.shape == A.shape
    count = [0]

    def step(_xk):
        count[0] += 1
        if stop:
            stop()

    try:
        M = reuse.M if kept else _multigrid(A, reuse.dtype if reuse else None)
        x, info = spl.cg(A, b, x0=x0, maxiter=MAXITER, M=M, callback=step, **tolerance)
    except ValueError:                  # in single precision an ill-conditioned hierarchy can fill up with infs and NaNs
        if reuse is None or reuse.dtype is None:
            raise
        x, info = None, 1
    if info and kept:                   # the system moved too far from the one the preconditioner was made for
        reuse.shape = reuse.M = M = None
        return solve_spd(A, b, cg_threshold, rtol, stop, reuse, x0)
    if info and reuse is not None and reuse.dtype is not None:
        reuse.dtype = None
        return solve_spd(A, b, cg_threshold, rtol, stop, reuse, x0)
    if info:
        raise ValueError(f"the solver did not converge on {A.shape[0]} unknowns in {MAXITER} iterations; "
                         "use a coarser grid")
    if reuse is not None:
        if not kept:
            reuse.shape, reuse.M, reuse.first = A.shape, M, count[0]
        elif count[0] > REBUILD * max(reuse.first, 1):
            reuse.shape = reuse.M = None
    return x


def _multigrid(A, dtype=None):
    """Copper conducts a thousand times more than FR4: with a diagonal preconditioner the iterations grow with the board until they
    do not end; with this one they stay about the same."""
    import pyamg            # slow to import, and only large boards need it
    A = sp.csr_matrix(A)
    if max(A.nnz, A.shape[0]) < 2 ** 31:            # pyamg wants 32-bit indices
        A = sp.csr_matrix((A.data, A.indices.astype(np.int32), A.indptr.astype(np.int32)), shape=A.shape)
    if dtype is None:
        return pyamg.ruge_stuben_solver(A).aspreconditioner()
    M = pyamg.ruge_stuben_solver(A.astype(dtype)).aspreconditioner()
    return spl.LinearOperator(A.shape, lambda v: M.matvec(v.astype(dtype)).astype(A.dtype), dtype=A.dtype)
