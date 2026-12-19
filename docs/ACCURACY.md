# Accuracy

Written by `tests/validation/accuracy.py --write`; do not edit by hand. `tests/test_validation.py` runs the same cases on every
pull request and daily, and fails when one leaves its tolerance.

## Per check

| Check | Against | Cases | Mean error | Largest error |
|---|---|---|---|---|
| DC drop | R = ρL/(wt) | 2 | 0.3 % | 0.5 % |
| DC drop | kicad-irdrop | 4 | 2.5 % | 8.0 % |
| Thermal | ΔT = P/(2hA) | 1 | 0.0 % | 0.0 % |
| Thermal | fin equation | 2 | 0.0 % | 0.0 % |
| Thermal | 3D FEM (scikit-fem) | 6 | 0.1 K | 0.2 K |

## Every case

| Check | Case | Against | Reference | Cuprum | Error | Allowed |
|---|---|---|---|---|---|---|
| DC drop | `strip` | R = ρL/(wt) | 24.57 mV | 24.68 mV | +0.5 % | ±3 % |
| DC drop | `plane` | R = ρL/(wt) | 4.91 mV | 4.92 mV | +0.2 % | ±3 % |
| DC drop | `Load` /V_Load to Q2.2 | kicad-irdrop | 10.48 mV | 10.60 mV | +1.2 % | ±3 % |
| DC drop | `Load` /SP1 to R5.1 | kicad-irdrop | 2.21 mV | 2.21 mV | +0.2 % | ±3 % |
| DC drop | `Load` /SP2 to R41.1 | kicad-irdrop | 2.21 mV | 2.22 mV | +0.6 % | ±3 % |
| DC drop | `Load` GND to R41.2 | kicad-irdrop | 26.31 mV | 24.21 mV | -8.0 % | ±10 % |
| Thermal | plate heated evenly, 2 W | ΔT = P/(2hA) | 62.50 K | 62.50 K | -0.0 % | ±5 % |
| Thermal | fin 100 x 10 mm, near the source | fin equation | 51.48 K | 51.48 K | +0.0 % | ±5 % |
| Thermal | fin 100 x 10 mm, at the far end | fin equation | 9.11 K | 9.11 K | +0.0 % | ±5 % |
| Thermal | `heat` under the part, F.Cu | 3D FEM (scikit-fem) | 27.62 K | 27.53 K | -0.1 K | ±1 K |
| Thermal | `heat` under the part, B.Cu | 3D FEM (scikit-fem) | 16.66 K | 16.60 K | -0.1 K | ±1 K |
| Thermal | `heat` on its pour, F.Cu | 3D FEM (scikit-fem) | 18.76 K | 18.94 K | +0.2 K | ±1 K |
| Thermal | `heat` on its pour, B.Cu | 3D FEM (scikit-fem) | 15.42 K | 15.48 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, F.Cu | 3D FEM (scikit-fem) | 12.71 K | 12.81 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, B.Cu | 3D FEM (scikit-fem) | 13.34 K | 13.41 K | +0.1 K | ±1 K |

## How to read it

- The formulas are the solution of the same model worked out by hand: they check the solver, not the assumptions.
- [kicad-irdrop](https://github.com/firedanceio/kicad-irdrop) is another grid solver, written independently; its authors checked it
  against padne, a finite element one. Both run here with the same resistivity and plating.
- `Load` GND is the hard case: the whole board plane, returning through the 0.5 mm thermal spokes of J1.3. With finer grids (0.25 to
  0.1 mm) Cuprum stays at 23.8 to 24.1 mV and kicad-irdrop comes down from 26.4 to 25.5 mV, so part of the difference is the grid of
  the reference and about 5 % is not explained yet. Hence the wider tolerance.
- The 3D model has the same materials and a fixed 10 W/m²K on both faces. It checks conduction and spreading, **not** the
  convection and radiation coefficients, which are textbook correlations: a real board in still air can be several degrees off.
  Comparing with measurements is issue #52.
- Not covered yet: temperature of vias under a part, inner layers, and the checks that are rules rather than numbers.
