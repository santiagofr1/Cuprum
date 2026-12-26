# Filling a cuprum.toml

For agents (and people) that write the settings of a KiCad project for Cuprum. To work on Cuprum itself, read
[CONTRIBUTING.md](CONTRIBUTING.md) instead.

## What Cuprum needs

A KiCad 10 project: the board (`.kicad_pcb`) and, for almost everything, the schematic (`.kicad_sch`) with `kicad-cli`
to read it. From them it infers net kinds, voltages by name, regulators and copper thickness. What it cannot infer is in
`cuprum.toml`, next to the `.kicad_pro`: currents, voltages that no name says, powers, thermal resistances, limits.
When a folder holds several projects each one has its own `<name>.cuprum.toml`; `list` says which file is read.
The file holds only declared values: do not copy into it what `list` already says.

## Rules

1. **Never invent a value.** Every number comes from a datasheet, the schematic or the user. When you do not have it, leave
   the key out and tell the user which one is missing and where it could be found. A missing value is reported by
   Cuprum; a made up one gives a result that looks checked and is not.
2. **Everything you write is marked as proposed**: name each key you set in the `proposed` list of its table. It is used
   like a declared value and shown apart until the user confirms it. In `[[currents]]` only `injections` and `fault_amps`
   can be marked.
3. Never remove or change a value the user wrote without being asked, and never take their keys out of `proposed` or
   put them in.
4. Do not add `[[accept]]` entries to make a finding go away.
5. Never trust the rules of a project (`cuprum trust`, or the web page): they are programs, and only the user decides to run
   them. Report them as not run. See [docs/RULES.md](docs/RULES.md).
6. Tell the user, for each value, where it comes from (datasheet, page or figure).

## Through MCP

With the `cuprum` MCP server (`cuprum mcp`, see the README) the same work is done with tools: `open_project`, `get_settings`
(every value as `[value, source]`), `propose_current`, `set_settings` (marks what it writes as proposed by itself),
`run_checks`, `get_findings`, `get_map`, `get_report`, `compare_runs`, `resistance`. The rules above
hold. Accepting a finding is left to the person: no tool does it.

## Workflow

Run these from the Cuprum folder. `./cuprum.sh` takes the same arguments as `python -m cuprum`, and with `--docker` needs
no KiCad.

1. **List** the board: `python -m cuprum list <project>` prints JSON with the `layers`, every net with its pads (and
   pin functions) and its inferred `kind` and `v_max`, the parts with their value, datasheet link and symbol fields, the
   regulators, fuses and copper thickness. Each inferred value has a `source` and a `why`.
   If the project has a KiPI setup (`<board>.kipi-setup.yml`), `python -m cuprum import-kipi <project> FILE` writes its power tree as proposed
   values, keeping what the file already says, and lists what it could not translate. Check those values like your own.
2. **Read the datasheets** of the parts that matter: sources, regulators, loads, transistors, shunts, connectors.
   When the project has extractions of the kicad-happy `datasheets` skill (`datasheets/extracted/`),
   `python -m cuprum import-datasheets <project>` writes the ratings they hold as proposed values, each with its page in
   `cite`, keeping every value the file or a symbol field already gives. A part is matched by its `MPN` field (or its
   value) and the `mpn` of the extraction. It does not import SOA: the format has none.
3. **Write** `cuprum.toml`, every value in `proposed`.
4. **Validate**: `python -m cuprum validate <project>`. Neither it nor `list` changes the project (only `kicad-cli`
   may leave its local `.kicad_prl`). It exits with 1 on errors, printed as
   `path: message`, including those of the power tree; `Not computed` lists what has no data and does not fail.
5. **Run**: `python -m cuprum run <project>`. It exits with 1 when a check fails and with 2 when it could not run; `--format json` prints
   the results as one document.
6. **Read the results** and report them, with what was not evaluated.

## Currents: two ways

- **Power tree** (preferred for supplies): declare `[sources]` and `[loads]`; regulators of the schematic are found, and
  the current of every net is worked out from the loads up.
- **`[[currents]]`**: one DC case by hand on one net, for what the tree does not cover (a motor path, a discharge). The
  injections add up to 0. A case on a net that the tree also computes **adds to it**: do not declare the same current twice.

A pad is written `REF.NUMBER`. All the pads of one list are on one net. Lengths are in millimetres.

## Keys

Unknown keys are errors for `validate`. Where Cuprum can take a value from a symbol field instead, the field is
`Cuprum_P` (W), `Cuprum_Vmax` (rated V), `Cuprum_I` (A), `Cuprum_Tmax` (°C), `Cuprum_ThetaJB` (K/W), `Cuprum_ThetaJC` (K/W), `Cuprum_R` (Ω),
`Cuprum_Height` (height of the part, mm) or `Cuprum_Heatsink` (`true`); the toml wins over the field.

<!-- keys: generated by `python -m cuprum.schema_doc AGENTS.md`, do not edit by hand -->

### top level

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `schema` | whole number ≥ 0 and ≤ 1 | Version of the file format. | Write 1. |
| `environment` | table | where the board works. | Table below. |
| `corners` | table | the worst case the checks also run with. | Table below. |
| `nets` | table of table | By net name. | Table below. |
| `currents` | list of table | DC current cases. | Table below. |
| `parts` | table of table | By reference. | Table below. |
| `heatsinks` | table of table | By name. | Table below. |
| `sources` | table of table | Power tree: the sources, by name. | Table below. |
| `regulators` | table of table | Power tree: the regulators, by reference. | Table below. |
| `loads` | table of table | Power tree: the loads, by name. | Table below. |
| `links` | table of table | Power tree: parts that join two nets, by reference. | Table below. |
| `insulation` | table | what the isolation barriers share, for IEC 60664-1. | Table below. |
| `barriers` | table of table | Isolation barriers, by name. | Table below. |
| `filters` | table of table | Which nets and parts each check judges, by check id. | Table below. |
| `measurements` | table of table | Temperatures measured on the real board, by name. | Table below. |
| `enclosure` | table of table | Zones of the enclosure, by name. | Table below. |
| `mounting` | table | the screws that hold the board. | Table below. |
| `holes` | table of table | Mounting holes, by reference. | Table below. |
| `accept` | list of table | Accepted findings. | Table below. |
| `run` | table | how to run the checks. | Table below. |
| `what_if` | table | thicknesses to try in a separate run; the runs of the real board never use them. | Table below. |

### [environment]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `ambient_c` | number ≥ -100 | Ambient air temperature, °C. | Ask the user: it is about where and how the board is used. |
| `airflow` | `natural` \| `forced` | Cooling: natural convection or forced air. | Ask the user: it is about where and how the board is used. |
| `air_speed_ms` | number ≥ 0 | Air speed over the board when the airflow is forced, m/s. | Fan datasheet (air flow divided by the area it blows through), or the user. |
| `copper_rise_c` | number ≥ 0 | Allowed temperature rise of the copper over ambient, °C. | Design requirement of the user; 10 when nobody says. |
| `fab` | `generic` \| `jlcpcb` \| `pcbway` | Manufacturing rule set. | Who manufactures the board: ask the user. |
| `copper_um` | table of number > 0 | Copper thickness by layer name, µm; overrides the stackup. | Fab order or stackup sheet (1 oz = 35 µm); only when the board file does not say it right. |
| `assembly` | `bare` \| `assembled` \| `assembled_coated` | Board that the clearance by voltage is judged for: the bare board, or assembled with or without conformal coating. | Ask the user whether the clearances must hold with the parts soldered, and whether the assembly gets a conformal coating; bare when nobody says. |
| `plane_edge_mm` | number ≥ 0 | A fast track closer than this to the edge of its reference plane is reported, mm; 0 skips it. | Design rule of the user; 0.5 when nobody says (Cuprum's own choice). |
| `stitch_mm` | number ≥ 0 | Farthest a stitching via or capacitor may be from a via that changes the reference plane, mm. | Design rule of the user; 3 when nobody says (Cuprum's own choice). |
| `stub_mm` | number ≥ 0 | Longest stub tolerated on a fast net, mm. | Rise time of the signals or a design rule of the user; 3 when nobody says (Cuprum's own choice). |
| `pair_mismatch_mm` | number ≥ 0 | Largest length difference between the two nets of a differential pair, mm. | Layout guide of the interface or the datasheet of the transceiver; 1 when nobody says (Cuprum's own choice). |
| `pair_uncoupled_mm` | number ≥ 0 | Longest length of a differential pair that may run uncoupled, mm. | Layout guide of the interface; 5 when nobody says (Cuprum's own choice). |
| `sense_area_mm` | number ≥ 0 | Margin around the analog nets and their parts that makes the sensing area, mm. | Design rule of the user; 2 when nobody says (Cuprum's own choice). |
| `return_offset_mv` | number ≥ 0 | Largest voltage the power return may put between the grounds of two sensing parts, mV. | Error budget of the measurement (resolution of the ADC, offset of the amplifier); 10 when nobody says (Cuprum's own choice). |
| `return_offset_pct` | number ≥ 0 | The same limit as a percentage of the smallest signal on a shunt, %; the stricter one applies. | Accuracy wanted of the current measurement; 1 when nobody says (Cuprum's own choice). |
| `convection_factor` | number ≥ 0.1 and ≤ 10 | Factor on the convection correlations of the thermal solve (no unit); fitted by `cuprum calibrate`. | `cuprum calibrate --write`, from measurements of the user; 1 without them. Never made up. |
| `emissivity` | number ≥ 0 and ≤ 1 | Emissivity of the board and the part cases, 0 to 1 (no unit). | `cuprum calibrate --emissivity`, or a measurement or datasheet of the surface; 0.9 when nobody says. |
| `calibration_source` | text | Where the convection factor and emissivity come from: the fit or the measurement behind them. | `cuprum calibrate` writes it; or what the two values above were taken from. |

### [corners]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `copper_tolerance_pct` | number ≥ 0 and ≤ 50 | Copper thinner than nominal by this much, %. | Fab capability page: finished copper thickness tolerance. |
| `ambient_max_c` | number ≥ -100 and ≤ 300 | Highest ambient temperature, °C. | Product requirement of the user. |
| `current_factor` | number ≥ 1 and ≤ 10 | Factor on every declared current (no unit). | Margin the user wants over the declared currents. |
| `resistivity_factor` | number ≥ 1 and ≤ 2 | Factor on the resistivity of the copper (no unit). | Margin for the copper of the fab; ask the user. |

### [nets."NAME"]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `kind` | `power` \| `ground` \| `switching` \| `analog` \| `highspeed` \| `signal` | What the net is for. | `list` gives an inferred kind; write it only to correct it. |
| `v_max` | number ≥ 0 | Highest voltage of the net relative to ground, V. | The circuit: supply or output voltage that reaches the net, from the regulator datasheet or the source. |
| `v_min` | number | Lowest voltage of the net relative to ground, V; not above v_max. | The circuit: lowest level of the signal (negative rails, gate drives). |
| `moves_with` | text | Another net that rises and falls together with this one. | The circuit: bootstrap, gate or snubber nets that ride on a switch node. |
| `pair` | text | The other net of its differential pair, when their names do not say it. | The schematic: the net that carries the other half of the signal (nets named _P/_N, _DP/_DM or +/- need no key). |

### [[currents]]

`proposed` may name `injections` and `fault_amps`.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `name` | text | Name of the case, unique. | Any name that says the situation. |
| `net` | text | Net that carries the current. | `list`: a key of `nets`. |
| `injections` | list of table | Entry and exit points of the current. | Where current enters and leaves: the parts on the net, their pads from `list`. |
| `fault_amps` | number ≥ 0 | Short-circuit current for the fusing check, A; 0 skips it. | Short-circuit current: current limit in the regulator or source datasheet, or the fuse rating. |
| `scenario` | text | Cases of one scenario happen at the same time. | Cases that happen at the same moment share it. |

### one of `injections`

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `pad` | text | Pad as REF.NUM. | `list`: the pads of the net. |
| `x` | number | Board coordinate, mm. | Board file or the user, only for a wire soldered to copper without a pad. |
| `y` | number | Board coordinate, mm. | As `x`. |
| `layer` | text | Copper layer of the point. | `list`: one of `layers`. |
| `amps` (required) | number | Current, A: positive enters the net, negative leaves it. | Datasheet or requirement: rated load, supply current (I_DD, I_Q) or output current of the part. |

### [parts.REF]

`proposed` may name any of these keys but `cite`.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `power_w` | number ≥ 0 | Power the part dissipates, W. | Datasheet: supply current times voltage, I² R_DS(on) plus switching loss, or the part's own figure. Left out, Cuprum computes shunts, diodes, linear regulators and the power tree. |
| `heatsink` | true \| false | The part sheds its heat on a heatsink, not into the board. | Mechanical design: ask the user. |
| `theta_jb` | number ≥ 0 | Thermal resistance junction to board, K/W; 0 reports the board temperature only. | Datasheet, "Thermal information": R_θJB (junction to board), of the part's package. With an exposed pad too: R_θJB, not R_θJC(bot), which is measured to the pad on a cold plate, without a board. |
| `theta_jc` | number ≥ 0 | Thermal resistance junction to case, K/W: of a heatsinked part, to the face on the heatsink; of one on the board with θjb, to the top of the case (two-resistor model). | Datasheet: R_θJC. On a heatsink, of the face on the heatsink (bottom or top); on the board, R_θJC(top). |
| `theta_cs` | number ≥ 0 | Thermal resistance case to heatsink (interface), K/W. | Datasheet of the thermal pad or paste: its thermal resistance for the contact area. |
| `sink` | text | Name of its heatsink; absent: one of its own, named after the ref. | Mechanical design: parts bolted to the same heatsink use the same name. |
| `t_max_c` | number | Highest temperature the part stands, °C. | Datasheet, "Absolute maximum ratings": junction (or operating) temperature. |
| `sense_ref` | text | Of a shunt: the ground pad (REF.NUM) its low side is measured from. | Schematic: the ground pad the low side of the shunt is measured from; `list` for the pad. |
| `soa` | list of list of number ≥ 0 | DC safe operating area from the datasheet: [V, A] points. | Datasheet, figure "Safe operating area": points [V_DS, I_D] of the DC curve at a case of 25 °C (Cuprum derates it for temperature). |
| `height_mm` | number ≥ 0 | Height of the part above its side of the board, mm. | Datasheet package drawing (maximum height, leads bent as mounted) or the mechanical model. The symbol field `Cuprum_Height` says the same; absent, the 3D model of the footprint is measured. |
| `v_rated` | number > 0 | Voltage the part is rated for, V. | Datasheet, "Absolute maximum ratings": V_DS, V_CEO, V_R (stand-off of a TVS) or the rated voltage. It wins over the `Cuprum_Vmax` field. `import-datasheets` takes it from a kicad-happy extraction. |
| `p_rated_w` | number > 0 | Power the part is rated for, W. | Datasheet: the power rating at an ambient like that of the board (not the one with the case held at 25 °C). |
| `cite` | table of text | Where the value of a key comes from, by key. | Where each value you wrote is read: document, page, figure or table. |

### [heatsinks.NAME]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `theta_sa` | number ≥ 0 | Thermal resistance heatsink to ambient, K/W, with the airflow there is. | Heatsink datasheet, at the air flow there is. |
| `side` | `front` \| `back` | Face of the board. | Mechanical design: ask the user. The front when absent. |
| `area` | list of number | What of the board the heatsink covers, [x1, y1, x2, y2] in board mm. | Mechanical design: the footprint of the heatsink on the board, in the coordinates of the board file. |
| `clear_height_mm` | number ≥ 0 | Tallest part that fits under the heatsink inside its area, mm. | Mechanical drawing of the heatsink and its spacers: ask the user. |

### [measurements.NAME]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `temp_c` | number | Measured temperature, °C. | The user's measurement (thermocouple or thermal camera spot), in steady state. Never made up. |
| `x` | number | Board coordinate, mm. | Where the sensor was: board coordinate from the board file. |
| `y` | number | Board coordinate, mm. | As `x`. |
| `layer` | text | Outer copper layer of the side measured. | `list`: the outer layer of the side measured. |
| `ref` | text | Instead of x, y and layer: the part whose case top was measured (two-resistor parts). | The part the sensor sat on. |
| `ambient_c` | number ≥ -100 | Air temperature while measuring, °C; absent: [environment] ambient_c. | The user: the air temperature during the measurement. |
| `scenario` | text | The scenario the board was running; absent: main. | The scenario of the cases or loads that ran. |
| `source` | text | How it was measured: instrument, date. | The user: instrument and date. |

### [sources.NAME]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `supply` (required) | list of text | Pads (REF.NUM) the current enters the board through. | `list`: pads of the input connector. |
| `ground` (required) | list of text | Pads it goes back through. | `list`: ground pads of the input connector. |
| `volts` (required) | number > 0 | Voltage of the source, V. | What the user connects there (net name, connector label, requirement). |
| `accuracy_pct` | number ≥ 0 and ≤ 50 | Accuracy of the voltage, ± %; 0 when absent. | Datasheet of the supply that feeds the board. |

### [regulators.REF]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `type` | `linear` \| `switching` \| `isolated` | Kind of regulator; an isolated one has two grounds. | Datasheet title; `list` gives it for the regulators it finds. |
| `input` | list of text | Pads the input current goes into the regulator through. | `list`: pads with the input pin function. |
| `output` | list of text | Pads the output current comes out of (of a switching one: the inductor pads on the output net). | `list`: output pads; a switching one, the inductor pads on the output net. |
| `ground` | list of text | Ground pads (isolated: of the input side). | `list`: ground pads of the part. |
| `output_ground` | list of text | Ground pads of the output side; isolated only. | `list`: ground pads of the secondary side. |
| `volts` | number > 0 | Output voltage, V. | Datasheet: fixed output, or the feedback formula with the resistors of the schematic. |
| `efficiency` | number > 0 and ≤ 1 | Efficiency of a switching or isolated regulator, 0 to 1 (no unit); 0.85 when absent. | Datasheet, efficiency curve at your V_in, V_out and load current. |
| `quiescent_a` | number ≥ 0 | Current a linear regulator draws for itself, A; 0 when absent. | Datasheet, electrical characteristics: quiescent or ground current. |
| `accuracy_pct` | number ≥ 0 and ≤ 50 | Accuracy of the voltage, ± %; 0 when absent. | Datasheet: output (or reference) voltage accuracy over temperature, plus the divider tolerance. |
| `sense` | list of text | Remote sense: supply pads where the regulator holds its voltage, instead of its output pads. | Schematic: where the feedback net is taken from. |
| `sense_ground` | list of text | Remote sense: ground pads that voltage is measured from, instead of its ground pads. | Schematic: where its ground is taken from. |

### [loads.NAME]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `supply` (required) | list of text | Pads the load takes its current from. | `list`: supply pads of the part or connector that draws. |
| `ground` (required) | list of text | Pads it returns it through. | `list`: its ground pads. |
| `amps` (required) | number ≥ 0 or table of number ≥ 0 | Current, A: one number, or a table {scenario = A}. | Datasheet: maximum supply current (I_DD, I_CC), or what the user plugs into the connector. |
| `tolerance_pct` | number ≥ 0 and ≤ 50 | How far from the nominal voltage the load may be, ± %. | Datasheet, "Recommended operating conditions": range of the supply voltage. |
| `v_min` | number > 0 | Lowest voltage the load works with, between its supply and ground pads, V. | Datasheet: minimum supply voltage. |

### [links.REF]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `a` | list of text | Pads of one side of the part; absent on both sides for a part with two terminals. | `list`: pads of one side; datasheet pinout for more than two terminals. |
| `b` | list of text | Pads of the other side. | `list`: pads of the other side. |
| `ohms` | number ≥ 0 | DC resistance, Ω; absent: the Cuprum_R field, or the value of a resistor. | Datasheet: DC resistance (DCR) of a ferrite or inductor, cold resistance of a fuse, R_DS(on) of a switch. The same value can go in the symbol field `Cuprum_R`. |
| `enabled` | true \| false | false removes a link found in the schematic. | Only to remove a link Cuprum found. |

### [insulation]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `pollution_degree` | `1` \| `2` \| `3` | Pollution degree around the board. | Ask the user: 1 sealed or dust free, 2 normal indoor, 3 conductive pollution or condensation. |
| `material_group` | `I` \| `II` \| `IIIa` \| `IIIb` | Material group of the board, by its CTI. | CTI of the laminate (datasheet or fab): I from 600, II from 400, IIIa from 175, IIIb from 100. Never assume it from "FR4". |
| `altitude_m` | number ≥ 0 and ≤ 20000 | Highest altitude the product is used at, m above sea level. | Product requirement of the user. |
| `overvoltage_category` | `I` \| `II` \| `III` \| `IV` | Overvoltage category of the equipment. | Ask the user or the product standard: how the equipment is connected to the mains. |
| `mains_v` | number > 0 and ≤ 1000 | Nominal voltage line to neutral of the mains that feeds the equipment, V r.m.s. | The mains the product is sold for (line to neutral): ask the user. |

### [barriers.NAME]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `a` (required) | list of text | Nets on one side. | `list`: nets of one side (the circuit: what the isolating parts separate). |
| `b` (required) | list of text | Nets on the other side. | `list`: nets of the other side. |
| `insulation` (required) | `functional` \| `basic` \| `reinforced` | Kind of insulation the barrier gives. | The user or the product standard: what protects what (`reinforced` towards what people touch). |
| `working_v_rms` | number ≥ 0 | Working voltage across the barrier, V r.m.s.; absent: from the net voltages. | The circuit: r.m.s. voltage across the barrier in normal use. |
| `working_v_peak` | number ≥ 0 | Peak working voltage across the barrier, V; absent: from the net voltages. | The circuit: highest repeated peak across the barrier. |
| `transient_v` | number ≥ 0 | Impulse voltage basic insulation must withstand here, V; absent: from [insulation] category and mains. | Only where the circuit sets the transient (surge protection, internal source), not the mains. |
| `off_mains` | true \| false | true: the circuit of the barrier is not connected to the mains, so the mains temporary overvoltage does not apply. | Only for a barrier inside circuits that never touch the mains, in equipment that declares `mains_v`. |

### [filters."CHECK.ID"]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `include` | list of text | Only these are judged: `net:`, `kind:`, `class:` (of a net), `ref:`, `value:`, `field:NAME` or `field:NAME=value` (of a part), each followed by a glob. | What the user wants judged; `list` gives the nets, parts, values and symbol fields. |
| `exclude` | list of text | These are not judged, whatever include says; the same patterns. | What the user says to leave out; never to make a finding go away. |

### [[accept]]

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `id` | text | Id of the finding. | `id` of the finding in `findings.json`. |
| `rule` | text | Rule of the finding. | `check`, or the rule named in the finding. |
| `ref` | text | Only for this part. | Part of the finding. |
| `net` | text | Only for this net. | Net of the finding. |
| `reason` | text | Why it is accepted; without it the entry does nothing. | Only what the user decided, in their words: an agent does not accept findings on its own. |

### [enclosure.NAME]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `side` (required) | `front` \| `back` | Face of the board. | Mechanical design of the enclosure: ask the user. |
| `max_height_mm` (required) | number ≥ 0 | Height the enclosure leaves over that face of the board, mm. | Enclosure drawing: from the face of the board to the inside of the enclosure. |
| `area` | list of number | The zone, [x1, y1, x2, y2] in board mm; absent: the whole face. | Enclosure drawing, in the coordinates of the board file. |

### [mounting]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `head_mm` | number ≥ 0 | Outer diameter of the screw head or washer (the larger one), mm; 0: no screw head. | Datasheet or drawing of the screw and washer: ask the user which ones are used. |
| `chassis_v` | number | Voltage of the screws and the chassis relative to ground, V; 0 when absent. | Mechanical and electrical design: what the screws touch (chassis, standoffs). |

### [holes.REF]

`proposed` may name any of these keys.

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `head_mm` | number ≥ 0 | Outer diameter of its screw head or washer, mm; absent: that of [mounting]; 0: no screw head. | As `head_mm` of [mounting], for a hole with another screw. |

### [run]

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `checks` | list of text | Ids of the checks to run; absent: all. | Ids of the checks (`--only` prints them for an unknown one). |
| `jobs` | whole number ≥ 1 | Worker processes of a run. | The machine: cores. |
| `memory_gb` | number ≥ 0.5 | Memory the workers may use together, GB. | The machine: free memory. |
| `keep` | whole number ≥ 1 | Runs kept in cuprum-results. | Preference of the user. |
| `mesh` | `triangles` \| `grid` | How the currents are solved: on triangles or on a grid. | Leave it out. |

### [what_if]

| Key | Value | Meaning and unit | Where to find it |
| --- | --- | --- | --- |
| `copper_um` | table of number > 0 and ≤ 500 | Copper thickness by layer name, µm. | A thickness to try, never a fact about the board: what the user asks about (2 oz = 70 µm). |
| `dielectric_mm` | table of number > 0 and ≤ 10 | Thickness of a dielectric by name, mm. | A thickness to try; the names are those of the stackup ("dielectric 1"...). |

<!-- end of keys -->

## Complete example

It is the file of the test board `tests/boards/tree` (12 V in, a buck to 5 V, a linear regulator to 3.3 V, one load on
each). The numbers stand for what the datasheets of that board would say: **never copy them to another project**.

<!-- example -->
```toml
schema = 1

[environment]
ambient_c = 25
airflow = "natural"
copper_rise_c = 10
fab = "generic"
copper_um = { "F.Cu" = 70, "B.Cu" = 70 }
proposed = ["ambient_c", "airflow", "copper_rise_c", "fab", "copper_um"]

[corners]
copper_tolerance_pct = 10
current_factor = 1.05
proposed = ["copper_tolerance_pct", "current_factor"]

[nets."+12V"]
kind = "power"
v_max = 13.2
proposed = ["kind", "v_max"]

[sources.input]
supply = ["J1.1"]
ground = ["J1.2"]
volts = 12
accuracy_pct = 5
proposed = ["supply", "ground", "volts", "accuracy_pct"]

[regulators.U1]
type = "switching"
output = ["L1.2"]
volts = 5
efficiency = 0.9
accuracy_pct = 2
proposed = ["type", "output", "volts", "efficiency", "accuracy_pct"]

[regulators.U2]
type = "linear"
quiescent_a = 0.005
accuracy_pct = 1
proposed = ["type", "quiescent_a", "accuracy_pct"]

[loads.logic5]
supply = ["J2.1"]
ground = ["J2.2"]
amps = 0.5
tolerance_pct = 5
proposed = ["supply", "ground", "amps", "tolerance_pct"]

[loads.logic3]
supply = ["J3.1"]
ground = ["J3.2"]
amps = 0.3
v_min = 3.0
proposed = ["supply", "ground", "amps", "v_min"]

[parts.U1]
theta_jb = 10
t_max_c = 150
proposed = ["theta_jb", "t_max_c"]

[parts.U2]
theta_jb = 8
t_max_c = 150
proposed = ["theta_jb", "t_max_c"]
```

## Other tables

What the example does not need, with made up names:

```toml
[[currents]]
name = "Motor stall"
net = "/MOTOR"
injections = [ { pad = "Q1.3", amps = 8 }, { pad = "J4.1", amps = -8 } ]
fault_amps = 40
scenario = "stall"
proposed = ["injections", "fault_amps"]

[parts.Q1]
heatsink = true
theta_jc = 0.5
theta_cs = 0.4
sink = "main"
soa = [[1, 60], [10, 6], [60, 0.5]]
proposed = ["heatsink", "theta_jc", "theta_cs", "sink", "soa"]

[heatsinks.main]
theta_sa = 1.2
proposed = ["theta_sa"]

[links.FB1]
ohms = 0.05
proposed = ["ohms"]

# isolation between the mains side and what people touch (IEC 60664-1)
[insulation]
pollution_degree = 2
material_group = "IIIa"
altitude_m = 2000
overvoltage_category = "II"
mains_v = 230
proposed = ["pollution_degree", "material_group", "altitude_m", "overvoltage_category", "mains_v"]

# the enclosure over the board and the screws that hold it (mechanics checks)
[enclosure.lid]
side = "front"
max_height_mm = 12
area = [0, 0, 80, 50]
proposed = ["side", "max_height_mm", "area"]

[mounting]
head_mm = 6
chassis_v = 0
proposed = ["head_mm", "chassis_v"]

[barriers.mains]
a = ["/L", "/N"]
b = ["+5V", "GND"]
insulation = "reinforced"
working_v_rms = 250
working_v_peak = 354
proposed = ["a", "b", "insulation", "working_v_rms", "working_v_peak"]
```

## Reading the results

`cuprum-results/latest` holds the name of the newest run folder (`cuprum-results/<name>/` in a shared folder). In it:

- `summary.json`: `counts` per status, and `checks`, each with `id`, `status` (`pass`, `warn`, `fail`, `info`, `skipped`,
  `notrun`), `summary` and the `data` it computed (the rows of the voltage budget, junction temperatures...).
- `findings.json`: one list of findings with `check`, `id`, `severity` (`error`, `warning`, `info`), `message`, `where`
  (net, parts, position) and `provenance`: the source of every value the finding depends on. A result that depends on a
  `proposed` value is not confirmed: say so.
- `report.html` for the user, `maps/` with the pictures and their values (`.npz`).

`skipped`, "not evaluated" and "not computed" are not a pass. Report them with what is missing to evaluate them.
