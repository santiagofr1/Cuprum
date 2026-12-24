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
| Clearance by voltage | KiCad 10 DRC | 7 | 0.0 pairs | 0.0 pairs |
| Creepage | KiCad 10 DRC | 11 | 0.0 mm | 0.0 mm |
| Thermal reliefs | KiCad 10 DRC | 7 | 0.0 pads | 0.0 pads |
| Solder mask bridges | KiCad 10 DRC | 4 | 0.0 pairs | 0.0 pairs |
| Stubs | KiCad 10 DRC | 6 | 0.0 ends | 0.0 ends |
| Courtyard overlap | KiCad 10 DRC | 5 | 0.0 pairs | 0.0 pairs |
| Differential pair length | KiCad 10 DRC | 4 | 0.0 mm | 0.0 mm |
| Voltage budget | ngspice | 2 | 0.1 % | 0.1 % |
| Power tree | ngspice | 5 | 0.0 % | 0.0 % |
| Resistor power | ngspice | 1 | 0.0 % | 0.0 % |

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
  against padne, a finite element one. Both run here with the same resistivity and plating.
- kicad-irdrop joins the layers only at vias. The plated holes of capacitors, diodes and connectors conduct too, so its copy of the
  board gets a via in each one, except at the ends of the case, where it feeds every layer already. Without them its drop in the GND plane of `Load` comes out 8 % higher than Cuprum's.
- The 3D model has the same materials and a fixed 10 W/m²K on both faces. It checks conduction and spreading, **not** the
  convection and radiation coefficients, which are textbook correlations applied to each cell at its own temperature: a real
  board in still air can be several degrees off. `[[measurements]]` and `cuprum calibrate` compare and fit them against a
  board; the fit itself is only tested with made-up measurements, never against a real board.
- Not covered yet: temperature of vias under a part and inner layers. The checks on geometry and circuits are below.

## Geometry against KiCad's DRC

`tests/validation/geometry.py` asks `kicad-cli pcb drc` the same question with its own rules, on the same zone fill. The demo
boards are the ones KiCad installs; their rows are left out where they are not there. What the two define differently is
not compared, or is prepared so that it means the same:

- Clearance: gaps with pour on both sides are not asked (on `Load` KiCad says 0.713 and 0.741 mm between two fills made
  0.700 mm apart, which is the clearance of the zone and what Cuprum measures); footprint and pad local clearances are removed from the copy (no rule judges such a pad). The columns of
  IPC-2221B for exposed copper and terminations have no counterpart in KiCad: only the distances are compared.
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
