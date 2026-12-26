# Changelog

## Unreleased

### Changed

- Thermal map: the cells around the pads of a heated part are cut in two, and next to them in four, and the heat of a part
  is spread by the area its pads cover of each cell. A part smaller than the 0.5 mm grid read up to 20 % cooler than finely
  meshed, and a small diode up to 38 K cooler; it now agrees with a fine grid within a few percent. **Boards with small
  parts read hotter than before, and a part can fail that passed.** The maps and probes stay on the 0.5 mm grid. A thin
  slab of 0.1 mm under the heated face resolves how the heat leaves a pad through the board (up to 13 % hotter; the 3D
  model of a 2.5 mm pad goes from 13 % to about 6 % apart). The solve of a large board takes up to a quarter longer and
  more memory.
- Accuracy: θJA is compared with 51 published cases (TI SLVAE85A and AN-1520 and Nexperia AN50019 added); the causes
  tried for the differences are listed with their numbers, and why each source outside ±15 % stays there.
- Validation: the values of kicad-irdrop are stored (`tests/validation/references/irdrop.json`) and regenerated with
  `accuracy.py --irdrop`, so the test no longer needs 4.4 GB nor pcbnew.
- Thermal map: large boards solve in about half the time and a quarter less memory, with the same temperatures.
- Net kind: a long thin SMD contact of a connector (under 2 mm wide) no longer makes a data line power (USB data, or a
  `_P`/`_N` or `_DP`/`_DM` pair by name), so HDMI, Ethernet and USB pairs are checked again. The reason of the net says it.
- Resistor power: a resistor between a power rail of known voltage and ground gets V²/R without a declared current (it
  got no power), in the check and in the thermal map. A declared current through it still wins.
- Datasheet import: the thermal resistance is that of the package of the footprint (it was the highest of every package
  of the document). When the package cannot be matched the highest is kept, and the import says to check it.
- `AGENTS.md`: `theta_jb` is R_θJB also for a part with an exposed pad, not R_θJC(bot). No change in the results.
- Creepage (IEC 60664-1): basic and reinforced insulation of a barrier on the mains are read at the rationalized voltage of
  Tables F.3 and F.4 (230 V at the 250 V row: 2.5 mm instead of 2.3 mm in pollution degree 2, material group IIIa).
- Clearance by voltage and screws: with `[insulation] altitude_m` above 3050 m, uncoated copper is judged by column B3 of
  IPC-2221 (it was B2), and uncoated terminations by A8.
- Clearance by voltage and screws follow IPC-2221C (December 2023) instead of B, so a board that passed can fail now: under
  solder mask (B4) 0.3 mm at 31-100 V (it was 0.13 mm), 0.8 mm at 101-300 V (0.4 mm) and 1.6 mm at 301-500 V (0.8 mm);
  uncoated copper (B2) 0.64 mm at 31-150 V (0.6 mm). The columns of the assembled board have the names of C (B5, A6, A7, A8)
  and its values. Two exposed conductors are no longer also judged by the column of the solder mask.
- Acid traps: only those sharper than about 45 degrees are warnings; the blunter ones (up to 80) are info, so the common
  45 degree entry into a pad no longer warns.
- Return path: a gap starts at 0.5 mm of track without plane under it (it was 0.2), and a finding says when the cause is
  that there is no reference plane.
- Differential pairs: the length of each net includes the pad-to-die length of its two end pads, as KiCad counts it (it was
  ignored, and could hide a real mismatch). Snapshots are now format 3; those of 1 and 2 still open, without it.
- Capacitor voltage: the limit of a tantalum capacitor now falls with its temperature (the board under it, or the ambient):
  half of the category voltage, which is the rated one up to 85 °C (polymer: 105 °C) and 2/3 of it at 125 °C. It was half
  of the rating at any temperature. The check takes the thermal solve, so it is not part of the quick run.
- SOA: the DC line is derated for the temperature of the case, linearly to zero at the junction limit of the part (it was
  used as drawn, for 25 °C, and could allow 2.5 times too much at 100 °C). The case temperature is that of the heatsinked
  part, or of the board under it; when it cannot be computed only the ambient is derated for and a part inside the line is
  a warning that says what is missing. The check now takes the thermal solve, so it is not part of the quick run.
- Thermal map: FR4 conducts 0.8 W/mK along the board, as measured, and 0.3 through it (it was 0.3 in both). Boards come out
  cooler, by up to a third for a small part on little copper without planes and a few percent with planes.
- Thermal map: a thick dielectric is solved in slabs of 0.5 mm. With one, a small heated area on little copper came out
  up to 27 % too cool against a 3D model; small parts on boards without planes now come out hotter. A large board takes
  more time and memory in the thermal solve (up to three times as much memory on a two layer board).
- Accuracy: the reference boards are rebuilt with what their documents have and the first reconstruction left out (the thin
  tracks of the Fairchild boards, the junction to tab resistance of the ROHM part).
- Thermal map: every cell of the outer faces loses heat at its own temperature, not with one coefficient per face from the
  face's mean rise. Hot spots come out cooler than before (a few degrees on hot boards), and the report says what is
  assumed.
- The command line has subcommands: `open`, `run`, `snapshot`, `report`, `resistance`, `list`, `validate` and `import-kipi`
  (`cuprum run PROJECT` instead of `cuprum PROJECT --run`). The old forms still work, with the same exit codes. The new ones
  exit with 2 when the command cannot be carried out, apart from 1 for problems found. New requirement: Typer.
- The server asks for a session token: open the address it prints at start (`http://127.0.0.1:8765/?token=...`), which the
  browser it opens already has. Scripts send `Authorization: token <token>`; `CUPRUM_TOKEN` keeps the same one across starts.
- The server is FastAPI on uvicorn (new requirements) and publishes its OpenAPI at `/openapi.json`. Its addresses and answers
  are as before.
- The new interface is the one at `/`; the old one is gone and `/new` redirects to `/`.
- The HTML report is built from the same components as the interface, still one file that works from disk with no
  network. `cuprum report --pdf` writes it as a PDF when Playwright is installed.

### Added

- Measured temperatures (`[measurements]`, Setup, tab Environment): the thermal map says how far it is from each, and the new
  `cuprum calibrate` fits the convection factor (and with `--emissivity` the emissivity) to them, written with their origin
  (`convection_factor`, `emissivity`, `calibration_source` of `[environment]`). Tested with synthetic measurements only, not
  against a real board.
- Two-resistor package model (JEDEC): a part on the board with `theta_jb` and `theta_jc` (`[parts]`, Setup, or the new
  symbol field `Cuprum_ThetaJC`) splits its heat between the board and the air above its case; Junction reports the
  junction, case and both heats. The package outline is the one drawn on the fabrication layer.
- The loss of the via and plated hole barrels is heat in the thermal map, half in each layer they join, and in the energy
  balance; in the second pass their resistance follows the temperature too.
- Clearance by voltage of an assembled board (IPC-2221B): `[environment] assembly` (Setup, tab Environment) is `bare`
  (default, as before), `assembled` or `assembled_coated`. Exposed pads of the fitted parts are then judged by A6 (uncoated)
  or A7 (conformal coating). Uncoated, above 30 V two pads may be closer than on the bare board; between 16 and 30 V they
  have to be farther apart.
- Mechanics checks (group Mechanics, Setup tab Mechanics): part heights against the zones of the enclosure
  (`[enclosure.NAME]`) and under the area of a heatsink (`area`, `clear_height_mm` of `[heatsinks.NAME]`), from `height_mm` of
  `[parts.REF]`, the `Cuprum_Height` symbol field or the 3D model of the footprint, where an unknown height is a warning; and
  the copper around mounting holes and screw heads by voltage (`[mounting]`, `[holes.REF]`).
- Part ratings from datasheets: `cuprum import-datasheets` (and Import from datasheets in Setup, tab Parts) writes the
  rated voltage, rated power, maximum temperature and thermal resistance that the kicad-happy datasheet extractions of the
  project hold, as proposed values with their source in `cite`, keeping what is already given. New keys of `[parts.REF]`:
  `v_rated`, `p_rated_w`, `cite`; new check Semiconductor power.
- User rules: checks written in Python in `cuprum_rules/*.py` next to the project, with a public API (`cuprum.rules`,
  docs/RULES.md). They show up in the Run list, the report, the history, the exports and the filters as the group Rules, and
  run in a process of their own with a time limit. They run only after you read and trust the files on your computer
  (`cuprum trust`, or Rules in the web page); a change to them asks again.
- Filters per check: `[filters."check.id"]` with `include` and `exclude` patterns over net name, kind and net class,
  and over reference, value and symbol field, edited in Setup, tab Checks. The checks picker says how many nets, parts or
  pins each check covers; results say what was left out, and a filter that leaves nothing is skipped, not passed.
- Return under sensing check (Current group): the current of the power returning on each ground net, from the power tree and
  the current cases, under the analog nets and their parts: how much of which load's current passes there and the mV it
  puts between their grounds, with a map. DC only. New keys of `[environment]` (Setup): `sense_area_mm`,
  `return_offset_mv` and `return_offset_pct`.
- Routing checks of fast nets (EMC group): tracks crossing a gap of their reference plane (the Return path check, now against
  the nearest layer with a poured plane and on the exact geometry), tracks close to the edge of the plane, layer changes with
  no stitching via or capacitor nearby, stubs to test points and dead ends the DRC did not report, and length and spacing of
  differential pairs. The limits are `plane_edge_mm`, `stitch_mm`, `stub_mm`, `pair_mismatch_mm` and `pair_uncoupled_mm` of
  `[environment]` (Setup); `[nets."NAME"] pair` declares a pair the names do not show. Return path now gives one finding per
  net and layer, and finds splits it missed before (narrower than about 1.5 mm): expect new warnings, and accepted findings
  of that check need accepting again.
- Manufacturing checks (Integrity group), with the figures of the fab of Fab rules: solder mask bridges between pads too
  narrow to stay, copper slivers narrower than the minimum track, and acid traps where a track meets a pad, via or track
  at a sharp angle. The Fab rules check now also covers silkscreen to pad distance and hole to copper for JLCPCB (and
  PCBWay's inner layers), whatever severity the project gives them, and says what the fab publishes no value for (PCBWay
  ends as info, not pass). Expect new silkscreen warnings on boards that passed before.
- Creepage and clearance check (Voltage group) by IEC 60664-1: isolation barriers between groups of nets
  (`[insulation]` and `[barriers.NAME]` of cuprum.toml), creepage along the surface around slots and over the edges,
  clearance through the air, functional, basic and reinforced insulation, altitude, and the temporary overvoltage of the
  mains (Un + 1200 V r.m.s.; `off_mains` leaves a barrier out of it), with the governing criterion in the finding. Setup has an Isolation tab for both tables. A board whose outline does not close cannot pass it.
  IEC 62368-1 is not implemented.
- Thermal reliefs check (Current group): counts and measures the spokes on the filled copper around every pad, warns of
  starved reliefs on any net (fewer spokes than `min_resolved_spokes` of the project) and compares the current of a pad with
  what its spokes and tracks carry by IPC-2221, with the resistance and drop they add. Snapshots are now format 2; older ones
  still open and skip this check.
- Spreadsheet tables in Setup for nets, parts, loads and heatsinks (the last two are new tabs):
  arrows, Enter, F2, Escape and Tab, ranges with Shift or the mouse, copy and paste with Excel and LibreOffice, sort and
  filter per column. A value the schema refuses (a decimal comma, out of range, an unknown pad) stays in its cell with
  why and is not applied; the rest of the paste is.
- Stackup tab in the new interface (Setup): the cross-section of the board to scale (copper drawn thicker) and, for every
  layer, thickness, material, εr and conductivity with where each comes from; "missing" where neither the board file nor
  cuprum.toml says.
- What-if stackup: untick "Use the board's stackup", type other copper or dielectric thicknesses (saved in `[what_if]`,
  which older versions ignore) and run with them. That run is marked, never counts as the latest one, is not compared
  against by History, and Review, Compare and its report say what it changed. `POST /api/run` takes `what_if`,
  `GET /api/report` takes `run`.
- Current arrows on the current density maps of the new interface (Review, "Arrows"): the direction of the current, longer
  where it is denser. Runs made before keep no directions: run the checks again.
- A table of vias and plated holes in the Current group, largest current first, with what each allows; a click shows it on
  the board.
- CSV tables of a run (findings, vias, voltage drops, temperatures): buttons in Review, `cuprum export PROJECT TABLE
  [-o FILE]` and `GET /api/results/{run}/export/{table}.csv`. Cells that start with = + - @ and are not numbers get an
  apostrophe, so no spreadsheet runs them as a formula (a net like +12V reads '+12V).
- In the report, each finding with a position shows the board around it and its coordinates.
- Probe in the new interface (Review, key P): click the board to place numbered pins and read the voltage, current density
  and temperature of the run at each, with the difference from pin 1. New address: `GET /api/results/{run}/probe`.
- Adjustable colour scale of each map in the new interface: manual or automatic minimum and maximum, out of range saturated
  or hidden, linear or log, and the colour-blind safe palettes inferno, viridis and cividis. The choice is kept in the
  browser and the report is drawn with it. `GET /api/results/{run}/maps/{map}` takes `scale`, `palette` and `outside`, and
  `GET /api/report` takes `scales`.
- Compare in the new interface: choose two runs and see on the board, and in a list under it, which errors and warnings are
  new, fixed and still there, with what changed in words and how the key values did (largest voltage drop per net, copper
  temperature under each part, hot loop areas, net pairs closer than their voltage asks). New address: `GET /api/compare`.
- Split view in Review and Compare: two views of the board that zoom, pan and turn together, each with its map (in Compare,
  the same map of each run). Two maps of one quantity are drawn with one colour scale; `GET /api/results/{run}/maps/{map}`
  takes `min` and `max` for that.
- Review and the Run controls in the new interface. In the top bar, on every step: Quick or Full, Run with its estimated
  time, which checks to run, progress and Cancel, run on save, the report, and whether anything changed since the last run.
  In Review: the check groups with their status, their numbered findings with filters, the board with the group's map,
  numbered markers and colour scale, the group's tables, and an inspector with the inputs of the finding, Show in KiCad and
  **Accept with reason**, written to `cuprum.toml`. J / K, Enter, A, S, 1-8 and Esc do it from the keyboard. New address:
  `POST /api/results/{run}/accept`.
- Power tree editor in the new interface (Setup, first tab): sources, regulators, series links and loads as a graph, with
  every current computed while you edit, before saving. Add and remove blocks, pick their pads on the board or search them,
  give a current per scenario, confirm proposed and inferred values, and see what is missing to compute the tree. New address:
  `POST /api/tree`, which computes the tree of unsaved settings.
- A new interface (Svelte) with the steps Setup, Review and Compare: project picker, board view with layers and net
  selection, the settings forms and the bug report. Running from git needs no Node.
- Setup: the Environment, Nets, Parts and Currents forms and the resistance tool. Limits, choices and help come from the
  schema of `cuprum.toml`; every value has a chip with its source and why, the step says how many are missing, and leaving
  with unsaved changes asks first.
- KiCad plugin: a "Check with Cuprum" button in the PCB editor saves the board and opens Cuprum on the project, using the
  one already running for it. Install it with `cuprum plugin install` and enable the KiCad API. New requirement: kicad-python.
- "Show in KiCad" on a finding selects its parts or copper in the PCB editor and zooms to them.
- "Mark in KiCad" puts the errors and warnings of a run in KiCad's DRC markers, to go to each from its DRC dialog.
- `open --reuse` shows the Cuprum that already has the project open instead of starting another.
- A log of every session in Cuprum's data folder, and `cuprum bug-report` (or "Report a bug" in the page): a zip with the logs,
  versions, system and `cuprum.toml`, without the session token, names or folders of the person; the board only when asked.
- Run on save: a box in the Run tab (and `run --watch` on the command line) runs the checks again every time the board or a
  schematic sheet is saved with changes, in quick mode unless Full is chosen; the page shows the new results by itself.
- A saved change in a sheet kept in a sub-folder is now read again.
- `cuprum mcp`: an MCP server over stdio for agents such as Claude Code, native or in the image (`--docker mcp`). It opens a
  board, shows what is missing and the source of every value, writes settings marked as proposed, runs the checks with progress
  and cancelling, and pages through findings, maps and run comparisons. New requirement: mcp.
- A proposed change no longer overrides a value given in a `Cuprum_*` symbol field.
- `run --format json|sarif|junit` (`-o FILE`) and `--fail-on warn|fail`, for CI; SARIF paths are relative to the repository,
  so GitHub code scanning shows the findings.
- `report PROJECT [-o FILE]`: the report of the last run.
- `--import-kipi FILE`: the sources, regulators, loads and series links of a KiPI setup (`<board>.kipi-setup.yml`) go
  into `cuprum.toml`, marked as proposed; what is already declared is kept, and what has no equivalent is listed.
- `AGENTS.md`: how an agent fills `cuprum.toml`, key by key. `--list` prints the nets, pads and inferred values as JSON,
  and `--validate` checks the file against the schema and the board without writing anything.
- Point to point resistance: click two pads or points of a net (or `--resistance END END` on the command line) and get the
  resistance of the copper between them, the drop at 1 A and the maps of that current. Nothing is saved.
- Power tree: declare the sources and loads (`[sources]`, `[loads]`) and Cuprum works out the current of every net from the
  loads up, through linear, switching and isolated regulators, found in the schematic or declared (`[regulators]`). Those
  currents are checked like the declared ones, regulators get their dissipation, and the Run tab and the report draw the tree.
- Series parts in the power tree: shunts, 0 ohm resistors, fuses and ferrites found in the schematic, and load switches or
  any other part declared in `[links]`, pass the current from one net to the next, also on the ground side and in parallel.
  Their I²R loss shows in the tree and heats them in the thermal checks. The resistance of a fuse or ferrite comes from a
  `Cuprum_R` field or from `ohms`.
- Voltage budget: for every load, the voltage between its supply and ground pads after the regulator's accuracy, the copper
  there and back and the series parts, against `tolerance_pct` or `v_min`. Sources and regulators take `accuracy_pct`, and
  regulators their remote sense points (`sense`, `sense_ground`). A table per load in the Run tab and the report; what is not
  known leaves the load not evaluated.
- Worst case: declare the copper tolerance, the highest ambient and the highest currents, and the checks run with them too. The summary says both results.
- Any finding can be accepted by its id, with a reason, in `[[accept]]`.
- The values of every map are saved as `.npz`, to open with numpy.
- A run only works out what changed since an earlier one: without changes it takes under a second.
- The slow checks run at the same time in several processes, within the cores and the free memory (`[run] jobs`, `memory_gb`, `--jobs`).
- `--quick` runs only the checks that take no time.
- A value can be marked as proposed (`proposed = ["v_max"]` in its table): it is used like a declared one and shown apart
  until you change or confirm it.
- A project can be saved as one `.cuprum` file (`--snapshot`) that opens and runs without KiCad, to share a board or a problem.

### Changed

- Saving keeps the comments, the order and the layout you gave `cuprum.toml`: only what changed is edited.
- `cuprum.toml` has a version (`schema = 1`). An older file is updated when it is opened, after a copy of it is left next to
  it (`cuprum.toml.v0.bak`).
- Saving from the web refuses fields Cuprum does not know, also inside a current case.
- The Docker image starts faster: it comes with its code compiled.
- Currents are solved on a triangular mesh that follows the copper. On tracks narrower than 0.4 mm, and on any that is not horizontal or vertical, the
  drop, the width of the section and its current were off by up to 80 %; now they are within 1 %. `[run] mesh = "grid"` goes back to the old way.
- Each run has its own folder in `cuprum-results`, with its report, and only the last 20 are kept (`[run] keep`). The old files are still read.
- Cancelling a run takes under a second, also in the middle of a solve, and the forms can be saved while it runs.
- Cuprum reads the board files itself: it no longer needs the Python library of KiCad, which KiCad 11 removes, only `kicad-cli`. Opening a
  board with zones takes about one second more.
- Needs Python 3.11 or newer. The first start after updating makes the `.venv` again.

### Fixed

- Copper drawn as a graphic counts as copper: it carries current, spreads heat and keeps its distance.
- Large boards are solved instead of ending in "the solver did not converge".
- Runs are faster: the electrical solve of a large net takes about a fifth of the time.
- A board file KiCad cannot read gives an error instead of closing the program.

## 0.1.0

First version. Cuprum reads a KiCad 10 project, asks for the currents, voltages and powers it cannot work out by itself, runs its
checks and draws the results on the board.

### What it does

- Checks of integrity (DRC, ERC, fab rules, track angles, stackup), current (density, capacity, vias, fusing), voltage (clearance,
  drop, ground offset, Kelvin sense), temperature (coupled heat map, junctions, thermal vias), part ratings, switching loops, EMC,
  assembly and circuit.
- Every value says where it comes from: declared by you, inferred, default or missing.
- Report in a single HTML file, and a history of what is new and what was fixed since the last run.
- Energy balance of the thermal solve: the heat that goes in, where it comes out, and what is left out.
- A run can be cancelled, and the forms stay usable while it runs.
- Runs in Docker with `cuprum.sh --docker`, without installing KiCad.
- Known accuracy: the solvers are compared with formulas, another tool and a 3D model, see `docs/ACCURACY.md`.

### Fixed

- Copper surrounded by a plane could be left out of the thermal map, which gave temperatures far too high under some parts.
- Tracks and small pours were taken up to a grid cell wider than they are, so drop and current density came out too low.
- Closing the program while saving no longer leaves a half-written settings or results file.
- Saving from the page no longer overwrites changes made to `cuprum.toml` elsewhere.
- The Cancel button no longer misses clicks while a run reports its progress.
- Two runs started in the same second keep their own results.
- Other web pages open in the browser cannot send orders to Cuprum.
