# Cuprum

[![tests](https://github.com/santiagofr1/Cuprum/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/santiagofr1/Cuprum/actions/workflows/tests.yml)

Cuprum checks a KiCad 10 project the way a bench test would, before the board is made. Many
problems in a PCB (a trace too thin for its current, a hot spot, a switching loop that is too
large, a decoupling capacitor too far from its chip) only show up once the board is built.
Cuprum opens the real copper of every layer in a browser, asks for the electrical data it
cannot infer, runs the checks and draws the results on the board.

![Cuprum showing the temperature map of a board](docs/screenshot.png)

## Example: a 60 V / 14.5 A electronic load

These captures come from a real two-layer board: an electronic load with two MOSFETs sharing
14.5 A through 20 mΩ shunts, a 12 V to 5 V buck and analog control.

| | |
|---|---|
| ![Nets tab with inferred and declared voltages](docs/screenshots/nets.png) | ![A current case: 14.5 A in at J1, 7.25 A out at each MOSFET drain](docs/screenshots/currents.png) |
| **Nets.** Kind and maximum voltage of every net, inferred from names and regulators, then confirmed. | **Currents.** Choose a net, check the proposed pads and type one total; the solver finds the path. |
| ![Current density map over the load net](docs/screenshots/density.png) | ![Coupled temperature map](docs/screenshots/thermal.png) |
| **Current density.** The current of each cross section against what IPC-2221 allows for its width (red above it); here the most loaded one, 8.1 mm wide by the first MOSFET, carries all 14.5 A at 0.81 x. | **Temperature.** Part heat plus copper I²R, both layers, natural convection and radiation. |
| ![Voltage drop map](docs/screenshots/potential.png) | ![Self-contained HTML report](docs/screenshots/report.png) |
| **Voltage drop.** Potential across the copper of each current case. | **Report.** One HTML file with the zoomable board, every finding and every input with its source. |

## Requirements

- KiCad 10 (`kicad-cli` in the `PATH`)
- Python 3.11 or newer
- Optional: `ngspice` (operating point and your own simulations)
- Optional: the kicad-happy plugin for Claude Code (adds an EMC screening pass; skipped when absent)

## Usage

```
./cuprum.sh                                  # opens the browser on a project picker
./cuprum.sh open <project>                   # a project folder, .kicad_pro, .kicad_pcb or .cuprum file
./cuprum.sh run <project>                    # headless: run the selected checks and write the report
./cuprum.sh run <project> --only current,thermal        # only these groups or check ids
./cuprum.sh run <project> --skip emc,integrity.erc      # all selected checks but these
./cuprum.sh run <project> --mode quick       # only the checks that take no time, without the solvers and kicad-cli
./cuprum.sh run <project> --format sarif -o cuprum.sarif    # or json, junit
./cuprum.sh run <project> --watch            # run again after every save (quick mode; --mode full for everything)
./cuprum.sh report <project> -o report.html  # the report of the last run
./cuprum.sh export <project> vias -o vias.csv   # a table of the last run: findings, vias, drops, temperatures
./cuprum.sh snapshot <project> -o board.cuprum          # save what Cuprum reads in one file
./cuprum.sh resistance <project> J1.1 R2.2   # resistance of the copper between two pads or points of a net
./cuprum.sh list <project>                   # nets, pads, parts and inferred values as JSON
./cuprum.sh validate <project>               # check cuprum.toml
./cuprum.sh calibrate <project> [--write]    # fit the thermal model to temperatures measured on the board
./cuprum.sh bug-report <project>             # zip of logs, versions and cuprum.toml to attach to an issue
./cuprum.sh import-kipi <project> board.kipi-setup.yml  # power tree of a KiPI setup into cuprum.toml, as proposed values
./cuprum.sh import-datasheets <project>                    # part ratings from kicad-happy datasheet extractions, as proposed values
```

The "Resistance" button over the board does the same by clicking the two ends, and draws the current on the board.

A `.cuprum` file opens like a project, without KiCad: use it to share a board or a problem. Send the `cuprum.toml` with it, since the
values you declared are not inside.

The first run creates a `.venv` and installs `requirements.txt`. The page opens at
`http://127.0.0.1:8765` (`open --port`, `--no-browser`). Cuprum prints that address with a session token
(`/?token=...`): open it, once per browser, if the page was not opened for you; without it nothing is served. The picker searches for projects, lists
the recent ones and browses folders.

### Your own rules

Checks written in Python next to the project (`cuprum_rules/*.py`) show up like the built-in ones. They are programs, so
they run only after you read them and trust them on your computer (`cuprum trust PROJECT`, or in the page). See
[docs/RULES.md](docs/RULES.md).

### Reporting a bug

"Report a bug" in the page, or `cuprum bug-report [project]`, writes a zip with the logs of the last five sessions, the
versions of Cuprum, KiCad and the Python packages, the operating system and `cuprum.toml`. The session token, e-mail addresses,
your user and computer names and your folders are taken out of those files; look through them anyway, since names of nets,
parts and files of the project can appear. `--board` (a box in the page) adds the board snapshot, **which holds your design**.

The logs are in `~/.local/share/cuprum/logs` (Windows: `%LOCALAPPDATA%\Cuprum\logs`; macOS:
`~/Library/Application Support/Cuprum/logs`), one per session, the last ten kept. `CUPRUM_DATA_DIR` moves that folder.

### From KiCad

```
./cuprum.sh plugin install
```

Then, in KiCad 10: Preferences > Plugins, tick "Enable KiCad API" (with a Python interpreter set), and restart KiCad. The
first start prepares the plugin's environment, which needs the network. In the PCB editor, "Check with Cuprum" (top toolbar)
saves the board and opens Cuprum on the project; save the schematic yourself. While the board is open in KiCad, each finding
in Review with a place has "Show in KiCad", which selects its parts or copper and zooms to them (KiCad's window does not
come to the front by itself). "Mark in KiCad" (Review) puts the errors and warnings of the run in the DRC dialog of KiCad
(Inspect > Design Rules Checker; reopen it if it was open), where clicking one goes to it. They are not saved with the board,
"Run DRC" replaces them, and KiCad counts the board as changed. KiCad 10 cannot load a report file, so this is the way in. Cuprum keeps running in the background and the button uses it again; it ends with your session,
or kill the `cuprum open` process. KiCad and Cuprum must run on the same computer, natively: with `--docker` neither the button
nor "Show in KiCad" work.

### Scripts and CI

`run` prints one line per check (`[PASS|WARN|FAIL|INFO|SKIP|NRUN]`). It runs the checks selected in `cuprum.toml` (all by
default); `--only` replaces that selection and `--skip` removes from it, without changing the file. With `--format json`,
`sarif` or `junit` only that document goes to stdout (`-o FILE` writes it to a file). SARIF paths are relative to the root of
the git repository, so GitHub code scanning can show the findings on a pull request:

```
./cuprum.sh run hardware/board --format sarif -o cuprum.sarif    # then upload it with github/codeql-action/upload-sarif
```

| Exit code | Meaning |
| --- | --- |
| 0 | nothing to report |
| 1 | `run`: a check that ran fails (with `--fail-on warn`, or warns); `validate`, `import-kipi`: `cuprum.toml` has errors |
| 2 | wrong usage, or it could not be done: no such project, a board that cannot be read, a file that cannot be written |

`--pdf` is not offered: a PDF needs a browser engine or a heavy library. Open the report and print it to PDF. The older
forms (`./cuprum.sh <project> --run`, `--snapshot FILE`, `--list`, ...) still work, and exit with 1 for any problem.

### Claude Code (MCP)

`cuprum mcp [PROJECT]` serves [MCP](https://modelcontextprotocol.io) over stdin and stdout, so an agent can open a board, see what
is missing and where each value comes from, fill `cuprum.toml`, run the checks and read the findings, maps and report a
little at a time. Register it once, with the absolute path of this folder:

```
claude mcp add cuprum -- /path/to/Cuprum/cuprum.sh mcp
```

Without KiCad on the machine, run it in the image (`docker run -i`); only the folder of your projects is shared:

```
claude mcp add cuprum -e CUPRUM_PROJECTS=/path/to/projects -- /path/to/Cuprum/cuprum.sh --docker mcp
```

or without the script, once `cuprum:local` is built (`docker compose build cuprum`):

```
claude mcp add cuprum -- docker run -i --rm --init --user 1000:1000 --memory 6g -e CUPRUM_ROOTS=/path/to/projects \
    -v /path/to/projects:/path/to/projects cuprum:local mcp
```

Put your own `id -u`:`id -g` in `--user`, and mount the projects at the same path as outside, so that the paths you give the agent
are the same. What the agent writes is marked as **proposed** until you confirm it; it cannot change a value you declared
(in `cuprum.toml` or in a `Cuprum_*` symbol field), and it cannot accept findings.

An agent filling `cuprum.toml` starts at [AGENTS.md](AGENTS.md): every key, where its value comes from, and the `list` and `validate` commands.

## Docker

No KiCad on the machine? `./cuprum.sh --docker [project]` runs Cuprum in an image based on `kicad/kicad:10.0` (it only needs docker; the first
build takes a few minutes). It accepts the same options as above. The container sees only the folder that holds the project (and so the
libraries beside it): set `CUPRUM_PROJECTS` to your projects folder to share that one instead (never your home folder). It runs as your user,
without privileges, listens on `127.0.0.1` only and is limited to 6 GB of memory (`CUPRUM_MEMORY=8g` to change it). Results are written
next to the project as usual. Without bash (Windows, macOS):

```
CUPRUM_PROJECTS=/path/to/projects docker compose up cuprum    # then open the address it prints, token included
```

Set `CUPRUM_TOKEN` (8 or more letters and digits) to keep the same address across starts.

## Workflow

1. **Open** the project. Cuprum loads the board and the schematic and infers what it can.
2. **Check the inferred data** in Setup: Environment, Nets and Parts. Every value has a chip
   saying where it came from: declared, schematic field, proposed, inferred, default or missing.
   Hover or focus it for the reason. For a part on a heatsink, enter θjc, θcs and the θsa of its
   heatsink (parts can share one) to get its junction temperature.
3. **Declare currents** in Setup, Currents: create a case on a net and its likely pads come proposed (connectors and
   regulator outputs as entries; MOSFETs, shunts, diodes and the like as exits; the other way round on ground), marked
   as inferred until you confirm or save. Type the total current: it is split in equal parts among the parts on each
   side, and every value stays editable. Tick other pads of the net in the list, or press "Pick pads" and click on the
   board to add or remove them.
4. **Run** with the button of the top bar. All checks are ticked at first; untick what you do not need under "Checks" (each
   shows how long it took last time) and the choice is remembered. Checks left out are listed as not run. Checks that lack
   data say what is missing and still report what they can. With "Run on save" ticked, saving the board or the schematic in
   KiCad runs them again (Quick by default) and the page shows the new results by itself.
5. **Review** one group of checks at a time: each group (Integrity, Current, Voltage, Thermal, ...) carries the worst status
   of its checks. A group opens with a summary in plain words and why anything did not run, loads its map on the board
   (temperature, current density, potential, hot loop) and lists its findings; click one to jump to it on the board (ERC
   findings highlight the parts they name; the ones with nothing on the board are tagged "schematic only"). Thermal also
   lists every part with its temperature, its limit and the margin between them; click a part to find it. **Compare** shows
   what is new, fixed and still there against an earlier run.
6. **Report**: "Report" shows a single self-contained HTML file with a zoomable board,
   the checks that ran as collapsible blocks with their findings under a summary of each group (and the part
   temperatures under Thermal), the ones that did not run with
   the reason, and an appendix of all the inputs; "Download report" downloads it (and `cuprum report --pdf` writes a PDF, with Playwright installed). It is also
   written to `cuprum-results/<run>/report.html` after every run (see Results for folders with several projects).

## What the checks do

| Group | What it looks at |
|---|---|
| Integrity | KiCad DRC with schematic parity, ERC, the DRC against your fab's rules (generic, JLCPCB, PCBWay), track corners at 90 degrees or less and tracks lying on each other, solder mask bridges, copper slivers and acid traps, and a stackup that is missing or differs from the declared copper |
| Current | current density of the real copper, vias, thermal reliefs, fusing, the capacity of each power net, and the power return under the analog nets |
| Voltage | DC drop, ground offset at analog parts, Kelvin sense of shunts (both sides), clearance by voltage (IPC-2221C, bare or assembled board), creepage and clearance across isolation barriers (IEC 60664-1) |
| Thermal | temperature map of the board (copper loss, convection, radiation), junction temperature (on the board or on a heatsink), thermal vias |
| Parts | resistor power, capacitor and semiconductor voltage, semiconductor power, safe operating area |
| Switching | area of the input-capacitor hot loop along the copper, distance from switch nodes to analog nets |
| EMC | tracks of fast nets over gaps or near the edge of their reference plane, plane changes without a return via, stubs, differential pairs, distance from IC power pins to decoupling capacitors, kicad-happy screening |
| Assembly | fiducials, test points, courtyard overlaps, polarity marks on the silkscreen |
| Mechanics | part heights against enclosure zones and under a heatsink, copper around mounting holes and screw heads by voltage |
| Circuit | SPICE operating point of the schematic, your own simulations |
| History | what is new, fixed or unchanged since the previous run of each check (always runs) |

Limits: these are estimates from the geometry and the data you give. Thermal and EMC numbers
guide the layout; measure the prototype before trusting them. The EMC and kicad-happy checks are
heuristics. Nothing is checked that has no data, and a missing value is always said out loud.

## cuprum.toml

Stored next to the `.kicad_pro`. It holds only what you declared; everything else is inferred again on every run.
When a folder holds several projects, each one has its own `<name>.cuprum.toml` (until it is first saved, an existing
`cuprum.toml` is read). After Save the form shows the full path of the file it wrote.

```toml
[environment]
ambient_c = 30
airflow = "natural"          # natural | forced
copper_rise_c = 10
fab = "generic"              # generic | jlcpcb | pcbway

[nets."/V_Load"]
kind = "power"               # power | ground | signal | analog | switching | highspeed
v_max = 60

[[currents]]
name = "Full load"
net = "/V_Load"
injections = [ { pad = "J1.2", amps = 14.5 }, { pad = "Q1.2", amps = -7.25 }, { pad = "Q2.2", amps = -7.25 } ]

[parts.R5]
power_w = 1.05

[parts.Q1]
heatsink = true              # sheds its heat on a heatsink, not into the board
theta_jc = 0.5               # K/W junction to case
theta_cs = 0.5               # K/W case to heatsink
sink = "main"                # parts naming the same one share it; absent = its own

[heatsinks.main]
theta_sa = 0.4               # K/W to ambient with your airflow

[run]                        # written by the boxes under "Checks" when not every check is selected
checks = ["integrity.drc", "current.density", "thermal.map"]
```

The worst case (Setup, Environment):

```toml
[corners]
copper_tolerance_pct = 10    # copper thinner than nominal, by this much
ambient_max_c = 50
current_factor = 1.2         # over the currents of the cases
resistivity_factor = 1.05
```

With any of them, the checks that depend on it run twice, with the nominal values and with these. The result is the worse one, and its summary says
what the other gave.

Other keys, written by hand:

```toml
[nets."/FAN_SW"]
v_min = 0                    # lowest voltage; rails stay at v_max, other nets default to 0
moves_with = "+12V"          # rises and falls with that net: parts between them see the difference of their v_max

[parts.R41]
sense_ref = "R45.2"          # ground pad the low side of the shunt is measured from, when it cannot be inferred

[[accept]]
rule = "GP-001"              # a kicad-happy finding that is fine here; ref and net narrow it down
net = "Net-(Q1-G)"
reason = "the gate is referenced to V_Load"

[[accept]]
rule = "voltage.low"         # a v_max declared lower than what the circuit allows, and rightly so
net = "/V_sense"
reason = "the ADC input never sees the op-amp rail"

[[accept]]
id = "3f2a9c01be"            # any finding, by its id: leave the mouse on it to see it
reason = "measured on the prototype: 60 °C"
```

An accepted finding stays in the list as a note and no longer counts for the result of its check. The id is the same in every run while the finding
is about the same thing in the same place.

A `v_max` declared lower than what op-amp outputs or resistors can put on the net is reported, and distances are
judged with the higher voltage.

## Symbol fields

A symbol field in the schematic wins over inference and loses to `cuprum.toml`:
`Cuprum_P` (power in W), `Cuprum_Vmax` (rated volts), `Cuprum_I` (current), `Cuprum_Tmax` (max temperature),
`Cuprum_ThetaJB` (°C/W junction to board), `Cuprum_ThetaJC` (°C/W junction to case), `Cuprum_R` (DC resistance of a fuse, ferrite or other part in series, for
the power tree) and `Cuprum_Heatsink` (`true` when the part sheds its heat elsewhere).

## Your own simulations

Put `*.py` and `*.cir` files in `<project>/cuprum/sims/`. Cuprum runs each one (Python with its own
interpreter, `.cir` with `ngspice -b`) in that folder. A simulation passes when it exits with 0 and
prints no line starting with `FAIL`, `FALLA` or `ERROR`; the last 40 lines of output are shown in the results and the report.

## Results

What did not change since an earlier run is not worked out again, and the slow checks run at the same time in several processes: as many as the cores
and the free memory allow. To use fewer, add to `cuprum.toml`:

```toml
[run]
jobs = 2            # worker processes; 1 = none
memory_gb = 4       # memory they may take together
keep = 20           # runs kept in cuprum-results; older ones are deleted
mesh = "triangles"  # how currents are solved; "grid" is the old way, faster on large planes and wrong on narrow tracks
```

`cuprum-results/` next to the project holds one folder per run: `summary.json`, `findings.json`, the maps (`maps/*.png`, and their values in
`maps/*.npz` for numpy) and `report.html`. The file `latest` has the name of the newest one
(`cuprum-results/<name>/` for each project of a folder that holds several). It is safe to add `cuprum-results/` to the
project's `.gitignore`. See `docs/DESIGN.md` for the full design.

## Development

How the code works today: [docs/DESIGN.md](docs/DESIGN.md). Where it is going: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ROADMAP.md](docs/ROADMAP.md). How to work on an issue: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

GPL-3.0. See [LICENSE](LICENSE).
