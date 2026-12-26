"""How far Cuprum is from closed formulas, from other tools and from published boards (reference_boards.py).

    .venv/bin/python tests/validation/accuracy.py            # prints the table
    .venv/bin/python tests/validation/accuracy.py --write    # and writes docs/ACCURACY.md
    .venv/bin/python tests/validation/accuracy.py --irdrop   # runs kicad-irdrop again (2.8 GB) and stores what it gives

tests/test_validation.py runs the same rows and fails when one leaves its tolerance.
"""
import argparse
import hashlib
import inspect
import json
import math
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
for folder in (REPO, HERE.parent, HERE.parent / "boards", HERE):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import numpy as np  # noqa: E402

from boardgen import cases as C  # noqa: E402
from boards_common import copy_board, load_env  # noqa: E402

DC_TOL = 3.0                        # %
TRACK_TOL = 1.0
THERMAL_TOL = 5.0                   # % against formulas
FEM_TOL_K = 1.0                     # K against the 3D model, on a rise of 28 K
CORRELATION_TOL = 10.0              # % against plate correlations, which scatter about that much against experiments


@dataclass
class Row:
    check: str
    case: str
    against: str
    unit: str
    reference: float
    cuprum: float
    tolerance: float
    absolute: bool = False          # tolerance in `unit` instead of %
    known: bool = False             # outside its tolerance and reported as such: a bias of the model or of the reference

    @property
    def error(self):
        d = self.cuprum - self.reference
        return d if self.absolute else 100 * d / self.reference

    @property
    def ok(self):
        return abs(self.error) <= self.tolerance

    @property
    def error_unit(self):
        return self.unit if self.absolute else "%"


def _env(tmp, name, toml=None):
    return load_env(copy_board(Path(tmp), name, toml))[2]


def dc_formulas(tmp):
    """Copper strip and square plane: R = rho L / (w t)."""
    for name, expected in (("strip", C.strip_expected()), ("plane", C.plane_expected())):
        ctx = _env(tmp, name)
        yield Row("DC drop", f"`{name}`", "R = ρL/(wt)", "mV", expected["drop_mv"], abs(ctx.dc(ctx.cases()[0]).drops[1]["mv"]), DC_TOL)


TRACKS = [(angle, width) for angle in (0, 30, 45) for width in (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.6, 1.0)]


def track(angle, width, triangles, length=30.0):
    """(drop mV, the same by hand, DCResult, (x, y) of its middle) of a straight 35 um track with 1 A between full width pads at its ends."""
    from shapely import union_all
    from shapely.affinity import rotate
    from shapely.geometry import box

    from cuprum.solvers import dc
    turn = lambda g: rotate(g, angle, origin=(0, 0))
    ends = [turn(box(-width, -width / 2, 0, width / 2)), turn(box(length, -width / 2, length + width, width / 2))]
    copper = union_all([turn(box(0, -width / 2, length, width / 2)), *ends])
    pads = [SimpleNamespace(shapes={"F.Cu": g}, x=g.centroid.x, y=g.centroid.y) for g in ends]
    board = SimpleNamespace(vias=(), pads=lambda: [], copper=lambda net, layer: copper)
    res = dc.solve(board, "N", [dc.Injection("in", 1.0, pads[:1]), dc.Injection("out", -1.0, pads[1:])], dc.Stack(["F.Cu"], {"F.Cu": 35.0}, []),
                   triangles=triangles)
    if len(res.drops) < 2:
        raise ValueError("; ".join(res.errors))
    middle = turn(box(length / 2 - 0.01, -0.01, length / 2 + 0.01, 0.01)).centroid
    # the second pad takes its current evenly: on average it crosses a third of the pad
    return abs(res.drops[1]["mv"]), dc.RHO_CU * (length + width / 3) / (width * 35e-6) * 1e3, res, (middle.x, middle.y)


def dc_tracks(_tmp):
    """Straight tracks from 0.1 to 1 mm wide, at 0, 30 and 45 degrees."""
    for angle in (0, 30, 45):
        worst = max((track(a, w, True) + (w,) for a, w in TRACKS if a == angle), key=lambda r: abs(r[0] / r[1] - 1))
        yield Row("DC drop", f"track at {angle}°, 0.1 to 1 mm wide, the worst: {worst[-1]:g} mm", "R = ρL/(wt)", "mV", worst[1], worst[0], TRACK_TOL)


def _reference_board(folder, ends):
    """The board of `folder` for kicad-irdrop, which reads it with pcbnew. It joins the layers only at vias: give it one in every
    plated hole of the other parts, which also conduct. Not in the `ends` of the cases: there it already feeds the pad on every layer."""
    from pcbnew_reference import pcbnew
    board = pcbnew.LoadBoard(str(next(folder.glob("*.kicad_pcb"))))
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    for pad in [p for fp in board.GetFootprints() if fp.GetReference() not in ends for p in fp.Pads()
                if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and p.GetNetCode() > 0]:
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(pad.GetPosition())
        via.SetNetCode(pad.GetNetCode())
        via.SetDrill(pad.GetDrillSize().x)
        via.SetWidth(min(pad.GetSize().x, pad.GetSize().y))
        board.Add(via)
    return board


def _lean_spsolve(A, b):
    """spsolve of a symmetric positive definite matrix, which kicad-irdrop's is, by conjugate gradients with multigrid to a
    residual of 1e-12: the same solution as the direct solve to nine figures, without the factors, which take over 2 GB in
    its GND plane."""
    import pyamg
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl
    A = sp.csr_matrix(A)
    A = sp.csr_matrix((A.data, A.indices.astype(np.int32), A.indptr.astype(np.int32)), shape=A.shape)
    M = pyamg.ruge_stuben_solver(A).aspreconditioner()
    x, info = spl.cg(A, b, M=M, maxiter=500, **{"rtol" if "rtol" in inspect.signature(spl.cg).parameters else "tol": 1e-12})
    if info:
        raise RuntimeError("the matrix of kicad-irdrop did not converge")
    return x


# net, source, loads, amps and the grid of kicad-irdrop (mm)
IRDROP_RAILS = (("/V_Load", "J1", ("Q1", "Q2"), 14.5, 0.1), ("/SP1", "Q1", ("R5",), 7.25, 0.05),
                ("/SP2", "Q2", ("R41",), 7.25, 0.05), ("GND", "J1", ("R5", "R41"), 14.5, 0.07))
IRDROP_STORED = HERE / "references" / "irdrop.json"


def _irdrop_inputs(ctx):
    """What the stored reference was computed from: it no longer holds when any of this changes."""
    from cuprum.solvers import dc
    board = next(ctx.project.dir.glob("*.kicad_pcb")).read_bytes().replace(b"\r\n", b"\n")
    return {"board_sha256": hashlib.sha256(board).hexdigest(), "rails": [[net, source, list(loads), amps, grid] for net, source, loads, amps, grid in IRDROP_RAILS],
            "resistivity_ohm_m": dc.RHO_CU, "plating_um": dc.PLATING_UM, "copper_um": dict(ctx.stack.copper_um),
            "gaps_mm": list(ctx.stack.gaps_mm)}


def irdrop_reference(tmp):
    """Run kicad-irdrop on the power nets of Load, with Cuprum's resistivity and via plating: {net: (worst pad, mV)}. It takes
    pcbnew, a minute and 2.8 GB (the GND plane has 2.7 million unknowns, and it builds its matrix in Python lists), so what
    it gives is kept in IRDROP_STORED; `accuracy.py --irdrop` writes it again."""
    import pcbnew_reference  # noqa: F401  (it finds pcbnew for kicad-irdrop)
    from kicad_irdrop import solver, stackup

    from cuprum.solvers import dc
    from phase5_common import TOML5
    ctx = _env(tmp, "Load", TOML5)
    inputs = _irdrop_inputs(ctx)                # before pcbnew opens the board
    board = _reference_board(ctx.project.dir, ("J1", "Q1", "Q2", "R5", "R41"))
    solver.RHO = dc.RHO_CU * 1e3
    solver.SIGMA = 1 / solver.RHO
    solver.spl = SimpleNamespace(spsolve=_lean_spsolve)
    cu = [stackup.Layer(n, "copper", ctx.stack.copper_um[n] * 1e-3) for n in ctx.stack.names]
    stack = stackup.Stackup([cu[0], stackup.Layer("core", "core", ctx.stack.gaps_mm[0]), cu[1]])
    drops = {}
    for net, source, loads, amps, grid in IRDROP_RAILS:
        ref = solver.solve(board, stack, solver.Rail(net, source, amps, list(loads)), grid=grid, plating=dc.PLATING_UM * 1e-3)
        drops[net] = {"pad": ref.worst_pad, "mv": ref.worst_mv}
    return {"inputs": inputs, "drops": drops}


def dc_irdrop(tmp):
    """The power nets of Load against what kicad-irdrop gave for them (irdrop_reference)."""
    from phase5_common import TOML5
    ctx = _env(tmp, "Load", TOML5)
    stored = json.loads(IRDROP_STORED.read_text())
    if stored["inputs"] != _irdrop_inputs(ctx):
        raise ValueError(f"{IRDROP_STORED.name} is of another board or other inputs: run tests/validation/accuracy.py --irdrop")
    for net, *_ in IRDROP_RAILS:
        ref = stored["drops"][net]
        res = ctx.dc(next(c for c in ctx.cases() if c.net == net))
        mine = next(abs(d["mv"]) for d in res.drops if d["label"] == ref["pad"])
        yield Row("DC drop", f"`Load` {net} to {ref['pad']}", "kicad-irdrop", "mV", ref["mv"], mine, DC_TOL)


def thermal_formulas(_tmp):
    from cuprum.solvers import thermal as th
    h, t_cu, step, board = 10.0, 70e-6, 1.0, 1.6e-3

    def model(ny, nx, q):
        return th.Model(step, np.ones((ny, nx), bool), [t_cu], [np.ones((ny, nx))], [], board, [q], 25.0)
    q = np.full((40, 40), 2.0 / 1600)
    rise = th.solve(model(40, 40, q), radiation=False, h_fixed=h).T[0].mean() - 25
    yield Row("Thermal", "plate heated evenly, 2 W", "ΔT = P/(2hA)", "K", 2.0 / (2 * h * 0.04 ** 2), rise, THERMAL_TOL)
    # a fin heated at one end, losing heat by both faces: dT(x) = P cosh(m (L - x)) / (G w m sinh(m L)), G the sheet conductance
    ny, nx, watts = 10, 100, 0.5
    q = np.zeros((ny, nx))
    q[:, 0] = watts / ny
    T = th.solve(model(ny, nx, q), radiation=False, h_fixed=h).T[0].mean(axis=0) - 25
    sheet = th.K_CU * t_cu + th.K_FR4_XY * board
    m, length, w = math.sqrt(2 * h / sheet), nx * step * 1e-3, ny * step * 1e-3
    for j, where in ((10, "near the source"), (nx - 1, "at the far end")):
        x = j * step * 1e-3             # from the centre of the heated cells
        yield Row("Thermal", f"fin 100 x 10 mm, {where}", "fin equation", "K",
                  watts * math.cosh(m * (length - step * 5e-4 - x)) / (sheet * w * m * math.sinh(m * length)), T[j], THERMAL_TOL)


def thermal_balance(_tmp):
    """An evenly heated copper plate with natural convection and radiation, against the root of its own balance."""
    from scipy.optimize import brentq

    from cuprum.solvers import thermal as th
    n, side, watts, ambient = 40, 0.04, 4.0, 25.0
    ones, q = np.ones((n, n)), np.full((n, n), watts / 2 / n ** 2)
    sol = th.solve(th.Model(1.0, ones.astype(bool), [35e-6] * 2, [ones, ones], [1.5], 0.8e-3, [q, q], ambient))
    ta, c = ambient + 273.15, th.NATURAL_C / (side / 4) ** 0.25        # L = area / perimeter; the bottom face has half of c

    def out(x):
        return side ** 2 * (1.5 * c * x ** 1.25 + 2 * th.EMISSIVITY * th.SIGMA * ((ta + x) ** 4 - ta ** 4))
    yield Row("Thermal", "plate heated evenly, 4 W, natural convection and radiation", "heat balance, by hand", "K",
              brentq(lambda x: out(x) - watts, 0.01, 1000), float(np.mean([t.mean() for t in sol.T])) - ambient, 1.0)


def thermal_fem(tmp):
    """`heat`: 1 W into a pour over a ground plane, against a 3D finite element model."""
    import fem3d

    from cuprum.checks import thermal_data as td
    from cuprum.solvers import thermal as th
    ctx = _env(tmp, "heat")
    res = td.outcome(ctx, "main", copper_loss=False, radiation=False, h_fixed=10.0).result
    points = {(30, 30): "under the part", (40, 30): "on its pour", (52, 30): "outside the pour"}
    ref = fem3d.rises(C.heat_dims(), points, th.K_CU, th.K_FR4_XY, th.K_FR4_Z, C.CU_UM * 1e-6, ctx.stack.gaps_mm[0] * 1e-3, 10.0)
    for p, where in points.items():
        for k, layer in enumerate(("F.Cu", "B.Cu")):
            yield Row("Thermal", f"`heat` {where}, {layer}", "3D FEM (scikit-fem)", "K", ref[p][k],
                      res.temp_at(*p, layer) - res.ambient, FEM_TOL_K, absolute=True)


def thermal_hot_pad(_tmp):
    """1 W in a small copper pad on a board with no other copper, where the heat goes through the FR4 in three dimensions,
    against the 3D model; 0.07 mm copper on both faces of a 1.57 mm board, 10 W/m2K."""
    import fem3d

    from cuprum.solvers import thermal as th
    t_cu, gap, step, n = 70e-6, 1.43e-3, 0.5, 120
    at = (np.arange(n) + 0.5) * step - n * step / 2
    for pad in (7.0, 5.0, 2.5):
        side = np.clip(np.minimum(at + step / 2, pad / 2) - np.maximum(at - step / 2, -pad / 2), 0, None) / step
        cover = np.outer(side, side)
        q = cover / cover.sum()
        sol = th.solve(th.Model(step, np.ones((n, n), bool), [t_cu] * 2, [cover, cover * 0], [gap * 1e3], 0.8e-3,
                                [q, q * 0], 0.0), radiation=False, h_fixed=10.0)
        yield Row("Thermal", f"{pad:g} x {pad:g} mm pad on a bare board", "3D FEM, small heated area", "K",
                  fem3d.hot_pad(pad, th.K_CU, th.K_FR4_XY, th.K_FR4_Z, t_cu, gap, 10.0), float(sol.T[0].max()), THERMAL_TOL,
                  known=pad == 2.5)


def thermal_correlations(_tmp):
    """Cuprum's natural convection coefficient against the Nusselt correlations of an isothermal plate: horizontal, 0.54 Ra^1/4
    on the face up and 0.27 Ra^1/4 on the face down, L = area / perimeter; vertical (the mean of Cuprum's two faces, which knows
    no orientation), 0.59 Ra^1/4 with L the height. Y. Shabany, notes of ME 211 Advanced Heat Transfer,
    sjsu.edu/people/younes.shabany/courses/NaturalConvectionHeatTransfer.pdf. Dry air at 325 K (film of 50 K over 25 C):
    k 0.02816 W/mK, nu 1.807e-5 m2/s, Pr 0.701, engineeringtoolbox.com/dry-air-properties-d_973.html."""
    from cuprum.solvers import thermal as th
    k, nu, pr, film, dt = 0.02816, 1.807e-5, 0.701, 325.0, 50.0

    def nusselt_h(c, length):
        return k / length * c * (9.81 / film * dt * length ** 3 * pr / nu ** 2) ** 0.25
    for side in (50, 100, 150):
        ones = np.ones((side, side))
        m = th.Model(1.0, ones.astype(bool), [35e-6], [ones], [], 1.6e-3, [ones * 0], 25.0)
        top, bottom = (float(th.face_h(m, dt, face, radiation=False)[0]) for face in ("top", "bottom"))
        for where, reference, mine in (("face up", nusselt_h(0.54, side * 1e-3 / 4), top),
                                       ("face down", nusselt_h(0.27, side * 1e-3 / 4), bottom),
                                       ("vertical, mean of both faces", nusselt_h(0.59, side * 1e-3), (top + bottom) / 2)):
            yield Row("Thermal", f"convection, {side} mm square plate, {where}", "plate correlations", "W/m²K", reference, mine,
                      CORRELATION_TOL)


# the cases of published boards that are outside MEASURED_TOL (docs/ACCURACY.md says by how much and why it is believed)
OUTSIDE = {
    "AN-1028": ("0.066", "0.3", "0.53", "0.76", "1 in²"),
    "LM1117": (),
    "AN-1026": ("0.01", "0.05", "0.1", "0.25", "0.4"),
    "64AN140E": ("600 mm² bottom", "1200 mm² bottom", "5505 mm² bottom"),
}


def _published(source):
    import reference_boards as rb
    for case, reference, mine in rb.GROUPS[source]():
        yield Row("Thermal", case, f"θJA of {source}", "K/W", reference, mine, rb.MEASURED_TOL,
                  known=any(mark in case for mark in OUTSIDE[source]))


def thermal_an1028(_tmp):
    yield from _published("AN-1028")


def thermal_lm1117(_tmp):
    yield from _published("LM1117")


def thermal_an1026(_tmp):
    yield from _published("AN-1026")


def thermal_rohm(_tmp):
    yield from _published("64AN140E")


GROUPS = {f.__name__: f for f in (dc_formulas, dc_tracks, dc_irdrop, thermal_formulas, thermal_balance, thermal_fem,
                                  thermal_hot_pad, thermal_correlations, thermal_an1028, thermal_lm1117, thermal_an1026, thermal_rohm)}
import geometry  # noqa: E402  (the comparisons with KiCad's DRC)
import spice  # noqa: E402

GROUPS.update(geometry.groups(Row))
GROUPS.update(spice.groups(Row))


def table(rows):
    out = ["| Check | Case | Against | Reference | Cuprum | Error | Allowed |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r.check} | {r.case} | {r.against} | {r.reference:.2f} {r.unit} | {r.cuprum:.2f} {r.unit} | "
                   f"{r.error:+.1f} {r.error_unit} | ±{r.tolerance:g} {r.error_unit}{'' if r.ok else ' (**outside**)'} |")
    return "\n".join(out)


def summary(rows):
    out = ["| Check | Against | Cases | Outside tolerance | Mean error | Largest error |", "|---|---|---|---|---|---|"]
    for key in dict.fromkeys((r.check, r.against, r.error_unit) for r in rows):
        mine = [r for r in rows if (r.check, r.against, r.error_unit) == key]
        e = [abs(r.error) for r in mine]
        out.append(f"| {key[0]} | {key[1]} | {len(e)} | {sum(not r.ok for r in mine)} | {sum(e) / len(e):.1f} {key[2]} "
                   f"| {max(e):.1f} {key[2]} |")
    return "\n".join(out)


TEXT = """# Accuracy

Written by `tests/validation/accuracy.py --write`; do not edit by hand. `tests/test_validation.py` runs the same cases on every
pull request and daily, and fails when one leaves its tolerance, or when one marked **outside** comes inside it.

## Per check

{summary}

## Every case

{table}

## How to read it

- The currents are solved on a triangular mesh that follows the outline of the copper. The square grid of 0.2 mm that Cuprum used before
  (`[run] mesh = "grid"`) is right on wide copper and wrong on narrow tracks: the drop of a 0.25 mm one comes out 38 % low, and that of a 0.3 mm one at
  30° 80 % high. `tests/test_mesh.py` has those cases.
- kicad-irdrop needs a fine grid in the GND plane of `Load`: 24.66 mV at 0.2 mm, 23.64 at 0.05. Cuprum goes to the same 23.6 mV with smaller triangles.
- The formulas are the solution of the same model worked out by hand: they check the solver, not the assumptions.
- [kicad-irdrop](https://github.com/firedanceio/kicad-irdrop) is another grid solver, written independently; its authors checked it
  against padne, a finite element one. Both use the same resistivity and plating. Its values are kept in
  `tests/validation/references/irdrop.json`, with a checksum of the board and its inputs; `accuracy.py --irdrop` runs it again.
- kicad-irdrop joins the layers only at vias. The plated holes of capacitors, diodes and connectors conduct too, so its copy of the
  board gets a via in each one, except at the ends of the case, where it feeds every layer already. Without them its drop in the GND plane of `Load` comes out 8 % higher than Cuprum's.
- The 3D model has the same materials and a fixed 10 W/m²K on both faces: it checks conduction and spreading. Under a
  heated area not much wider than the board is thick, Cuprum still reads low: 13 % for a 2.5 mm pad on bare 1.6 mm FR4. The plate
  correlations check the convection coefficient of an evenly heated plate, not of a hot spot on a board. Radiation is the exact
  formula with the emissivity of the settings.
- `[[measurements]]` and `cuprum calibrate` compare and fit the coefficients against a board. The fit is tested against made-up
  measurements, of Cuprum itself and of the 3D model under the same convection law, never against a real board.

## Against published boards: the thermal results are not validated

Many θJA are off by more than the ±{tol:g} % allowed, which was set before the first run. Cuprum's default constants were
not changed to fit anything. Treat a junction temperature in still air as an estimate: on boards like these from about 20 %
too cool to 60 % too hot.

{sources}

What the numbers show, and what they do not:

- Against TI and Fairchild, which measured, Cuprum reads **high** (safe side): +3 % to +7 % against TI, +36 % to +57 %
  against Fairchild's SOT-223, and +17 % to +27 % for the SuperSOT-6.
- The thin tracks of the Fairchild boards carry heat: without them the smallest SuperSOT-6 came out at +105 %, with them at
  +22 %. Their width is not given (0.15 to 0.5 mm makes 2 %); Fairchild says they do not matter.
- Against the JESD51 boards of ROHM it reads **low** (unsafe side) on large planes: -16 % to -19 % with 600 mm² or more on the
  back, and -14 % on the four layer board (one layer and little copper: -10 % to +8 %). ROHM does not say whether its values are measured, and its θJC is taken from a
  datasheet of one of its regulators, not from the note. What makes the rest is not known.
- The references disagree among themselves: on the same test board and areas, TI measures 66 to 123 K/W and Fairchild 39 to
  86 K/W for a SOT-223. No single correction fits both.
- The copper of the TI board is one of the unknowns that matter: its figures say 1 oz, the board it refers to has 2 oz. With
  2 oz every LM1117 case would come out lower. The value was chosen before the first run and is kept.
- The documents do not state the power. From half to twice the assumed power, θJA of Cuprum changes by up to 10 %.
- The in-plane conductivity of FR4 (0.8 W/mK, against 0.3 through the board) moves θJA of the cases with copper on one
  face by up to a third.
- Not judged, because the documents do not fix them: layout 1 of the Fairchild boards (only pads and tracks of unstated width),
  layouts with copper on the back (number of vias not stated), the TO-252 column of LM1117 (drawing of another footprint), and
  D2PAK (Infineon AN-2021-02 and the TI copper area curves do not give the size of their boards).
- Not covered yet: temperature of vias under a part, inner layers against a second solver, and the checks that are rules rather than
  numbers.

## Causes of the θJA differences, tried one at a time

Each row changes one thing and solves the same cases again (#155). The errors are the lowest and highest of each source.
None brings every case within the tolerance, and none was adopted. A change had to be physically justified and not make
the unsafe side (the large planes of ROHM) worse.

| Change | AN-1028 | LM1117 | AN-1026 | 64AN140E | Why not |
|---|---|---|---|---|---|
| None | +36 to +57 | +3 to +7 | +17 to +27 | -19 to +8 | |
| Convection length of the hot spot (cells over half the highest rise, side/4), not of the board | +25 to +48 | -4 to -1 | +9 to +17 | -22 to +3 | more unsafe; the air over a flat board flows in from its edges |
| Convection at the mean rise of each face, not of each cell | +48 to +68 | +10 to +15 | +26 to +37 | -15 to +14 | a hot spot would not lose more for being hotter |
| Full correlation 0.54 Ra^1/4 (3 % more convection) | +35 to +56 | +2 to +6 | +16 to +26 | -19 to +7 | more unsafe |
| Board vertical | +36 to +57 | +3 to +7 | +17 to +27 | -20 to +7 | JESD51-2A has it flat |
| FR4 0.3 W/mK along the board too | +59 to +102 | +17 to +44 | +32 to +65 | -14 to +31 | against the measured 0.8 |
| FR4 1.06 and 0.34 W/mK (the higher measured pair) | +27 to +52 | -4 to +3 | +10 to +16 | -22 to +4 | more unsafe |
| Emissivity 0.8 | +39 to +60 | +5 to +9 | +19 to +29 | -17 to +11 | no document states the finish |
| Emissivity 0.5 | +49 to +71 | +12 to +16 | +26 to +36 | -10 to +19 | the same; it would be a fitted constant |
| θJC of ROHM 6 K/W instead of 3 | | | | -12 to +17 | no source for it |
| Fairchild tracks 0.15 or 0.5 mm wide | within 0.1 | | within 2 | | makes no difference |
| Dielectric slabs of 0.2 mm | +39 to +58 | +4 to +9 | +18 to +30 | -18 to +9 | small gain on ROHM for over twice the slabs |
| Grid of 0.25 mm | +40 to +54 | +6 to +11 | +33 to +52 | -18 to +8 | see below |

The grid matters for the smallest parts. At the default step of 0.5 mm the pads of a SuperSOT-6 are narrower than a cell, which
spreads their heat over more board than they cover: on the smallest and largest of its boards θJA goes from +22 % and +17 % at
0.5 mm to +50 % and +35 % at 0.125 mm, where it stops moving. So the model itself is farther from AN-1026 than the table
says, and on parts that small the default grid reads up to 20 % cooler than the same model finely meshed. Refining the grid
under small parts is not done.
"""


def _sources(rb):
    return "\n".join(f"- `{name}`: [{s['title']}]({s['url']}). {s['kind'].capitalize()}. Assumed here: {s['assumed']}."
                     for name, s in rb.SOURCES.items())


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="write docs/ACCURACY.md")
    ap.add_argument("--irdrop", action="store_true", help="run kicad-irdrop again and store what it gives, then stop")
    args = ap.parse_args()
    if args.irdrop:
        with tempfile.TemporaryDirectory() as tmp:
            IRDROP_STORED.write_text(json.dumps(irdrop_reference(tmp), indent=2) + "\n", encoding="utf-8")
        return 0
    rows = []
    for name, group in GROUPS.items():
        with tempfile.TemporaryDirectory() as tmp:
            rows += list(group(tmp))
    print(table(rows))
    import reference_boards as rb
    if args.write:
        (REPO / "docs" / "ACCURACY.md").write_text(TEXT.format(summary=summary(rows), table=table(rows), tol=rb.MEASURED_TOL,
                                                           sources=_sources(rb)) + geometry.NOTES + spice.NOTES, encoding="utf-8")
    return 0 if all(r.ok != r.known for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
