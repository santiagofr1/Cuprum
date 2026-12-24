"""How far Cuprum is from closed formulas and from other tools, on the boards of tests/boards.

    .venv/bin/python tests/validation/accuracy.py            # prints the table
    .venv/bin/python tests/validation/accuracy.py --write    # and writes docs/ACCURACY.md

tests/test_validation.py runs the same rows and fails when one leaves its tolerance.
"""
import argparse
import math
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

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
    from types import SimpleNamespace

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


def dc_irdrop(tmp):
    """The power nets of Load against kicad-irdrop, with Cuprum's resistivity and via plating."""
    import pcbnew_reference  # noqa: F401  (it finds pcbnew for kicad-irdrop)
    from kicad_irdrop import solver, stackup

    from cuprum.solvers import dc
    from phase5_common import TOML5
    ctx = _env(tmp, "Load", TOML5)
    board = _reference_board(ctx.project.dir, ("J1", "Q1", "Q2", "R5", "R41"))
    solver.RHO = dc.RHO_CU * 1e3
    solver.SIGMA = 1 / solver.RHO
    cu = [stackup.Layer(n, "copper", ctx.stack.copper_um[n] * 1e-3) for n in ctx.stack.names]
    stack = stackup.Stackup([cu[0], stackup.Layer("core", "core", ctx.stack.gaps_mm[0]), cu[1]])
    for net, source, loads, amps, grid, tol in (("/V_Load", "J1", ["Q1", "Q2"], 14.5, 0.1, DC_TOL), ("/SP1", "Q1", ["R5"], 7.25, 0.05, DC_TOL),
                                                ("/SP2", "Q2", ["R41"], 7.25, 0.05, DC_TOL), ("GND", "J1", ["R5", "R41"], 14.5, 0.07, DC_TOL)):
        ref = solver.solve(board, stack, solver.Rail(net, source, amps, loads), grid=grid, plating=dc.PLATING_UM * 1e-3)
        res = ctx.dc(next(c for c in ctx.cases() if c.net == net))
        mine = next(abs(d["mv"]) for d in res.drops if d["label"] == ref.worst_pad)
        yield Row("DC drop", f"`Load` {net} to {ref.worst_pad}", "kicad-irdrop", "mV", ref.worst_mv, mine, tol)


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
    sheet = th.K_CU * t_cu + th.K_FR4 * board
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
    ref = fem3d.rises(C.heat_dims(), points, th.K_CU, th.K_FR4, C.CU_UM * 1e-6, ctx.stack.gaps_mm[0] * 1e-3, 10.0)
    for p, where in points.items():
        for k, layer in enumerate(("F.Cu", "B.Cu")):
            yield Row("Thermal", f"`heat` {where}, {layer}", "3D FEM (scikit-fem)", "K", ref[p][k],
                      res.temp_at(*p, layer) - res.ambient, FEM_TOL_K, absolute=True)


GROUPS = {f.__name__: f for f in (dc_formulas, dc_tracks, dc_irdrop, thermal_formulas, thermal_balance, thermal_fem)}
import geometry  # noqa: E402  (the comparisons with KiCad's DRC)
import spice  # noqa: E402

GROUPS.update(geometry.groups(Row))
GROUPS.update(spice.groups(Row))


def table(rows):
    out = ["| Check | Case | Against | Reference | Cuprum | Error | Allowed |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r.check} | {r.case} | {r.against} | {r.reference:.2f} {r.unit} | {r.cuprum:.2f} {r.unit} | "
                   f"{r.error:+.1f} {r.error_unit} | ±{r.tolerance:g} {r.error_unit} |")
    return "\n".join(out)


def summary(rows):
    out = ["| Check | Against | Cases | Mean error | Largest error |", "|---|---|---|---|---|"]
    for key in dict.fromkeys((r.check, r.against, r.error_unit) for r in rows):
        e = [abs(r.error) for r in rows if (r.check, r.against, r.error_unit) == key]
        out.append(f"| {key[0]} | {key[1]} | {len(e)} | {sum(e) / len(e):.1f} {key[2]} | {max(e):.1f} {key[2]} |")
    return "\n".join(out)


TEXT = """# Accuracy

Written by `tests/validation/accuracy.py --write`; do not edit by hand. `tests/test_validation.py` runs the same cases on every
pull request and daily, and fails when one leaves its tolerance.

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
  against padne, a finite element one. Both run here with the same resistivity and plating.
- kicad-irdrop joins the layers only at vias. The plated holes of capacitors, diodes and connectors conduct too, so its copy of the
  board gets a via in each one, except at the ends of the case, where it feeds every layer already. Without them its drop in the GND plane of `Load` comes out 8 % higher than Cuprum's.
- The 3D model has the same materials and a fixed 10 W/m²K on both faces. It checks conduction and spreading, **not** the
  convection and radiation coefficients, which are textbook correlations applied to each cell at its own temperature: a real
  board in still air can be several degrees off. `[[measurements]]` and `cuprum calibrate` compare and fit them against a
  board; the fit itself is only tested with made-up measurements, never against a real board.
- Not covered yet: temperature of vias under a part and inner layers. The checks on geometry and circuits are below.
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="write docs/ACCURACY.md")
    args = ap.parse_args()
    rows = []
    for name, group in GROUPS.items():
        with tempfile.TemporaryDirectory() as tmp:
            rows += list(group(tmp))
    print(table(rows))
    if args.write:
        (REPO / "docs" / "ACCURACY.md").write_text(TEXT.format(summary=summary(rows), table=table(rows)) + geometry.NOTES + spice.NOTES, encoding="utf-8")
    return 0 if all(r.ok for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
