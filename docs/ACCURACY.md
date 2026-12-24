# Accuracy

Written by `tests/validation/accuracy.py --write`; do not edit by hand. `tests/test_validation.py` runs the same cases on every
pull request and daily, and fails when one leaves its tolerance.

## Per check

| Check | Against | Cases | Mean error | Largest error |
|---|---|---|---|---|
| DC drop | R = ρL/(wt) | 5 | 0.1 % | 0.3 % |
| DC drop | kicad-irdrop | 4 | 1.4 % | 2.0 % |
| Thermal | ΔT = P/(2hA) | 1 | 0.0 % | 0.0 % |
| Thermal | fin equation | 2 | 0.0 % | 0.0 % |
| Thermal | heat balance, by hand | 1 | 0.1 % | 0.1 % |
| Thermal | 3D FEM (scikit-fem) | 6 | 0.1 K | 0.2 K |

## Every case

| Check | Case | Against | Reference | Cuprum | Error | Allowed |
|---|---|---|---|---|---|---|
| DC drop | `strip` | R = ρL/(wt) | 24.57 mV | 24.65 mV | +0.3 % | ±3 % |
| DC drop | `plane` | R = ρL/(wt) | 4.91 mV | 4.92 mV | +0.1 % | ±3 % |
| DC drop | track at 0°, 0.1 to 1 mm wide, the worst: 1 mm | R = ρL/(wt) | 14.91 mV | 14.90 mV | -0.0 % | ±1 % |
| DC drop | track at 30°, 0.1 to 1 mm wide, the worst: 0.6 mm | R = ρL/(wt) | 24.74 mV | 24.73 mV | -0.0 % | ±1 % |
| DC drop | track at 45°, 0.1 to 1 mm wide, the worst: 1 mm | R = ρL/(wt) | 14.91 mV | 14.90 mV | -0.0 % | ±1 % |
| DC drop | `Load` /V_Load to Q2.2 | kicad-irdrop | 10.48 mV | 10.55 mV | +0.7 % | ±3 % |
| DC drop | `Load` /SP1 to R5.1 | kicad-irdrop | 2.21 mV | 2.17 mV | -1.5 % | ±3 % |
| DC drop | `Load` /SP2 to R41.1 | kicad-irdrop | 2.21 mV | 2.17 mV | -1.5 % | ±3 % |
| DC drop | `Load` GND to R41.2 | kicad-irdrop | 23.77 mV | 23.30 mV | -2.0 % | ±3 % |
| Thermal | plate heated evenly, 2 W | ΔT = P/(2hA) | 62.50 K | 62.50 K | -0.0 % | ±5 % |
| Thermal | fin 100 x 10 mm, near the source | fin equation | 51.48 K | 51.48 K | +0.0 % | ±5 % |
| Thermal | fin 100 x 10 mm, at the far end | fin equation | 9.11 K | 9.11 K | +0.0 % | ±5 % |
| Thermal | plate heated evenly, 4 W, natural convection and radiation | heat balance, by hand | 73.77 K | 73.86 K | +0.1 % | ±1 % |
| Thermal | `heat` under the part, F.Cu | 3D FEM (scikit-fem) | 27.62 K | 27.53 K | -0.1 K | ±1 K |
| Thermal | `heat` under the part, B.Cu | 3D FEM (scikit-fem) | 16.66 K | 16.60 K | -0.1 K | ±1 K |
| Thermal | `heat` on its pour, F.Cu | 3D FEM (scikit-fem) | 18.76 K | 18.94 K | +0.2 K | ±1 K |
| Thermal | `heat` on its pour, B.Cu | 3D FEM (scikit-fem) | 15.42 K | 15.48 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, F.Cu | 3D FEM (scikit-fem) | 12.71 K | 12.81 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, B.Cu | 3D FEM (scikit-fem) | 13.34 K | 13.41 K | +0.1 K | ±1 K |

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
- Not covered yet: temperature of vias under a part, inner layers, and the checks that are rules rather than numbers.
