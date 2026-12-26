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
| Thermal | 3D FEM (scikit-fem) | 6 | 0 | 0.1 K | 0.3 K |
| Thermal | 3D FEM, small heated area | 3 | 1 | 4.7 % | 13.0 % |
| Thermal | plate correlations | 9 | 0 | 4.2 % | 6.1 % |
| Thermal | θJA of AN-1028 | 5 | 5 | 44.4 % | 56.8 % |
| Thermal | θJA of LM1117 | 5 | 0 | 5.3 % | 6.9 % |
| Thermal | θJA of AN-1026 | 5 | 5 | 21.4 % | 26.8 % |
| Thermal | θJA of 64AN140E | 9 | 3 | 10.5 % | 18.7 % |
| Clearance by voltage | KiCad 10 DRC | 7 | 0 | 0.0 pairs | 0.0 pairs |
| Creepage | KiCad 10 DRC | 11 | 0 | 0.0 mm | 0.0 mm |
| Thermal reliefs | KiCad 10 DRC | 7 | 0 | 0.0 pads | 0.0 pads |
| Solder mask bridges | KiCad 10 DRC | 4 | 0 | 0.0 pairs | 0.0 pairs |
| Stubs | KiCad 10 DRC | 6 | 0 | 0.0 ends | 0.0 ends |
| Courtyard overlap | KiCad 10 DRC | 5 | 0 | 0.0 pairs | 0.0 pairs |
| Differential pair length | KiCad 10 DRC | 4 | 0 | 0.0 mm | 0.0 mm |
| Voltage budget | ngspice | 2 | 0 | 0.1 % | 0.1 % |
| Power tree | ngspice | 5 | 0 | 0.0 % | 0.0 % |
| Resistor power | ngspice | 1 | 0 | 0.0 % | 0.0 % |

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
| Thermal | plate heated evenly, 2 W | ΔT = P/(2hA) | 62.50 K | 62.50 K | +0.0 % | ±5 % |
| Thermal | fin 100 x 10 mm, near the source | fin equation | 51.00 K | 51.00 K | +0.0 % | ±5 % |
| Thermal | fin 100 x 10 mm, at the far end | fin equation | 9.34 K | 9.34 K | +0.0 % | ±5 % |
| Thermal | plate heated evenly, 4 W, natural convection and radiation | heat balance, by hand | 73.77 K | 73.86 K | +0.1 % | ±1 % |
| Thermal | `heat` under the part, F.Cu | 3D FEM (scikit-fem) | 27.28 K | 27.29 K | +0.0 K | ±1 K |
| Thermal | `heat` under the part, B.Cu | 3D FEM (scikit-fem) | 16.47 K | 16.43 K | -0.0 K | ±1 K |
| Thermal | `heat` on its pour, F.Cu | 3D FEM (scikit-fem) | 18.46 K | 18.75 K | +0.3 K | ±1 K |
| Thermal | `heat` on its pour, B.Cu | 3D FEM (scikit-fem) | 15.31 K | 15.39 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, F.Cu | 3D FEM (scikit-fem) | 12.77 K | 12.87 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, B.Cu | 3D FEM (scikit-fem) | 13.36 K | 13.43 K | +0.1 K | ±1 K |
| Thermal | 7 x 7 mm pad on a bare board | 3D FEM, small heated area | 150.82 K | 149.98 K | -0.6 % | ±5 % |
| Thermal | 5 x 5 mm pad on a bare board | 3D FEM, small heated area | 202.48 K | 201.19 K | -0.6 % | ±5 % |
| Thermal | 2.5 x 2.5 mm pad on a bare board | 3D FEM, small heated area | 353.85 K | 307.86 K | -13.0 % | ±5 % (**outside**) |
| Thermal | convection, 50 mm square plate, face up | plate correlations | 10.85 W/m²K | 10.50 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 50 mm square plate, face down | plate correlations | 5.43 W/m²K | 5.25 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 50 mm square plate, vertical, mean of both faces | plate correlations | 8.38 W/m²K | 7.87 W/m²K | -6.1 % | ±10 % |
| Thermal | convection, 100 mm square plate, face up | plate correlations | 9.12 W/m²K | 8.83 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 100 mm square plate, face down | plate correlations | 4.56 W/m²K | 4.41 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 100 mm square plate, vertical, mean of both faces | plate correlations | 7.05 W/m²K | 6.62 W/m²K | -6.1 % | ±10 % |
| Thermal | convection, 150 mm square plate, face up | plate correlations | 8.24 W/m²K | 7.98 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 150 mm square plate, face down | plate correlations | 4.12 W/m²K | 3.99 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 150 mm square plate, vertical, mean of both faces | plate correlations | 6.37 W/m²K | 5.98 W/m²K | -6.1 % | ±10 % |
| Thermal | SOT-223 MOSFET, 0.066 in² top | θJA of AN-1028 | 86.20 K/W | 128.32 K/W | +48.9 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.3 in² top | θJA of AN-1028 | 59.80 K/W | 81.40 K/W | +36.1 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.53 in² top | θJA of AN-1028 | 49.90 K/W | 68.42 K/W | +37.1 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.76 in² top | θJA of AN-1028 | 43.70 K/W | 62.60 K/W | +43.2 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 1 in² top | θJA of AN-1028 | 38.90 K/W | 60.99 K/W | +56.8 % | ±15 % (**outside**) |
| Thermal | SOT-223 LM1117, 0.066 in² top | θJA of LM1117 | 123.00 K/W | 131.23 K/W | +6.7 % | ±15 % |
| Thermal | SOT-223 LM1117, 0.3 in² top | θJA of LM1117 | 84.00 K/W | 88.56 K/W | +5.4 % | ±15 % |
| Thermal | SOT-223 LM1117, 0.53 in² top | θJA of LM1117 | 75.00 K/W | 77.05 K/W | +2.7 % | ±15 % |
| Thermal | SOT-223 LM1117, 0.76 in² top | θJA of LM1117 | 69.00 K/W | 72.32 K/W | +4.8 % | ±15 % |
| Thermal | SOT-223 LM1117, 1 in² top | θJA of LM1117 | 66.00 K/W | 70.58 K/W | +6.9 % | ±15 % |
| Thermal | SuperSOT-6, 0.01 in² top | θJA of AN-1026 | 144.20 K/W | 175.75 K/W | +21.9 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.05 in² top | θJA of AN-1026 | 117.90 K/W | 149.54 K/W | +26.8 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.1 in² top | θJA of AN-1026 | 107.00 K/W | 133.22 K/W | +24.5 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.25 in² top | θJA of AN-1026 | 92.80 K/W | 108.27 K/W | +16.7 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.4 in² top | θJA of AN-1026 | 85.40 K/W | 99.91 K/W | +17.0 % | ±15 % (**outside**) |
| Thermal | TO-252, JESD51 1 layer, 49 mm² top | θJA of 64AN140E | 132.20 K/W | 119.50 K/W | -9.6 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 300 mm² top | θJA of 64AN140E | 62.00 K/W | 58.30 K/W | -6.0 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 600 mm² top | θJA of 64AN140E | 46.70 K/W | 45.57 K/W | -2.4 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 1200 mm² top | θJA of 64AN140E | 35.00 K/W | 37.81 K/W | +8.0 % | ±15 % |
| Thermal | TO-252, 2 layers with vias, 100 mm² bottom | θJA of 64AN140E | 89.90 K/W | 86.55 K/W | -3.7 % | ±15 % |
| Thermal | TO-252, 2 layers with vias, 600 mm² bottom | θJA of 64AN140E | 53.80 K/W | 45.05 K/W | -16.3 % | ±15 % (**outside**) |
| Thermal | TO-252, 2 layers with vias, 1200 mm² bottom | θJA of 64AN140E | 43.10 K/W | 35.04 K/W | -18.7 % | ±15 % (**outside**) |
| Thermal | TO-252, 2 layers with vias, 5505 mm² bottom | θJA of 64AN140E | 30.60 K/W | 25.74 K/W | -15.9 % | ±15 % (**outside**) |
| Thermal | TO-252, JESD51 2s2p (4 layers) | θJA of 64AN140E | 23.20 K/W | 19.89 K/W | -14.3 % | ±15 % |
| Clearance by voltage | `Load`: copper distance between two nets on a layer | KiCad 10 DRC | 100.00 pairs | 100.00 pairs | +0.0 pairs | ±0 pairs |
| Clearance by voltage | `kelvin`: copper distance between two nets on a layer | KiCad 10 DRC | 10.00 pairs | 10.00 pairs | +0.0 pairs | ±0 pairs |
| Clearance by voltage | `pairs`: copper distance between two nets on a layer | KiCad 10 DRC | 2.00 pairs | 2.00 pairs | +0.0 pairs | ±0 pairs |
| Clearance by voltage | demo interf_u: copper distance between two nets on a layer | KiCad 10 DRC | 100.00 pairs | 100.00 pairs | +0.0 pairs | ±0 pairs |
| Clearance by voltage | demo StickHub: copper distance between two nets on a layer | KiCad 10 DRC | 100.00 pairs | 100.00 pairs | +0.0 pairs | ±0 pairs |
| Clearance by voltage | demo complex_hierarchy: copper distance between two nets on a layer | KiCad 10 DRC | 100.00 pairs | 100.00 pairs | +0.0 pairs | ±0 pairs |
| Clearance by voltage | demo pic_programmer: copper distance between two nets on a layer | KiCad 10 DRC | 100.00 pairs | 100.00 pairs | +0.0 pairs | ±0 pairs |
| Creepage | nothing between | KiCad 10 DRC | 4.00 mm | 4.00 mm | +0.0 mm | ±0.01 mm |
| Creepage | a slot between | KiCad 10 DRC | 6.93 mm | 6.93 mm | +0.0 mm | ±0.01 mm |
| Creepage | a slot off centre | KiCad 10 DRC | 4.26 mm | 4.26 mm | +0.0 mm | ±0.01 mm |
| Creepage | two staggered slots | KiCad 10 DRC | 10.81 mm | 10.81 mm | +0.0 mm | ±0.01 mm |
| Creepage | a round cutout that does not block | KiCad 10 DRC | 4.00 mm | 4.00 mm | +0.0 mm | ±0.01 mm |
| Creepage | pads on a diagonal | KiCad 10 DRC | 10.82 mm | 10.82 mm | -0.0 mm | ±0.01 mm |
| Creepage | pads on a diagonal and a slot | KiCad 10 DRC | 12.88 mm | 12.88 mm | +0.0 mm | ±0.01 mm |
| Creepage | tracks on the back | KiCad 10 DRC | 4.00 mm | 4.00 mm | +0.0 mm | ±0.01 mm |
| Creepage | tracks on the back and a slot | KiCad 10 DRC | 5.83 mm | 5.83 mm | +0.0 mm | ±0.01 mm |
| Creepage | `creepage` | KiCad 10 DRC | 4.00 mm | 4.00 mm | +0.0 mm | ±0.01 mm |
| Creepage | `creepage_ok` | KiCad 10 DRC | 6.93 mm | 6.93 mm | +0.0 mm | ±0.01 mm |
| Thermal reliefs | `relief`: spokes of pour per pad | KiCad 10 DRC | 4.00 pads | 4.00 pads | +0.0 pads | ±0 pads |
| Thermal reliefs | `relief_ok`: spokes of pour per pad | KiCad 10 DRC | 4.00 pads | 4.00 pads | +0.0 pads | ±0 pads |
| Thermal reliefs | `Load`: spokes of pour per pad | KiCad 10 DRC | 40.00 pads | 40.00 pads | +0.0 pads | ±0 pads |
| Thermal reliefs | demo multichannel_mixer: spokes of pour per pad | KiCad 10 DRC | 29.00 pads | 29.00 pads | +0.0 pads | ±0 pads |
| Thermal reliefs | demo video: spokes of pour per pad | KiCad 10 DRC | 97.00 pads | 97.00 pads | +0.0 pads | ±0 pads |
| Thermal reliefs | demo interf_u: spokes of pour per pad | KiCad 10 DRC | 33.00 pads | 33.00 pads | +0.0 pads | ±0 pads |
| Thermal reliefs | demo pic_programmer: spokes of pour per pad | KiCad 10 DRC | 38.00 pads | 38.00 pads | +0.0 pads | ±0 pads |
| Solder mask bridges | `Load`: pairs of openings closer than 0.253 mm | KiCad 10 DRC | 8.00 pairs | 8.00 pairs | +0.0 pairs | ±0 pairs |
| Solder mask bridges | demo StickHub: pairs of openings closer than 0.253 mm | KiCad 10 DRC | 89.00 pairs | 89.00 pairs | +0.0 pairs | ±0 pairs |
| Solder mask bridges | demo One-Air-Max: pairs of openings closer than 0.253 mm | KiCad 10 DRC | 55.00 pairs | 55.00 pairs | +0.0 pairs | ±0 pairs |
| Solder mask bridges | demo CM5_MINIMA_3: pairs of openings closer than 0.153 mm | KiCad 10 DRC | 18.00 pairs | 18.00 pairs | +0.0 pairs | ±0 pairs |
| Stubs | `stubs`: dead ends of Cuprum that KiCad calls dangling too | KiCad 10 DRC | 1.00 ends | 1.00 ends | +0.0 ends | ±0 ends |
| Stubs | `Load`: dead ends of Cuprum that KiCad calls dangling too | KiCad 10 DRC | 0.00 ends | 0.00 ends | +0.0 ends | ±0 ends |
| Stubs | demo StickHub: dead ends of Cuprum that KiCad calls dangling too | KiCad 10 DRC | 0.00 ends | 0.00 ends | +0.0 ends | ±0 ends |
| Stubs | demo One-Air-Max: dead ends of Cuprum that KiCad calls dangling too | KiCad 10 DRC | 0.00 ends | 0.00 ends | +0.0 ends | ±0 ends |
| Stubs | demo multichannel_mixer-unrouted: dead ends of Cuprum that KiCad calls dangling too | KiCad 10 DRC | 7.00 ends | 7.00 ends | +0.0 ends | ±0 ends |
| Stubs | demo ecc83-pp: dead ends of Cuprum that KiCad calls dangling too | KiCad 10 DRC | 0.00 ends | 0.00 ends | +0.0 ends | ±0 ends |
| Courtyard overlap | `Load`: overlapping pairs | KiCad 10 DRC | 0.00 pairs | 0.00 pairs | +0.0 pairs | ±0 pairs |
| Courtyard overlap | demo StickHub: overlapping pairs | KiCad 10 DRC | 45.00 pairs | 45.00 pairs | +0.0 pairs | ±0 pairs |
| Courtyard overlap | demo tinytapeout-demo: overlapping pairs | KiCad 10 DRC | 8.00 pairs | 8.00 pairs | +0.0 pairs | ±0 pairs |
| Courtyard overlap | demo RoyalBlue54L-Feather: overlapping pairs | KiCad 10 DRC | 11.00 pairs | 11.00 pairs | +0.0 pairs | ±0 pairs |
| Courtyard overlap | demo CM5_MINIMA_3: overlapping pairs | KiCad 10 DRC | 2.00 pairs | 2.00 pairs | +0.0 pairs | ±0 pairs |
| Differential pair length | `pairs`: the net that differs most of 2 | KiCad 10 DRC | 48.86 mm | 48.86 mm | -0.0 mm | ±0.01 mm |
| Differential pair length | `pairs_ok`: the net that differs most of 2 | KiCad 10 DRC | 40.86 mm | 40.86 mm | -0.0 mm | ±0.01 mm |
| Differential pair length | demo CM5_MINIMA_3: the net that differs most of 16 | KiCad 10 DRC | 55.40 mm | 55.41 mm | +0.0 mm | ±0.01 mm |
| Differential pair length | demo One-Air-Max: the net that differs most of 2 | KiCad 10 DRC | 11.78 mm | 11.78 mm | +0.0 mm | ±0.01 mm |
| Voltage budget | `budget` with remote sense: what the 5 V load loses | ngspice | 69.66 mV | 69.73 mV | +0.1 % | ±3 % |
| Voltage budget | `budget` without remote sense: what the 5 V load loses | ngspice | 119.23 mV | 119.38 mV | +0.1 % | ±3 % |
| Power tree | `tree`: current into +12V | ngspice | 0.37 A | 0.37 A | +0.0 % | ±0.1 % |
| Power tree | `tree`: current of +5V | ngspice | 0.81 A | 0.80 A | -0.0 % | ±0.1 % |
| Power tree | `tree`: current of +3V3 | ngspice | 0.30 A | 0.30 A | +0.0 % | ±0.1 % |
| Power tree | `tree`: power of U1 (buck) | ngspice | 0.45 W | 0.45 W | +0.0 % | ±0.1 % |
| Power tree | `tree`: power of U2 (linear) | ngspice | 0.54 W | 0.54 W | +0.0 % | ±0.1 % |
| Resistor power | 20 mohm in series with a 2 A load | ngspice | 0.08 W | 0.08 W | -0.0 % | ±0.1 % |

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

Many θJA are off by more than the ±15 % allowed, which was set before the first run. Cuprum's default constants were
not changed to fit anything. Treat a junction temperature in still air as an estimate: on boards like these from about 20 %
too cool to 60 % too hot.

- `AN-1028`: [Fairchild/onsemi AN-1028, SOT-223 power MOSFET, fig. 3 (top copper curve), sections 3 and 5, appendix B](https://www.onsemi.com/pub/Collateral/AN-1028.pdf). Measured. Assumed here: power 1 W (not stated); the drawing says 1 oz, the text 2 oz (2 oz used); the tracks from the pads to their holes, drawn as lines, taken 0.25 mm wide.
- `AN-1026`: [Fairchild/onsemi AN-1026, SuperSOT-6 power MOSFET, fig. 3 (top copper, single device), sections 3 and 5, appendix B](https://www.onsemi.com/pub/Collateral/AN-1026.pdf). Measured. Assumed here: power 0.5 W (not stated); 2 oz as in the text; the tracks from the pads to their holes, drawn as lines, taken 0.25 mm wide.
- `LM1117`: [TI LM1117 datasheet SNOS412Q, table 9-2 (SOT-223), figures 9-15, 9-17, 9-18; thermal information](https://www.ti.com/lit/ds/symlink/lm1117.pdf). Measured. Assumed here: power 1 W (not stated); board and tracks of AN-1028, which it refers to; 1 oz as its figures say; θJB 10.4 and θJC(top) 42.5 K/W of the present part, newer than the table.
- `64AN140E`: [ROHM 64AN140E Rev.001, TO-252, JESD51 boards: tables of sections 2-2 to 2-4, figures 3-1-1-1 and 3-1-2-1](https://fscdn.rohm.com/en/products/databook/applinote/ic/power/linear_regulator/to252_thermal_resistance_information_an-e.pdf). Manufacturer's value, measured or simulated not said. Assumed here: power 1 W; θJC is not in this note: 3 K/W to the tab, the value of the TO252-3/5 in ROHM's BDxxC0A datasheet (TSZ02201-0T2T0AN00030-1-2 Rev.004, page 7, https://www.farnell.com/datasheets/2296809.pdf); values of the curves read from their vector drawing (±1 K/W).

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

## Geometry against KiCad's DRC

`tests/validation/geometry.py` asks `kicad-cli pcb drc` the same question with its own rules, on the same zone fill. The demo
boards are the ones KiCad installs; their rows are left out where they are not there. What the two define differently is
not compared, or is prepared so that it means the same:

- Clearance: gaps with pour on both sides are not asked (on `Load` KiCad says 0.713 and 0.741 mm between two fills made
  0.700 mm apart, which is the clearance of the zone and what Cuprum measures); footprint and pad local clearances are removed from the copy (no rule judges such a pad). The columns of
  IPC-2221 for exposed copper and terminations have no counterpart in KiCad: only the distances are compared.
- Creepage: KiCad 10.0.9 measures on one face at a time (no path over an edge or the wall of a slot), counts floating copper
  between the two sides as insulation or finds no path (IEC 60664-1 subtracts it), and its minimum groove width had no
  effect on the result (it does not bridge a slot of 0.8 mm at 1 mm). No comparison covers those three.
- Thermal reliefs: KiCad also counts tracks that leave the pad as spokes (the copy has no tracks), and pour that enters half
  the gap without reaching the pad (the two such pads of `Load` are left out). Pads it only reports for an isolated island are
  left out.
- Mask bridges: only openings that do not touch; KiCad lists at most 199.
- Stubs: one direction only. KiCad also reports vias, and tracks of a fraction of a millimetre hidden under other copper,
  which Cuprum leaves to it.
- Differential pairs: lengths of two-pad nets, without pad-to-die length and via height, which KiCad adds by default and
  Cuprum does not. The uncoupled length is defined differently (KiCad counts whatever does not run parallel, the fan-out at
  the pads included; Cuprum what is farther than the usual gap of the pair): on `pairs` KiCad gives 20.9 mm, Cuprum 20.0 mm,
  and on short pairs the two differ by several millimetres. It is not compared.

Without a reference tool: copper slivers (KiCad's sliver test looks for sharp spikes with its own fixed tolerances and
found none of the narrow copper made for it), acid traps, the reference plane checks (return path, plane edge, plane
changes), decoupling distance, hot loop, switch node proximity, return under sensing, polarity marks, fiducials, test
points, mechanics. Silkscreen to pad and drill to copper are KiCad's own DRC run with the rules of the fab, so there is
nothing to compare them against; the distances of those rules are the fabs' and are not checked here.

## Circuits against ngspice

`tests/validation/spice.py` writes the netlist of each board from its dimensions: rho L / (w t) for the copper strips,
behavioural sources for the regulators. It checks the arithmetic and the bookkeeping of the budget and the power tree, with
the same assumptions (converter efficiency, currents as declared). The power of a resistor is I² R of the current declared
or propagated through it; a resistor that only has a voltage across it (from a rail to ground) gets no power at all.
