# Test boards of Cuprum

Every board here is written by `python tests/boards/generate.py` (pure Python, no pcbnew; the output is deterministic, so two runs
give the same bytes and `tests/test_boards.py` checks that the committed files are the generated ones). Do not edit the files by
hand: change `boardgen/` and generate again. Libraries live in `Libs/` (`Test.kicad_sym`, `Test.pretty`) and every project reaches them
through `${KIPRJMOD}/../Libs/...` under the nickname `Test`.

Each small board shows one defect and has a healthy twin `<name>_ok`; the number it must give is computed next to it in
`boardgen/cases.py` (`EXPECTED`) from its dimensions.

| board | defect | what Cuprum must say |
| --- | --- | --- |
| `clearance` | tracks of a 60 V net and of GND 0.10 mm apart under mask | `voltage.clearance` fails: IPC-2221B B4 asks 0.13 mm; the twin (0.25 mm) passes |
| `no_volts` | exposed pads of two power nets with no voltage declared | `voltage.clearance` is not a pass and names both nets; the twin declares 12 V and passes |
| `hv_resistor` | a 3.3 V net fed from the 60 V rail through 10k | warning "/TAP is declared at 3.3 V but can reach 60 V"; the twin declares 60 V |
| `kelvin` | 20 mohm shunt, 10 A; the low side sense tap sits 10 mm down a 5 mm wide return strip | error of rho L / (w t) I over I R (about 2.5 %); the twin taps at the shunt pads (below 0.5 %) |
| `flyback` | diode and capacitor between +12V and a switched net | 12 V across both; the twin declares the net `moves_with` +12V: 0 V |
| `multi_unit` | the three unit symbol embedded in the schematic differs from the library | one ERC finding "reported 3 times"; the twin has none |
| `corners` | one 90 degree corner and one acute angle | `integrity.angles` counts one of each; the twin has 45 degree bends |
| `stackup` | no stackup block in the board file | `integrity.stackup` warns for both copper layers; the twin has a 70 um / 1.6 mm stackup |
| `relief` | two 3 x 3 mm pads take 8 A through thermal reliefs of 4 spokes of 0.3 mm; a ground pad with the pour on one side only | `current.reliefs` fails: the spokes carry 6.6 A (IPC-2221), 1.21 x, on both pads, and warns that the ground pad has 1 spoke of 2; the twin (1 mm spokes, pour all round) passes at 0.5 x |
| `creepage` | a mains net 4 mm from a SELV net, reinforced insulation at 250 V r.m.s. | `voltage.creepage` fails: IEC 60664-1 asks 5 mm along the surface (the 4 mm through the air are enough, 3 mm needed); the twin has a 1.2 x 8 mm slot between them and the creepage, around its end, is 6.9 mm |
| `split` | a clock track over a 1 mm slot of the ground plane | `emc.returnpath` finds one gap of 1 mm; the twin (no slot) passes |
| `plane_edge` | a clock track 0.2 mm inside the edge of its plane | `emc.planeedge` measures the stretch under 0.5 mm; the twin (1.85 mm) passes |
| `layer_change` | a clock via from F.Cu to B.Cu with the nearest ground pin 20 mm away | `emc.layerchange` warns; the twin has a ground via 1.5 mm from it |
| `stubs` | an 8 mm branch to a test point and a 6 mm dead end on a clock | `emc.stubs` reports the branch and leaves the dead end to the DRC (both without `kicad-cli`); the twin has a 2 mm branch |
| `pairs` | one net of a pair takes a 4 mm deep detour | `emc.pairs` warns of 8 mm of length difference and 20 mm uncoupled; the twin passes |
| `ground_return` | the grounds of two sensing parts 30 mm apart on the strip that 8 A and 2 A loads return through, their tracks crossing under it | `current.return` warns: rho L / (w t) I, 13.3 mV (11.8 of the motor, 1.5 of the fan), and all 10 A under the sensing area; the twin grounds them on a spur from one point |
| `strip` | none: a 100 x 10 mm strip between full width pads, 10 A | drop rho L / (w t) I within 3 % |
| `plane` | none: a 135 x 135 mm plane (one square) with 20 A, big enough for the conjugate gradient solver | drop rho / t I within 3 % |
| `tree` | none: 12 V, a buck to 5 V with its inductor, a linear regulator to 3.3 V, loads on 5 V and 3.3 V | the current into each regulator and what it dissipates, from the loads up |
| `budget` | none: a 5 V load fed over two 10 mm strips joined by a link and returned over a 5 mm strip, with remote sense points | the voltage at the load from rho L / (w t) I, I R and the accuracy, within 2 % of each drop; it fails a 2 % tolerance without remote sense and passes with it |
| `heat` | none: 1 W in a 5 mm pad on a 30 x 30 mm pour over a ground plane | temperatures within 1 K of a 3D finite element model |

## Load

An electronic load of 14.5 A / 60 V: two MOSFETs in linear mode (Q1, Q2), a 20 mohm shunt each (R5, R41), an op-amp control loop,
over-current and over-temperature comparators, a 16 bit ADC (U3), a fan driver and a 12 V -> 5 V -> 3.3 V supply (U16, U5). The
circuits are the usual datasheet ones (MP2307 buck with its 0.925 V reference divider, TL431 reference, AMS1117 linear regulator,
LM393 open collector comparators, INA180 current sense amplifier, ADS1115 on I2C with 4k7 pull-ups); the values are plausible,
not a design to build. The silkscreen outlines of its
test footprints cross their pads: the project ignores that in the DRC, and Fab rules and Acid traps report what the fab
would. The copper is made by hand where it matters (the 60 V band on both layers, the shunt pours, the switch
node) and by the grid router of `boardgen/router.py` elsewhere. There is no stackup block, no `cuprum.toml` (the tests write their
own) and the outline is 120 x 90 mm.

Deliberate defects (everything else is clean: kicad-cli reports no DRC violation, no unconnected item and no schematic parity issue,
and the only ERC findings are the first two below):

- `U7` and `D6`: the copy of the symbol embedded in the schematic differs from the library (`lib_symbol_mismatch`; three times for the
  three units of U7).
- net `GND` also carries a local label `SN1` (`multiple_net_names`: "Both GND and SN1 are attached to the same items").
- `C13` sits more than 3 mm of copper away from `U3.8`; the other five supply pins have their capacitor within 1.5 mm.
- the control loop of `R41` (sense pin `R42.2`) takes its ground from the far side of the plane: an error of about 10 % of the
  shunt drop. The loop of `R5` (`R12.2`) returns next to its shunt and stays below 0.5 %. `R13` and `R46` feed an average, against
  a far ground too.
- the exposed pad of `U16` has no vias and no copper behind it; there is no stackup; there are no fiducials; `+5VA` has no test
  point; a few tracks have 90 degree corners.

The two shunts have the same pads, copper and power on purpose, so their temperatures must agree: that is how the copper lost
by the rasterizer inside the hole of a plane was found.

Other roles the boards give to the checks: `U16` is a switching regulator (in `+12V`, out `+5V`), `U5` a linear one; `Net-(U16-SW)` is
the switching node; `/SENSE_P` can reach 60 V through `R17`; `U7` and `U4` are the parts whose outputs are open collector or a shunt
reference; the `Cable` sheet holds `J10`.

## Adding a case

1. Write a function in `boardgen/cases.py` that returns a `Project`, plus its healthy twin `<name>_ok`, and add both to `CASES`.
   Copper that matters is laid by hand (`track`, `zone`); `autoroute = True` joins the rest.
2. Compute the expected number from the dimensions in `<name>_expected()`, not from what Cuprum answers.
3. `.venv/bin/python tests/boards/generate.py`, then add the test in `tests/test_boards.py` and a row in the table above.
4. `test_board_is_clean` runs the KiCad ERC and DRC on it: the only findings allowed are the ones the board is made to show.

`Load` takes its tracks from `boardgen/load_routes.json`; moving a part or renaming a net means editing that file too, and the
generator stops when a pad is left without copper.
