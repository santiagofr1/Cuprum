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
| Thermal | 3D FEM, small heated area | 3 | 1 | 4.7 % | 5.6 % |
| Thermal | plate correlations | 9 | 0 | 4.2 % | 6.1 % |
| Thermal | θJA of AN-1028 | 5 | 5 | 48.7 % | 58.0 % |
| Thermal | θJA of LM1117 | 5 | 0 | 8.2 % | 12.4 % |
| Thermal | θJA of AN-1026 | 5 | 5 | 45.2 % | 58.2 % |
| Thermal | θJA of 64AN140E | 9 | 2 | 8.6 % | 17.9 % |
| Thermal | θJA of SLVAE85A | 7 | 5 | 19.8 % | 29.9 % |
| Thermal | θJA of AN-1520 | 8 | 8 | 22.1 % | 28.0 % |
| Thermal | θJA of AN50019 | 12 | 0 | 5.0 % | 9.3 % |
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
| Thermal | `heat` under the part, F.Cu | 3D FEM (scikit-fem) | 27.28 K | 27.36 K | +0.1 K | ±1 K |
| Thermal | `heat` under the part, B.Cu | 3D FEM (scikit-fem) | 16.47 K | 16.46 K | -0.0 K | ±1 K |
| Thermal | `heat` on its pour, F.Cu | 3D FEM (scikit-fem) | 18.46 K | 18.72 K | +0.3 K | ±1 K |
| Thermal | `heat` on its pour, B.Cu | 3D FEM (scikit-fem) | 15.31 K | 15.38 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, F.Cu | 3D FEM (scikit-fem) | 12.77 K | 12.84 K | +0.1 K | ±1 K |
| Thermal | `heat` outside the pour, B.Cu | 3D FEM (scikit-fem) | 13.36 K | 13.40 K | +0.0 K | ±1 K |
| Thermal | 7 x 7 mm pad on a bare board | 3D FEM, small heated area | 150.82 K | 156.27 K | +3.6 % | ±5 % |
| Thermal | 5 x 5 mm pad on a bare board | 3D FEM, small heated area | 202.48 K | 212.24 K | +4.8 % | ±5 % |
| Thermal | 2.5 x 2.5 mm pad on a bare board | 3D FEM, small heated area | 353.85 K | 333.86 K | -5.6 % | ±5 % (**outside**) |
| Thermal | convection, 50 mm square plate, face up | plate correlations | 10.85 W/m²K | 10.50 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 50 mm square plate, face down | plate correlations | 5.43 W/m²K | 5.25 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 50 mm square plate, vertical, mean of both faces | plate correlations | 8.38 W/m²K | 7.87 W/m²K | -6.1 % | ±10 % |
| Thermal | convection, 100 mm square plate, face up | plate correlations | 9.12 W/m²K | 8.83 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 100 mm square plate, face down | plate correlations | 4.56 W/m²K | 4.41 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 100 mm square plate, vertical, mean of both faces | plate correlations | 7.05 W/m²K | 6.62 W/m²K | -6.1 % | ±10 % |
| Thermal | convection, 150 mm square plate, face up | plate correlations | 8.24 W/m²K | 7.98 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 150 mm square plate, face down | plate correlations | 4.12 W/m²K | 3.99 W/m²K | -3.3 % | ±10 % |
| Thermal | convection, 150 mm square plate, vertical, mean of both faces | plate correlations | 6.37 W/m²K | 5.98 W/m²K | -6.1 % | ±10 % |
| Thermal | SOT-223 MOSFET, 0.066 in² top | θJA of AN-1028 | 86.20 K/W | 136.18 K/W | +58.0 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.3 in² top | θJA of AN-1028 | 59.80 K/W | 84.16 K/W | +40.7 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.53 in² top | θJA of AN-1028 | 49.90 K/W | 70.17 K/W | +40.6 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 0.76 in² top | θJA of AN-1028 | 43.70 K/W | 64.94 K/W | +48.6 % | ±15 % (**outside**) |
| Thermal | SOT-223 MOSFET, 1 in² top | θJA of AN-1028 | 38.90 K/W | 60.59 K/W | +55.8 % | ±15 % (**outside**) |
| Thermal | SOT-223 LM1117, 0.066 in² top | θJA of LM1117 | 123.00 K/W | 138.23 K/W | +12.4 % | ±15 % |
| Thermal | SOT-223 LM1117, 0.3 in² top | θJA of LM1117 | 84.00 K/W | 90.95 K/W | +8.3 % | ±15 % |
| Thermal | SOT-223 LM1117, 0.53 in² top | θJA of LM1117 | 75.00 K/W | 79.17 K/W | +5.6 % | ±15 % |
| Thermal | SOT-223 LM1117, 0.76 in² top | θJA of LM1117 | 69.00 K/W | 74.48 K/W | +7.9 % | ±15 % |
| Thermal | SOT-223 LM1117, 1 in² top | θJA of LM1117 | 66.00 K/W | 70.67 K/W | +7.1 % | ±15 % |
| Thermal | SuperSOT-6, 0.01 in² top | θJA of AN-1026 | 144.20 K/W | 228.16 K/W | +58.2 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.05 in² top | θJA of AN-1026 | 117.90 K/W | 173.07 K/W | +46.8 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.1 in² top | θJA of AN-1026 | 107.00 K/W | 155.26 K/W | +45.1 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.25 in² top | θJA of AN-1026 | 92.80 K/W | 127.54 K/W | +37.4 % | ±15 % (**outside**) |
| Thermal | SuperSOT-6, 0.4 in² top | θJA of AN-1026 | 85.40 K/W | 118.30 K/W | +38.5 % | ±15 % (**outside**) |
| Thermal | TO-252, JESD51 1 layer, 49 mm² top | θJA of 64AN140E | 132.20 K/W | 130.59 K/W | -1.2 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 300 mm² top | θJA of 64AN140E | 62.00 K/W | 59.17 K/W | -4.6 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 600 mm² top | θJA of 64AN140E | 46.70 K/W | 45.78 K/W | -2.0 % | ±15 % |
| Thermal | TO-252, JESD51 1 layer, 1200 mm² top | θJA of 64AN140E | 35.00 K/W | 37.68 K/W | +7.6 % | ±15 % |
| Thermal | TO-252, 2 layers with vias, 100 mm² bottom | θJA of 64AN140E | 89.90 K/W | 89.56 K/W | -0.4 % | ±15 % |
| Thermal | TO-252, 2 layers with vias, 600 mm² bottom | θJA of 64AN140E | 53.80 K/W | 45.43 K/W | -15.6 % | ±15 % (**outside**) |
| Thermal | TO-252, 2 layers with vias, 1200 mm² bottom | θJA of 64AN140E | 43.10 K/W | 35.36 K/W | -17.9 % | ±15 % (**outside**) |
| Thermal | TO-252, 2 layers with vias, 5505 mm² bottom | θJA of 64AN140E | 30.60 K/W | 26.03 K/W | -15.0 % | ±15 % |
| Thermal | TO-252, JESD51 2s2p (4 layers) | θJA of 64AN140E | 23.20 K/W | 20.09 K/W | -13.4 % | ±15 % |
| Thermal | TPS745 (WSON 2x2), 1S0P | θJA of SLVAE85A | 168.89 K/W | 161.05 K/W | -4.6 % | ±15 % |
| Thermal | TPS7B82 (TO-252), 1S0P | θJA of SLVAE85A | 91.18 K/W | 78.46 K/W | -13.9 % | ±15 % |
| Thermal | TLV755P (SOT-23), 1S0P | θJA of SLVAE85A | 227.42 K/W | 173.78 K/W | -23.6 % | ±15 % (**outside**) |
| Thermal | TPS7B82 (TO-252), internally disconnected | θJA of SLVAE85A | 46.15 K/W | 32.35 K/W | -29.9 % | ±15 % (**outside**) |
| Thermal | TPS7B82 (TO-252), JEDEC high-K | θJA of SLVAE85A | 31.89 K/W | 23.99 K/W | -24.8 % | ±15 % (**outside**) |
| Thermal | TPS7B82 (TO-252), thermally enhanced | θJA of SLVAE85A | 26.78 K/W | 22.76 K/W | -15.0 % | ±15 % (**outside**) |
| Thermal | TPS7B82 (TO-252), thermally saturated | θJA of SLVAE85A | 26.24 K/W | 19.30 K/W | -26.4 % | ±15 % (**outside**) |
| Thermal | LM2652, Ideal board, 0.5 W | θJA of AN-1520 | 27.70 K/W | 19.94 K/W | -28.0 % | ±15 % (**outside**) |
| Thermal | LM2652, Ideal board, 1 W | θJA of AN-1520 | 26.70 K/W | 19.23 K/W | -28.0 % | ±15 % (**outside**) |
| Thermal | LM2652, Ideal board, 1.5 W | θJA of AN-1520 | 25.90 K/W | 18.80 K/W | -27.4 % | ±15 % (**outside**) |
| Thermal | LM2652, Ideal board, 2 W | θJA of AN-1520 | 25.50 K/W | 18.48 K/W | -27.5 % | ±15 % (**outside**) |
| Thermal | LM2652, Real#3 board, 0.5 W | θJA of AN-1520 | 26.40 K/W | 22.29 K/W | -15.6 % | ±15 % (**outside**) |
| Thermal | LM2652, Real#3 board, 1 W | θJA of AN-1520 | 25.90 K/W | 21.56 K/W | -16.8 % | ±15 % (**outside**) |
| Thermal | LM2652, Real#3 board, 1.5 W | θJA of AN-1520 | 25.40 K/W | 21.11 K/W | -16.9 % | ±15 % (**outside**) |
| Thermal | LM2652, Real#3 board, 2 W | θJA of AN-1520 | 25.00 K/W | 20.78 K/W | -16.9 % | ±15 % (**outside**) |
| Thermal | LFPAK33, FR4 1 layer | θJA of AN50019 | 48.00 K/W | 43.52 K/W | -9.3 % | ±15 % |
| Thermal | LFPAK33, FR4 2 layer | θJA of AN50019 | 41.00 K/W | 38.00 K/W | -7.3 % | ±15 % |
| Thermal | LFPAK33, FR4 4 layer | θJA of AN50019 | 36.00 K/W | 34.99 K/W | -2.8 % | ±15 % |
| Thermal | LFPAK56, FR4 1 layer | θJA of AN50019 | 42.00 K/W | 39.47 K/W | -6.0 % | ±15 % |
| Thermal | LFPAK56, FR4 2 layer | θJA of AN50019 | 36.00 K/W | 34.68 K/W | -3.7 % | ±15 % |
| Thermal | LFPAK56, FR4 4 layer | θJA of AN50019 | 34.00 K/W | 32.19 K/W | -5.3 % | ±15 % |
| Thermal | LFPAK88, FR4 1 layer | θJA of AN50019 | 36.00 K/W | 36.77 K/W | +2.1 % | ±15 % |
| Thermal | LFPAK88, FR4 2 layer | θJA of AN50019 | 32.00 K/W | 32.60 K/W | +1.9 % | ±15 % |
| Thermal | LFPAK88, FR4 4 layer | θJA of AN50019 | 30.00 K/W | 30.52 K/W | +1.7 % | ±15 % |
| Thermal | CCPAK1212, FR4 1 layer | θJA of AN50019 | 32.00 K/W | 34.93 K/W | +9.2 % | ±15 % |
| Thermal | CCPAK1212, FR4 2 layer | θJA of AN50019 | 30.00 K/W | 31.36 K/W | +4.5 % | ±15 % |
| Thermal | CCPAK1212, FR4 4 layer | θJA of AN50019 | 28.00 K/W | 29.65 K/W | +5.9 % | ±15 % |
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
| Differential pair length | demo CM5_MINIMA_3: the net that differs most of 16 | KiCad 10 DRC | 55.41 mm | 55.42 mm | +0.0 mm | ±0.01 mm |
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
  heated area not much wider than the board is thick, Cuprum still differs: 6 % low for a 2.5 mm pad on bare 1.6 mm FR4,
  4 % to 5 % high for pads of 5 and 7 mm. The plate correlations check the convection coefficient of an evenly heated plate,
  not of a hot spot on a board. Radiation is the exact formula with the emissivity of the settings.
- `[[measurements]]` and `cuprum calibrate` compare and fit the coefficients against a board. The fit is tested against made-up
  measurements, of Cuprum itself and of the 3D model under the same convection law, never against a real board.

## Against published boards: the thermal results are not validated

Many θJA are off by more than the ±15 % allowed, which was set before the first run. Cuprum's default constants were
not changed to fit anything. Treat a junction temperature in still air as an estimate: on boards like these from about 30 %
too cool to 60 % too hot.

- `AN-1028`: [Fairchild/onsemi AN-1028, SOT-223 power MOSFET, fig. 3 (top copper curve), sections 3 and 5, appendix B](https://www.onsemi.com/pub/Collateral/AN-1028.pdf). Measured. Assumed here: power 1 W (not stated); the drawing says 1 oz, the text 2 oz (2 oz used); the tracks from the pads to their holes, drawn as lines, taken 0.25 mm wide.
- `AN-1026`: [Fairchild/onsemi AN-1026, SuperSOT-6 power MOSFET, fig. 3 (top copper, single device), sections 3 and 5, appendix B](https://www.onsemi.com/pub/Collateral/AN-1026.pdf). Measured. Assumed here: power 0.5 W (not stated); 2 oz as in the text; the tracks from the pads to their holes, drawn as lines, taken 0.25 mm wide.
- `LM1117`: [TI LM1117 datasheet SNOS412Q, table 9-2 (SOT-223), figures 9-15, 9-17, 9-18; thermal information](https://www.ti.com/lit/ds/symlink/lm1117.pdf). Measured. Assumed here: power 1 W (not stated); board and tracks of AN-1028, which it refers to; 1 oz as its figures say; θJB 10.4 and θJC(top) 42.5 K/W of the present part, newer than the table.
- `64AN140E`: [ROHM 64AN140E Rev.001, TO-252, JESD51 boards: tables of sections 2-2 to 2-4, figures 3-1-1-1 and 3-1-2-1](https://fscdn.rohm.com/en/products/databook/applinote/ic/power/linear_regulator/to252_thermal_resistance_information_an-e.pdf). Manufacturer's value, measured or simulated not said. Assumed here: power 1 W; θJC is not in this note: 3 K/W to the tab, the value of the TO252-3/5 in ROHM's BDxxC0A datasheet (TSZ02201-0T2T0AN00030-1-2 Rev.004, page 7, https://www.farnell.com/datasheets/2296809.pdf); values of the curves read from their vector drawing (±1 K/W).
- `AN-1520`: [TI AN-1520 (SNVA183B), LM2652 on four layer 2.65 x 3.4 in boards of 2/1/1/2 oz: table 2, still air](https://www.ti.com/lit/an/snva183b/snva183b.pdf). Measured. Assumed here: board 1.6 mm, flat; ambient 22 °C (the note says 20 to 25); the layouts only as photographs: exposed pad 3 x 5.5 mm with 3 x 7 vias of 0.2 mm, more ground vias of 0.46 mm past the ends of the package, inner planes full, cross hatch of 50 % on a 2 mm pitch, pins not wired; θJB 2 and θJC(top) 20 K/W (not in the note); emissivity of a solder mask, though the Ideal board has none.
- `AN50019`: [Nexperia AN50019, LFPAK MOSFETs on 70 x 50 x 1.6 mm boards with 1 in² planes of 70 µm: table 2, still air](https://assets.nexperia.com/documents/application-note/AN50019.pdf). Measured. Assumed here: power 1 W (not stated; 0.5 to 2 W moves θJA by up to 10 %), flat, plane and part in the middle, vias of 0.3 mm on a 1.2 mm pitch over the whole plane, sizes of the mounting bases and bodies and θJB from the package family, not from a part number; LFPAK56D left out (which die is heated is not stated).
- `SLVAE85A`: [TI SLVAE85A, three LDOs on 76.2 mm (3 in) four layer boards: table B-1 (power, highest ambient before thermal shutdown), figures of appendix A](https://www.ti.com/lit/pdf/slvae85). Measured. Assumed here: board 1.6 mm with its layers evenly spaced (thickness not stated), flat in still air; the junction shuts down at the ambient of the 0 W point of the same row, and each case is its point of most power, at that ambient; copper read from the drawings (±0.15 mm), tracks 0.3 and 0.6 mm, without the wires soldered to the board; plating of 25 µm (the note says 17); θJB and θJC(top) of the present datasheets (TPS745 DRV 44.8 and 98.7, TPS7B82-Q1 KVU 9.9 and 39.9, TLV755P DBV JEDEC 64.4 and 118.4 K/W), heat under all the pads; other boards of the TO-252: planes 1 mm from the edge, 0.5 mm from the plated holes of the signals, 7 x 8 vias under the tab (7 x 10 on the last two), stitching vias of the last on a 6.35 mm staggered pitch.

What the numbers show, and what they do not:

- Against Fairchild and the TI LM1117 table Cuprum reads **high** (safe side): +41 % to +58 % on Fairchild's SOT-223, +37 % to
  +58 % on the SuperSOT-6, +6 % to +12 % against TI.
- Against the LFPAK boards of Nexperia, with a plain geometry and large footprints, every case is within tolerance
  (-9 % to +9 %).
- It reads **low** (unsafe side) against the TI LDO boards (-5 % to -30 %), the TI exposed pad TSSOP boards (-16 % to -28 %)
  and the large planes of ROHM (-15 % to -18 %).
- The references disagree among themselves: on the same test board and areas, TI measures 66 to 123 K/W and Fairchild 39 to
  86 K/W for a SOT-223. No single correction fits both.

Why each source is outside, and what would settle it:

- **AN-1028 and AN-1026** (safe side). The power is not stated (half to twice the assumed one moves θJA by up to 10 %), nor the
  track widths, and the LM1117 table of TI, nominally on the same areas, is 40 to 70 % higher than AN-1028. Settle: the power
  used and the whole layout, or a built board with a thermocouple at a known power.
- **ROHM** (2 cases, large planes). The note says neither whether its values are measured, nor θJC, nor the plating of the vias.
  Settle: those three.
- **SLVAE85A** (5 cases). θJA comes from the ambient at which the LDO shuts down in an oven switched off, ±2 °C, at up to
  180 °C; θJB is taken from the present datasheets (JEDEC boards); how the board sits in the oven and which pins carry heat
  are not said. With the heat of the exposed pad parts in that pad alone, the TPS745 goes from -5 % to +37 %, the 1S0P
  TO-252 from -14 % to +12 %, and the other TO-252 boards stay at -15 % to -24 %. Settle: the temperature of the board next
  to the part (thermocouple or infrared) at a known power and ambient, which separates junction to board from board to air.
- **AN-1520** (8 cases). Layouts only as photographs. The note's own finite element model of its "Real#3" board gives 20.7 K/W
  with emissivity 0.9 and 23.8 with 0.5, against 25 measured: with 0.9 it agrees with Cuprum (20.8 at 2 W), and with 0.5
  Cuprum reads -5 % to -9 % there, -18 % to -20 % on the "Ideal" board (which has no solder mask). Settle: the artwork, the vias and the emissivity of the
  boards, or the board temperature at a known power.

## Causes of the θJA differences, tried one at a time

Each row changes one thing and solves every case again (#155). The errors are the lowest and highest of each source in
percent, `=` where nothing changes, and "cases outside" counts those beyond ±15 %. None brings every case within the
tolerance. A change had to be physically justified and not make the unsafe side worse.

| Change | AN-1028 | LM1117 | AN-1026 | 64AN140E | SLVAE85A | AN-1520 | AN50019 | Cases outside | Why not |
|---|---|---|---|---|---|---|---|---|---|
| None | +41 to +58 | +6 to +12 | +37 to +58 | -18 to +8 | -30 to -5 | -28 to -16 | -9 to +9 | 25 |  |
| No thin slab under the heated face (as before #173) | +38 to +54 | +5 to +10 | +34 to +50 | -18 to +7 | -31 to -9 | -28 to -16 | -10 to +8 | 27 | not converged in the depth of the board: the thin slab was adopted |
| Convection length of the hot spot (cells over half the highest rise, side/4) | +29 to +47 | -2 to +3 | +29 to +46 | -22 to +2 | -32 to -10 | -30 to -18 | -13 to +5 | 28 | more unsafe; the air over a flat board flows in from its edges |
| Convection at the mean rise of each face, not of each cell | +52 to +72 | +13 to +20 | +47 to +68 | -14 to +13 | -30 to -2 | -28 to -16 | -6 to +14 | 25 | a hot spot would not lose more for being hotter |
| Full correlation 0.54 Ra^1/4 (3 % more convection) | +40 to +57 | +5 to +12 | +37 to +58 | -18 to +7 | -30 to -5 | -28 to -16 | -10 to +8 | 26 | more unsafe |
| Board vertical | +41 to +59 | +6 to +13 | +38 to +59 | -18 to +9 | -30 to -4 | -28 to -15 | -10 to +8 | 25 | the documents that say have it flat |
| FR4 0.3 W/mK along the board too | +62 to +112 | +17 to +50 | +56 to +116 | -13 to +39 | -26 to +11 | -28 to -15 | +4 to +29 | 36 | against the measured 0.8 |
| FR4 1.06 and 0.34 W/mK (the higher measured pair) | +31 to +51 | 0 to +4 | +30 to +42 | -21 to +3 | -33 to -10 | -28 to -16 | -14 to +3 | 27 | more unsafe |
| Emissivity 0.8 | +43 to +61 | +8 to +14 | +40 to +60 | -16 to +10 | -29 to -4 | -26 to -13 | -7 to +12 | 21 | no document states the finish of a solder mask |
| Emissivity 0.5 | +53 to +71 | +15 to +22 | +47 to +67 | -9 to +19 | -25 to -1 | -20 to -5 | +1 to +24 | 29 | the same; it would be a fitted constant |
| θJC of ROHM 6 K/W instead of 3 | = | = | = | -11 to +16 | = | = | = | 24 | no source for it |
| Fairchild tracks 0.15 mm wide | +42 to +63 | +6 to +16 | +40 to +73 | = | = | = | = | 26 | not given |
| Fairchild tracks 0.5 mm wide | +39 to +54 | +4 to +9 | +33 to +43 | = | = | = | = | 25 | the same |
| No package body over the part (its area cooled as bare board) | = | +7 to +14 | = | = | -29 to -4 | -28 to -15 | -9 to +9 | 24 | makes almost no difference |
| Heat of the TI WSON and TO-252 into the exposed pad only, not the signal pins too | = | = | = | = | -24 to +37 | = | = | 26 | the lead frame is not in any document |
| Via plating 17 µm instead of 25 µm | = | = | = | -14 to +8 | -29 to -4 | -25 to -13 | -9 to +9 | 18 | stated by TI SLVAE85A only; see below |

The plating is the one change that only warms (less copper in the vias) and takes cases into tolerance: -16 % and -18 % of ROHM
become -13 % and -15 %, and the "Real#3" board of AN-1520 -13 % to -14 %. It was not adopted: only SLVAE85A states 17 µm (0.5 oz), Nexperia
states 25 µm, ROHM and AN-1520 say nothing, and the same value enters the voltage drop of every via. The rebuilt SLVAE85A
boards keep the 25 µm chosen before their first run; 17 µm moves them by less than 2 points.

The cells around the pads of a heated part are refined and the slab under them is thin (#173), so these numbers no longer
depend much on the grid: on the SuperSOT-6, the SOT-223 and the TO-252 boards the default is within 2 % of a uniform grid of
0.125 mm, and slabs of 0.05 mm all through move θJA by less than 4 %. Before, on a part smaller than a cell it read up to
20 % cooler than finely meshed, and up to 38 K cooler on a small diode of `Load`; with thick slabs, up to 13 points of θJA.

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
