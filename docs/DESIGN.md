# Cuprum — design

Cuprum checks a KiCad 10 project the way a bench test would, before the board is made.
You point it at a project folder; it opens the board in the browser, asks for the
electrical data it cannot infer (currents, voltages, power per part), runs every check and
draws the results on the board.

```
./cuprum.sh                              # opens http://127.0.0.1:8765 on the project picker
./cuprum.sh ~/projects/my-board          # opens that project directly (folder, .kicad_pro or .kicad_pcb)
./cuprum.sh ~/projects/my-board --run    # headless (needs a project): uses cuprum.toml, writes the report, exit code 1 on errors
```

## Principles

1. **Nothing is guessed silently.** Every input value carries a provenance:
   `declared` (present in `cuprum.toml`), `field` (a `Cuprum_*` field of the schematic symbol),
   `inferred` (derived from the project by a rule in `infer.py`, with a short English `why`),
   `default` (a generic assumption, with `why`) or `missing` (no value yet). The report shows it
   next to every result.
2. **Ask the question backwards when data is missing.** Without a current, a net still gets
   "its narrowest neck carries X A at +ΔT"; without a voltage, a clearance still gets
   "this gap holds X V by IPC-2221B B2".
3. **The real copper is the model.** Every check works on the filled zones, tracks, pads and
   vias of every copper layer (inner layers included), with the thickness from the stackup.
4. **One geometry for drawing and computing.** The viewer draws the same polygons the solvers
   rasterize, so maps line up with the copper exactly.
5. Code, identifiers, docs and the whole user interface are in English (`web/` strings live in one
   `STRINGS` object per JS file). Decimal separator is always `.`.

## Layout

```
cuprum.sh                 launcher: creates .venv (python3 -m venv --system-site-packages, so
                          pcbnew from KiCad is importable), installs requirements.txt once,
                          runs python -m cuprum "$@"
requirements.txt          numpy scipy shapely pillow
cuprum/
  __main__.py             CLI (argparse): optional project, --port (8765, next free if busy),
                          --no-browser, --run (needs a project)
  project.py              find .kicad_pro/.kicad_pcb/.kicad_sch in the folder; Project dataclass
  store.py                BoardStore: the lock, the current run and one `State` (project, board, facts,
                          netlist, inferred, cached board JSON, last results) replaced as a whole when a
                          project is opened; `Busy` while a run is active
  picker.py               recent list (~/.config/cuprum/recent.json), folder browsing, project search
  board.py                load with pcbnew, fill zones, stackup from the .kicad_pcb s-expression,
                          board_facts(): plain-python pads/nets/tracks summary for the inference
  geometry.py             shapely geometry per (net, layer); outline; pads; vias; Grid rasterizer
  board_json.py           geometry -> JSON for the viewer (SVG path strings, mm, y down)
  values.py               Value(value, source, why): the provenance carrier
  schematic.py            netlist via kicad-cli (kicadxml): components, values, fields, pins, nets;
                          parse_value / parse_rating
  infer.py                inference of nets and regulators (see "Inference"); infer_parts.py: heat
                          candidates, limits, ratings, part_power()
  config.py               cuprum.toml load/save (hand-written serializer), dataclasses, merged();
                          config_validate.py: validation of declared values before saving
  server.py               stdlib ThreadingHTTPServer (no web framework); re-exports BoardStore
  runner.py               runs the checks in a worker thread, emits progress events
  checks/                 one module per check group, registered in checks/__init__.py
  solvers/                dc.py (current/voltage FEM on the grid), thermal.py (coupled)
  report.py               static HTML report (self-contained, same drawing code as the viewer)
  web/                    index.html, app.css, picker.css, picker.js, viewer.js (+ viewer_panel.js),
                          form.js with one form_*.js per tab, results.js (no build step)
tests/                    pytest; uses the boards in $CUPRUM_BOARDS (default
                          ~/Git/cargaelectronica) and skips when they are missing
docs/DESIGN.md            this file
```

## Board model

- Copper layers: `board.GetEnabledLayers().CuStack()`, in stack order. Names `F.Cu`, `In1.Cu`… `B.Cu`.
- Copper thickness and dielectric thickness per layer: parsed from `(setup (stackup (layer …)))`
  in the `.kicad_pcb` file. When missing: 35 µm, 1.6 mm board, `default` provenance.
- Zones are filled with `pcbnew.ZONE_FILLER` before reading.
- Geometry per (net, layer) = union of filled zone polygons + tracks (segment buffered by
  width/2; arcs approximated) + pads on that layer. Vias join the layers they span.
- Coordinates: millimetres, KiCad orientation (y grows down). No origin offset anywhere:
  points the user clicks are stored in board coordinates as KiCad shows them.

## API (server.py)

| Method | Path | Body / result |
|---|---|---|
| GET | `/` and `/static/*` | `web/` files |
| GET | `/api/state` | `{project: null \| {name, dir, pro}}` |
| GET | `/api/recent` | `[{name, pro, dir, opened_at, exists}]` from `~/.config/cuprum/recent.json`, newest first, max 15 (a project goes to the top when opened) |
| DELETE | `/api/recent?pro=<path>` | removes one entry, returns the list |
| GET | `/api/browse?dir=<path>&hidden=1` | `{dir, parent, entries: [{name, path, kind: dir\|project, has_project}]}`; default dir = home; folders sorted, hidden folders omitted unless `hidden=1`, `.kicad_pro` files as `project` entries, symlinks resolved; unreadable folder: 403 `{error}` |
| GET | `/api/search?q=<text>&root=<path>` | `{root, results: [{name, pro, dir}], truncated}`: `.kicad_pro` files under root (default home) whose file name or parent folder contains q (case-insensitive); depth ≤ 8, skips hidden folders, `.git .venv venv node_modules __pycache__ .cache snap` and `*-backups`; stops at 200 results or 3 s (`truncated: true`) |
| POST | `/api/open` | body `{path}` (folder, .kicad_pro or .kicad_pcb): loads it like the CLI (same English errors, 400), adds it to recent, returns `{project, board}`; 409 while a run is active |
| GET | `/api/board` | board JSON (below), cached; recomputed when the .kicad_pcb mtime changes |
| POST | `/api/reload` | reload project files, returns the new board JSON |
| GET | `/api/config` | merged JSON for the form: every field `{value, source, why}`, nets sorted power, ground, switching, analog, highspeed, signal, heat-candidate parts, declared values, enums |
| PUT | `/api/config` | declared values only (same structure as the toml); validated, saved to `<project>/cuprum.toml`; returns the merged JSON or 400 `{errors: [{path, message}]}` |
| GET | `/api/infer` | inference results only |
| POST | `/api/run` | start a run, returns `{id}`; 409 while one is active |
| GET | `/api/run/<id>/events` | Server-Sent Events: `progress` (`{phase: "start", checks}` first, then `{check, state: "running"}` and `{check, message}`), `check` (`{id, group, title, status, summary, elapsed_s, findings, overlays}`), `done` (`{id, counts, elapsed_s}`); the run holds the board lock |
| GET | `/api/results/latest` | last results JSON |
| GET | `/api/checks` | the check plan, computed from cached state (needs vs merged config, no pcbnew, never waits for a run): `[{id, group, title, needs, missing: [{need, message, tab}], has_fallback}]` (the Run tab lists `missing`) |
| GET | `/api/report` | static HTML report of the last run |

Bind to 127.0.0.1 only. All pcbnew access happens in the loader/runner thread, never in
request handlers directly (handlers read cached data). Without a loaded project every project
endpoint answers 409 `{error: "No project loaded"}`. The loaded project is one `State` object
(`store.py`) swapped under the lock; `POST /api/open` is refused (409) while a run is active.

## Project picker (web/picker.js)

Shown when `/api/state` has no project and when the header button "Open project" is pressed. A
760 px centered column over the board view: title "Open a KiCad project"; search box (debounce
300 ms, Enter opens the first or the highlighted result, arrows move; label "in: <root>" with a
"change" link that sets the root to the folder being browsed; root defaults to home); "Recent"
(name, dimmed path, "2 h ago", missing files dimmed with a Remove button); "Browse" (breadcrumb
with clickable segments, Up, folders with an amber ring and a "KiCad" tag when they hold a
.kicad_pro, project files open on click). While loading it shows "Loading board and schematic…";
errors appear inline. After opening, the page swaps to the board without reloading
(`form.reset()`, `results.reset()`, `viewer.setBoard`), the tab title becomes
"Cuprum · <project>" and the project path is the tooltip of the name in the header.

## Board JSON (viewer input)

```json
{
  "project": "Potencia",
  "bbox": [x0, y0, x1, y1],
  "outline": "M … Z",
  "layers": [{"name": "F.Cu", "index": 0, "copper_um": 70}, …],
  "nets": [{"code": 3, "name": "/V_Load"}, …],
  "copper": {"F.Cu": [{"net": 3, "d": "M … Z M … Z"}], …},
  "pads": [{"id": "J1.2", "ref": "J1", "num": "2", "net": 3,
            "layers": ["F.Cu", "B.Cu"], "x": 0, "y": 0, "drill": 1.3, "d": "M … Z"}],
  "vias": [{"x": 0, "y": 0, "dia": 0.6, "drill": 0.3, "net": 3, "layers": ["F.Cu", "B.Cu"]}],
  "footprints": [{"ref": "R5", "value": "20m", "side": "F", "x": 0, "y": 0,
                  "bbox": [x0, y0, x1, y1], "d": "courtyard/fab outline path"}]
}
```

Paths: each polygon ring becomes `M x y L x y … Z`, holes as extra rings, drawn with
`fill-rule="evenodd"`. Coordinates rounded to 0.001 mm; zone outlines simplified with
shapely `simplify(0.005)`.

## Viewer (web/viewer.js)

- One inline `<svg>` with `viewBox` in mm. Groups in draw order: outline, copper layers
  (bottom first), vias, pads, footprints (outline + reference text), overlays (results),
  highlight.
- Colours: F.Cu `#c83434`, B.Cu `#4d7fc4`, inner layers `#c2a000`, `#3fa34d`, `#a050c0`, …;
  copper at 0.75 opacity, pads `#d4a017`, vias `#b0b0b0`, outline `#d0d0d0` on a `#111` background.
- Pan: drag. Zoom: wheel around the cursor (factor 1.15). "Fit" button fits the board.
- Layer panel: one checkbox per copper layer, plus pads, vias, footprints, references.
  "View from below" mirrors the view (scale(-1,1)) and draws B.Cu on top.
- Hover a pad: tooltip `J1.2 · /V_Load`. Click a pad: select its net (everything else dims to
  0.25 opacity, the net's copper is drawn bright in a highlight group) and emit a
  `pad-click` event with the pad id (form.js uses it in pick mode). Esc clears.
- Overlays API (used by results.js): `viewer.setOverlay(name, {image, bbox} | svgString)`,
  `viewer.clearOverlay(name)`, `viewer.zoomTo(x, y, mm)`, `viewer.mark(id, x, y, severity)`.

## Configuration (cuprum.toml, next to the .kicad_pro)

`cuprum.toml` stores **only declared values**. Everything else is recomputed by `infer.py` on every
load, so the file never goes stale. The provenance of a value is therefore:

| Source | Meaning |
|---|---|
| `declared` | present in `cuprum.toml` |
| `field` | a symbol field `Cuprum_P`, `Cuprum_Vmax`, `Cuprum_I`, `Cuprum_Tmax`, `Cuprum_ThetaJB`, `Cuprum_Heatsink`; wins over inferred, loses to declared |
| `inferred` | a rule in `infer.py`, with a `why` string in English |
| `default` | a generic assumption, with `why` |
| `missing` | no value (for example the power of a part nobody told us about) |

Precedence: declared > field > inferred > default. The file starts with the comment
`# Cuprum settings for <project>. Only values you declared are stored; the rest is inferred on every run.`

```toml
[environment]
ambient_c = 30            # °C
airflow = "natural"       # natural | forced
air_speed_ms = 0          # used when forced
copper_rise_c = 10        # allowed temperature rise of the copper
fab = "generic"           # generic | jlcpcb | pcbway: manufacturing rule set
copper_um = { "F.Cu" = 70, "B.Cu" = 70 }   # optional per-layer copper thickness, overrides the stackup

[nets."/V_Load"]
kind = "power"            # power | ground | signal | analog | switching | highspeed
v_max = 60                # V, worst case relative to GND

[[currents]]              # one DC case; injections sum to zero
name = "Full load"
net = "/V_Load"
injections = [ { pad = "J1.2", amps = 14.5 }, { pad = "Q1.2", amps = -7.25 }, { pad = "Q2.2", amps = -7.25 } ]
fault_amps = 0            # short-circuit current for the fusing check (0 = skip)

[parts.R5]
power_w = 1.05
heatsink = false          # true: the part sheds its heat elsewhere, not into the board
theta_jb = 0              # °C/W junction to board (0 = report board temperature only)
t_max_c = 125

[parts.Q1]
soa = [[1, 60], [10, 6]]  # optional: DC SOA points (V, A) from the datasheet
```

A pad is written `REF.NUMBER`. A free point (when current enters through a wire soldered to a
plane) is `{ x = 30.0, y = 10.0, layer = "B.Cu", amps = … }`.

Validation on save (`PUT /api/config`, errors in English as `{errors: [{path, message}]}`):
a case has at least 2 injections, at least one entering (> 0) and one leaving (< 0) ("A case needs at least one entry and one exit point"); injections sum to 0 within 1e-6 A; every pad exists on the board and is on the case's net; a free
point lies inside copper of that net on that layer; kinds come from the enum; numbers are finite
and ≥ 0 where it makes sense.

## Inference (infer.py)

`infer(project, board_facts, netlist)` returns an `Inferred` in which every value is
`Value(value, source, why)`. The netlist comes from `kicad-cli sch export netlist --format kicadxml`
(cached by the mtime of the project's schematic files); without a schematic the rules work from the
board alone. Pin functions are normalised (KiCad appends `_<pin>`). The `why` is one short English
line naming the parts, e.g. "AMS1117-3.3 (U10): 3.3 V output" or "Name says 12 V rail".

- **Net voltage from the name** (last path component, case-insensitive): `^\+?(\d+)V(\d+)?`
  (`12V`, `+3V3` → 3.3, optional suffix such as `_ESP` or `A`), `^\+?(\d+\.\d+)V`,
  `V(CC|DD|IN|OUT)?_?(\d+)V(\d*)`, `VBUS` → 5. Ground: `^(A|D|P)?GND\w*$`, `\w*GND$`, `VSS`,
  `0V` → kind `ground`, 0 V. A named rail is kind `power`.
- **Regulators**: value or lib part matches `(AMS|LM|LD|AP|MCP|XC|TLV|TPS|RT|MP|LMR|LM2596|L78|78)\w*`
  and the part has an input pin (VIN/IN/VI), an output pin (VO/VOUT/OUT/SW/LX/PH) and GND or FB.
  Output voltage from a `-3.3`/`-5.0`/`33`/`50` suffix (and `78xx`); when unreadable and FB has a
  resistor divider to the output net and GND: Vout = Vref·(1 + Rtop/Rbot), Vref from the `FB_VREF` table in `infer.py` (datasheet values with their URL: MP2307, MP1584,
  MP2315 0.791 V, LM2596, LM2576, TPS5430, TPS54331, XL4015, AP3012, MT3608) or 0.8 V as a `default`
  assumption, said in the `why`; it never overrides a voltage given by the net name, it only adds a
  note). The output net gets the voltage, the input net gets v_max ≥ output ("input of regulator").
- **Switching nodes**: a net on a regulator SW/LX/PH pin that also touches an inductor → kind
  `switching`, v_max = regulator input voltage when known.
- **Power nets** (kind `power`): the net touches a resistor ≤ 0.1 Ω (shunt), a fuse (F*), a regulator
  VIN/VOUT pin, a connector pad with drill > 1.0 mm or pad ≥ 2 mm (pin headers are excluded: their
  1.0 mm drills are signals), or its tracks are mostly ≥ 0.8 mm wide (length-weighted).
- **Analog nets**: a name containing SENSE, ADC, REF, VREF, NTC, ISET or DAC, or a pin of an
  op-amp/comparator/ADC/DAC/reference part (`(LM|TL|OPA|AD|MCP|LMV|TLV|INA|MAX|LT)\d+`) with a
  function like `+`, `-`, `IN+`, `IN-`, `VREF`, `REF`, `CH\d`, `AIN\d`. The name rule runs before the
  power rules (so `/SENSE_P` on a connector stays analog); the pin rule runs after them.
- **Fast nets**: SDA/SCL/SCK/MOSI/MISO → `signal` (I2C/SPI); USB D+/D-, CLK, DP/DM → `highspeed`.
  Everything else is `signal`.
- **v_max of other nets**: connector value such as `XT30 12 V`, propagation through series
  diodes/fuses/ferrites, otherwise the highest voltage of the supply (`power_in`) pins of the parts
  on the net; missing when not obvious.
- **Fuses**: F* with a value like `2A`/`500mA` → default `fault_amps` of the nets they touch.
- **Environment, copper**: copper thickness per layer from the stackup (`inferred`, else 35 µm
  `default`); ambient 25 °C, natural air, 0 m/s, copper rise 10 °C, fab generic: all `default`.
- **Heat candidates** (`infer_parts.py`): shunts, regulators, diodes (not small-signal) /
  transistors / inductors on power nets, resistors on power nets that are ≤ 100 Ω or have no chip
  package, resistors rated ≥ 1 W, and any part with a `Cuprum_P` field. Power is `missing` unless a
  field gives it. `part_power(inf, ref, currents)` computes it once cases are declared: resistor I²R
  when a pad of the resistor is an injection, diode Vf·I (0.45 V for SS/SB/MBR/BAT/1N58/Schottky,
  else 0.8 V), linear regulator (Vin − Vout)·Iout with Iout the declared outgoing current on the
  output net. Tmax 125 °C (MCU modules ESP32/WROOM/STM32: 85 °C); TO-220/247/264 transistors are
  inferred to have a heatsink.
- **Ratings for later checks**: rated volts/watts from the value (`10uF/50V`, `2.2k 3W`) or
  `Cuprum_Vmax`; chip package (0402…2512) from the footprint name, with its default resistor watts.

## Form (web/form.js and form_*.js)

Right-hand panel. At the top a legend of the provenance rings; every editable field is wrapped in a
2 px ring: declared `#3fb950`, field `#58a6ff`, inferred `#d29922`, default `#6e7681`, missing
`#f85149` dashed. Hovering shows the `why` in a small tooltip. Editing a field makes it `declared`
and the form dirty. A sticky footer has "Save" (`PUT /api/config`), "Confirm all visible"
(copies the visible inferred/field values into declared) and a dirty indicator; server errors are
listed in the footer and shown next to the field. No emojis; state is colour and rings. All strings
live in a `STRINGS` object per file.

1. **Environment**: ambient, airflow (natural/forced), air speed (enabled only when forced), copper
   rise, fab (generic/jlcpcb/pcbway), and a read-only stackup table (copper µm per layer with its
   provenance).
2. **Nets**: table name / kind (select) / V max, a filter box and the checkbox "power and
   analog only" (on by default; also keeps switching nets). Clicking a row selects the net on the board.
3. **Currents**: list of cases, each with a ring that is green when its sum is 0 and red when not.
   "New case" asks a name and a net (searchable select). "Pick pads" toggles pick mode: clicking
   a pad of that net adds an injection row (pad id, amps, in/out toggle for the sign); a pad of
   another net shows a message and is ignored. "Free point" stores the clicked board point
   (x, y, topmost visible layer) when it lies on copper of the case net. While a case is selected the
   injections are drawn on the board (green in, orange out) and the running sum is shown (red when
   ≠ 0). Fault current field (default from the fuse). Esc leaves pick mode.
4. **Parts**: table ref / value / P (W) / heatsink / θjb / Tmax of the heat candidates (plus any
   part with declared values); clicking a row zooms to the footprint and outlines it.
5. **Run** (`results.js`): missing data at the top with links to the tab that fills it, the Run button, one
   row per check (CSS spinner while running), counts by status, findings grouped by check and sorted
   error, warning, info (click: `viewer.zoomTo(x, y, 6)` + mark + select its net; each shows its provenance
   tags), a maps selector (check · case · layer) with colour bar and opacity slider, and the latest stored
   result loaded on startup. The copper table of the Environment tab is editable (`copper_um`).

Viewer API used by the form: `viewer.selectNet(code)`, `viewer.selectFootprint(ref)`,
`viewer.setPicker(fn)` (clicks go to `fn({kind: pad|copper|none, pad, net, netName, x, y, layer})`),
`viewer.mark(id, x, y, severity|"in"|"out", r)`, `viewer.clearMarks()`.

## Checks

Check modules register their checks with `register(Check(id, group, title, needs, run, run_without=None))`
(`checks/__init__.py`; `checks/context.py` has the `Context`; the user interface and all result text are English); `run(ctx)` returns
`Result(status, summary, findings, overlays, data)`. `status` is `pass | warn | fail | info |
skipped`; a finding has `severity`, `message`, `where` (x, y, layer, net, refs), `provenance`.

| Group | Check | Method | Pass rule |
|---|---|---|---|
| Integrity | DRC + schematic parity | `kicad-cli pcb drc --schematic-parity --severity-all --refill-zones --format json` | no errors |
| Integrity | ERC | `kicad-cli sch erc --format json` | no errors |
| Integrity | Fab rules | DRC against the bundled `.kicad_dru` of the chosen fab (min track, space, annular ring, drill, hole-to-copper, silk to pad) | no errors |
| Current | Current density | DC solver per current case (cases that are not solvable, i.e. without an entry and an exit point, are skipped with an info finding); findings give x, y and the nearest pad of the case net ("near J1.2 at (x, y)"); I_local = Js × local width (EDT based) vs the IPC-2221 current (k 0.048 outer, 0.024 inner) for `copper_rise_c`; cells within 1 mm of an injection pad are skipped (radial spreading) | max ratio ≤ 1 (warn > 0.8) |
| Current | Capacity without data | per power net, narrowest neck by erosion between its pads → amps it carries | info |
| Current | Vias | current through each via from the solver vs IPC via capacity (barrel 25 µm) | ≤ 1 |
| Current | Thermal reliefs | spokes of pads in a current path: solver current vs spoke capacity | ≤ 1 |
| Current | Fusing | Onderdonk: the narrowest copper in a fault path must survive `fault_amps` for 1 s | survives |
| Voltage | DC drop | solver: drop between injections, loss in W | drop ≤ 2 % of v_max (warn) |
| Voltage | Ground offset | potential of every analog part's ground pin during each case | ≤ 10 mV warn |
| Voltage | Kelvin sense | for every shunt (R ≤ 0.1 Ω) with a pad on a case net (not a ground net): V(sense pad) − V(shunt pad) for the resistor/IC pads on the same net that also touch an analog net, vs I·R | ≤ 1 % of shunt drop (warn 0.5 %) |
| Voltage | Clearance by voltage | min copper distance between every pair of nets with known v_max and more than 15 V between them (STRtree `dwithin`), vs IPC-2221B Table 6-1 (B2 outer uncoated, B1 inner; above 500 V the per-volt term is added to the 301-500 V value). Without voltages: the tightest gap per layer and the voltage it holds | meets table |
| Thermal | Coupled heat map | 2D FD per layer with vertical coupling through FR4 and vias; sources = part power + copper I²R from the solver; convection natural (h from plate correlation) or forced; radiation ε = 0.9 linearised | every part ≤ t_max, copper rise ≤ copper_rise_c |
| Thermal | Junction | board temperature under the part + P·θjb | ≤ t_max |
| Thermal | Thermal vias | hot parts (> 0.5 W) with an exposed pad: vias under the pad | ≥ 1 per 0.25 W (warn) |
| Parts | Resistor power | P from the cases vs package rating (0402 1/16, 0603 1/10, 0805 1/8, 1206 1/4, 2010 3/4, 2512 1 W, or field) derated to 50 % at the board temperature | ok |
| Parts | Capacitor voltage | net v_max across the cap vs rated voltage from value/field; ceramics < 2× margin warn (DC bias) | ok |
| Parts | Diode / MOSFET voltage | v_max across vs rated from field (`Cuprum_Vmax`) | ok |
| Parts | SOA | declared SOA points vs (v_max, current) of the part | inside |
| Switching | Hot loop | area enclosed by the copper path regulator input cap → IN → GND → cap (from the copper, not pad centres) | < 50 mm² warn |
| Switching | Switch node proximity | distance from switching nets to analog nets on any layer | ≥ 5 mm warn |
| EMC | Return path | tracks of highspeed/switching nets crossing a gap in the reference plane of the adjacent layer | none |
| EMC | Decoupling distance | each IC power pin to the nearest capacitor on the same net | ≤ 3 mm warn |
| EMC | kicad-happy | runs its EMC analyser if installed, imports findings as warn | info |
| Assembly | Fiducials, test points | ≥ 2 fiducials on each populated side; a test point or exposed pad on every power net | warn |
| Assembly | Courtyards | overlap of courtyards | none |
| Circuit | SPICE | if every part of a subcircuit has `Sim.*` fields: `kicad-cli sch export netlist --format spice` + ngspice `.op`, report currents | info |
| Circuit | User simulations | runs `*.py`/`*.cir` in the project's `cuprum/sims/` folder, pass/fail by exit code | ok |
| History | Changes | compare with the previous `cuprum-results/<timestamp>.json`: new or worse findings | info |

## Solvers

- **dc.py** (`solvers/width.py` holds the width, medial axis and IPC/Onderdonk formulas): the grid covers only the net's bbox + 1 mm; vias and plated holes join every adjacent copper pair they span, spread over the cells of the barrel; the reference nodes are eliminated (Dirichlet), direct solve up to 400 k unknowns, Jacobi-preconditioned CG above; grid of `step` mm (default 0.2, coarser automatically if the grid exceeds 3 M
  cells); one node per copper cell per layer; sheet conductance `t/ρ` between neighbours;
  vias and plated holes join their layers with barrel conductance; injections spread over the
  pad's cells; reference = first injection; solve only the component connected to it
  (`connected_components`), report pads that are not connected. Output: potential per cell,
  current density per cell (A/mm, from the potential gradient × sheet conductance), current per
  via.
- **thermal.py**: grid 0.5 mm; one node per cell per layer; in-plane conductance
  `k_FR4·t_layer + k_Cu·t_cu·fill`; vertical between layers through the dielectric
  (`k_FR4·A/d`) plus vias (`k_Cu·π·d·25µm/L`); convection + radiation on the outer faces;
  heat from parts spread over their pads, copper I²R from the dc solver. Two passes: copper
  resistance is updated with the first temperature map (+0.393 %/°C).

## Results

`cuprum-results/<timestamp>.json` next to the project plus `latest.json` (overlay PNGs inline as base64, at most 1500 px), and the HTML report (later phase).
Overlays: `{id, title, kind: "image", layer, case, png_base64, bbox, colorbar: {min, max, unit, label, stops}}`.
`--run` prints `[PASS|WARN|FAIL|INFO|SKIP] Group · Title — summary` per check and exits 1 on any FAIL.
Fab rules: `cuprum/fab/{generic,jlcpcb,pcbway}.kicad_dru` (rule names start with `fab:`), copied over the project's own `.kicad_dru` in a temporary copy of the project.
The results tab lists findings by severity; clicking one calls `viewer.zoomTo` and shows its
marker. Maps (current density, potential, temperature) are overlay images with a colour bar,
one selector per case and layer.
