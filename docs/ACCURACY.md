# Accuracy

Written by `tests/validation/accuracy.py --write`; do not edit by hand. `tests/test_validation.py` runs the same cases on every
pull request and daily, and fails when one leaves its tolerance, or when one marked **outside** comes inside it.

## Per check

| Check | Against | Cases | Outside tolerance | Mean error | Largest error |
|---|---|---|---|---|---|
| DC drop | R = ρL/(wt) | 5 | 0 | 0.1 % | 0.3 % |
| DC drop | kicad-irdrop | 4 | 0 | 1.4 % | 2.0 % |
| Thermal | ΔT = P/(2hA) | 1 | 0 | 0.0 % | 0.0 % |
| Thermal | fin equation | 2 | 0 | 0.0 % | 0.0 % |
| Thermal | heat balance, by hand | 1 | 0 | 0.1 % | 0.1 % |
| Thermal | 3D FEM (scikit-fem) | 6 | 0 | 0.1 K | 0.2 K |
| Thermal | plate correlations | 9 | 0 | 4.2 % | 6.1 % |
| Thermal | θJA of AN-1028 | 5 | 5 | 80.9 % | 122.6 % |
| Thermal | θJA of LM1117 | 5 | 5 | 29.0 % | 53.0 % |
| Thermal | θJA of AN-1026 | 5 | 5 | 97.3 % | 184.4 % |
| Thermal | θJA of 64AN140E | 9 | 5 | 15.1 % | 25.6 % |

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
| Thermal | convection, 50 mm square plate, face up | plate correlations | 10.85 W/m²K | 10.50 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 50 mm square plate, face down | plate correlations | 5.43 W/m²K | 5.25 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 50 mm square plate, vertical, mean of both faces | plate correlations | 8.38 W/m²K | 7.87 W/m²K | -6.1 % | ±10 % |
| Thermal | convection, 100 mm square plate, face up | plate correlations | 9.12 W/m²K | 8.83 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 100 mm square plate, face down | plate correlations | 4.56 W/m²K | 4.41 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 100 mm square plate, vertical, mean of both faces | plate correlations | 7.05 W/m²K | 6.62 W/m²K | -6.1 % | ±10 % |
| Thermal | convection, 150 mm square plate, face up | plate correlations | 8.24 W/m²K | 7.98 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 150 mm square plate, face down | plate correlations | 4.12 W/m²K | 3.99 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 150 mm square plate, vertical, mean of both faces | plate correlations | 6.37 W/m²K | 5.98 W/m²K | -6.1 % | ±10 % |
| Thermal | SOT-223 MOSFET, 0.066 in² top | θJA of AN-1028 | 86.20 K/W | 191.85 K/W | +122.6 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.3 in² top | θJA of AN-1028 | 59.80 K/W | 102.83 K/W | +72.0 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.53 in² top | θJA of AN-1028 | 49.90 K/W | 82.95 K/W | +66.2 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.76 in² top | θJA of AN-1028 | 43.70 K/W | 72.65 K/W | +66.2 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 1 in² top | θJA of AN-1028 | 38.90 K/W | 69.07 K/W | +77.6 % | ±15 % (**outside**) |
| Thermal | SOT-223 LM1117, 0.066 in² top | θJA of LM1117 | 123.00 K/W | 188.16 K/W | +53.0 % | ±15 % (**outside**) |
| Thermal | SOT-223 LM1117, 0.3 in² top | θJA of LM1117 | 84.00 K/W | 108.78 K/W | +29.5 % | ±15 % (**outside**) |
| Thermal | SOT-223 LM1117, 0.53 in² top | θJA of LM1117 | 75.00 K/W | 90.96 K/W | +21.3 % | ±15 % (**outside**) |
| Thermal | SOT-223 LM1117, 0.76 in² top | θJA of LM1117 | 69.00 K/W | 82.53 K/W | +19.6 % | ±15 % (**outside**) |
| Thermal | SOT-223 LM1117, 1 in² top | θJA of LM1117 | 66.00 K/W | 80.14 K/W | +21.4 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.01 in² top | θJA of AN-1026 | 144.20 K/W | 410.13 K/W | +184.4 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.05 in² top | θJA of AN-1026 | 117.90 K/W | 252.07 K/W | +113.8 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.1 in² top | θJA of AN-1026 | 107.00 K/W | 194.26 K/W | +81.5 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.25 in² top | θJA of AN-1026 | 92.80 K/W | 145.96 K/W | +57.3 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.4 in² top | θJA of AN-1026 | 85.40 K/W | 127.63 K/W | +49.5 % | ±15 % (**outside**) |
| Thermal | TO-252, JESD51 1 layer, 49 mm² top | θJA of 64AN140E | 132.20 K/W | 154.03 K/W | +16.5 % | ±15 % (**outside**) |
| Thermal | TO-252, JESD51 1 layer, 300 mm² top | θJA of 64AN140E | 62.00 K/W | 66.63 K/W | +7.5 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 600 mm² top | θJA of 64AN140E | 46.70 K/W | 49.02 K/W | +5.0 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 1200 mm² top | θJA of 64AN140E | 35.00 K/W | 38.35 K/W | +9.6 % | ±15 % |
| Thermal | TO-252, 2 layers with vias, 100 mm² bottom | θJA of 64AN140E | 89.90 K/W | 107.73 K/W | +19.8 % | ±15 % (**outside**) |
| Thermal | TO-252, 2 layers with vias, 600 mm² bottom | θJA of 64AN140E | 53.80 K/W | 48.45 K/W | -9.9 % | ±15 % |
| Thermal | TO-252, 2 layers with vias, 1200 mm² bottom | θJA of 64AN140E | 43.10 K/W | 35.37 K/W | -17.9 % | ±15 % (**outside**) |
| Thermal | TO-252, 2 layers with vias, 5505 mm² bottom | θJA of 64AN140E | 30.60 K/W | 23.29 K/W | -23.9 % | ±15 % (**outside**) |
| Thermal | TO-252, JESD51 2s2p (4 layers) | θJA of 64AN140E | 23.20 K/W | 17.27 K/W | -25.6 % | ±15 % (**outside**) |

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
- The 3D model has the same materials and a fixed 10 W/m²K on both faces: it checks conduction and spreading. The plate
  correlations check the convection coefficient of an evenly heated plate, not of a hot spot on a board. Radiation is the exact
  formula with the emissivity of the settings.
- `[[measurements]]` and `cuprum calibrate` compare and fit the coefficients against a board. The fit is tested against made-up
  measurements, of Cuprum itself and of the 3D model under the same convection law, never against a real board.

## Against published boards: the thermal results are not validated

The θJA of a part is often off by more than the ±15 % allowed, which was set before the first run. Cuprum's default
constants were not changed to fit anything. Treat a junction temperature in still air as an estimate that can be wrong by a
factor of 1.2 to 2 on a board like these, more for a small package on little copper.

- `AN-1028`: [Fairchild/onsemi AN-1028, SOT-223 power MOSFET, fig. 3 (top copper curve), sections 3 and 5, appendix B](https://www.onsemi.com/pub/Collateral/AN-1028.pdf). Measured. Assumed here: power 1 W (not stated); the drawing says 1 oz, the text 2 oz (2 oz used); hairline tracks to the pads left out.
- `AN-1026`: [Fairchild/onsemi AN-1026, SuperSOT-6 power MOSFET, fig. 3 (top copper, single device), sections 3 and 5, appendix B](https://www.onsemi.com/pub/Collateral/AN-1026.pdf). Measured. Assumed here: power 0.5 W (not stated); 2 oz as in the text; hairline tracks to the pads left out.
- `LM1117`: [TI LM1117 datasheet SNOS412Q, table 9-2 (SOT-223), figures 9-15, 9-17, 9-18; thermal information](https://www.ti.com/lit/ds/symlink/lm1117.pdf). Measured. Assumed here: power 1 W (not stated); board of AN-1028, which it refers to; 1 oz as its figures say; θJB 10.4 and θJC(top) 42.5 K/W of the present part, newer than the table.
- `64AN140E`: [ROHM 64AN140E Rev.001, TO-252, JESD51 boards: tables of sections 2-2 to 2-4, figures 3-1-1-1 and 3-1-2-1](https://fscdn.rohm.com/en/products/databook/applinote/ic/power/linear_regulator/to252_thermal_resistance_information_an-e.pdf). Manufacturer's value, measured or simulated not said. Assumed here: power 1 W; θJC not given, so θJA is taken from the board under the tab; values of the curves read from their vector drawing (±1 K/W).

What the numbers show, and what they do not:

- On pads with no plane, against TI and Fairchild, Cuprum reads **high** (safe side): +20 % to +120 %, and +180 % for a SuperSOT-6
  on 0.01 in².
- On boards with large planes, with the JESD51 boards of ROHM, it reads **low** (unsafe side): up to -26 %. ROHM does not give
  θJC, which is left out, so part of that is the reference case and not the solver; it does not say either whether its values
  are measured.
- The references disagree among themselves: on the same test board and areas, TI measures 66 to 123 K/W and Fairchild 39 to
  86 K/W for a SOT-223. No single correction fits both.
- The copper of the TI board is one of the unknowns that matter: its figures say 1 oz, the board it refers to has 2 oz. With
  2 oz the three largest LM1117 cases would be within 4 %. The value was chosen before the first run and is kept.
- The documents do not state the power. From 0.5 to 2 W, θJA of Cuprum changes by about ±5 %.
- One constant is known to be low: the in-plane conductivity of FR4 is 0.3 W/mK in Cuprum, and J. E. Graebner measures about
  0.8 ([Electronics Cooling, 1995](https://www.electronics-cooling.com/1995/10/thermal-conductivity-of-printed-wiring-boards/)).
  With 0.8, θJA of the cases on one face comes out 11 to 35 % lower, nearer to TI and Fairchild and mostly further from ROHM;
  with planes it changes about 5 %. It is not applied.
- Not judged, because the documents do not fix them: layout 1 of the Fairchild boards (only pads and tracks of unstated width),
  layouts with copper on the back (number of vias not stated), the TO-252 column of LM1117 (drawing of another footprint), and
  D2PAK (Infineon AN-2021-02 and the TI copper area curves do not give the size of their boards).
- Not covered yet: temperature of vias under a part, inner layers against a second solver, and the checks that are rules rather than
  numbers.
