# Cuprum — design

Cuprum checks a KiCad 10 project the way a bench test would, before the board is made.
You point it at a project folder; it opens the board in the browser, asks for the
electrical data it cannot infer (currents, voltages, power per part), runs every check and
draws the results on the board.

```
./cuprum.sh ~/projects/my-board          # opens http://127.0.0.1:8765
./cuprum.sh ~/projects/my-board --run    # headless: uses cuprum.toml, writes the report, exit code 1 on errors
```

## Principles

1. **Nothing is guessed silently.** Every input value carries a provenance:
   `declared` (the user typed or confirmed it), `inferred` (derived from the project with a
   stated rule) or `default` (a generic assumption). The report shows it next to every result.
2. **Ask the question backwards when data is missing.** Without a current, a net still gets
   "its narrowest neck carries X A at +ΔT"; without a voltage, a clearance still gets
   "this gap holds X V by IPC-2221B B2".
3. **The real copper is the model.** Every check works on the filled zones, tracks, pads and
   vias of every copper layer (inner layers included), with the thickness from the stackup.
4. **One geometry for drawing and computing.** The viewer draws the same polygons the solvers
   rasterize, so maps line up with the copper exactly.
5. Code, identifiers and docs in English. The user interface text is in Spanish
   (`web/` strings), kept in one `STRINGS` object per JS file so it can be translated later.

## Layout

```
cuprum.sh                 launcher: creates .venv (python3 -m venv --system-site-packages, so
                          pcbnew from KiCad is importable), installs requirements.txt once,
                          runs python -m cuprum "$@"
requirements.txt          numpy scipy shapely pillow
cuprum/
  __main__.py             CLI (argparse): project dir, --port (8765, next free if busy),
                          --no-browser, --run
  project.py              find .kicad_pro/.kicad_pcb/.kicad_sch in the folder; Project dataclass
  board.py                load with pcbnew, fill zones, stackup from the .kicad_pcb s-expression
  geometry.py             shapely geometry per (net, layer); outline; pads; vias; Grid rasterizer
  board_json.py           geometry -> JSON for the viewer (SVG path strings, mm, y down)
  schematic.py            netlist via kicad-cli (kicadxml): components, values, fields, pins, nets
  infer.py                inference rules (see "Inference")
  config.py               cuprum.toml load/save, dataclasses, provenance
  server.py               stdlib ThreadingHTTPServer (no web framework)
  runner.py               runs the checks in a worker thread, emits progress events
  checks/                 one module per check group, registered in checks/__init__.py
  solvers/                dc.py (current/voltage FEM on the grid), thermal.py (coupled)
  report.py               static HTML report (self-contained, same drawing code as the viewer)
  web/                    index.html, app.css, viewer.js, form.js, results.js (no build step)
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
| GET | `/api/board` | board JSON (below), cached; recomputed when the .kicad_pcb mtime changes |
| POST | `/api/reload` | reload project files, returns the new board JSON |
| GET | `/api/config` | current config as JSON (with provenance) merged with inference |
| PUT | `/api/config` | save config JSON -> `cuprum.toml` |
| GET | `/api/infer` | inference results only |
| POST | `/api/run` | start a run, returns `{id}` |
| GET | `/api/run/<id>/events` | Server-Sent Events: `progress`, `check`, `done` |
| GET | `/api/results/latest` | last results JSON |
| GET | `/api/report` | static HTML report of the last run |

Bind to 127.0.0.1 only. All pcbnew access happens in the loader/runner thread, never in
request handlers directly (handlers read cached data).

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
- Pan: drag. Zoom: wheel around the cursor (factor 1.15). "Ajustar" button fits the board.
- Layer panel: one checkbox per copper layer, plus pads, vias, footprints, references.
  "Ver de abajo" mirrors the view (scale(-1,1)) and draws B.Cu on top.
- Hover a pad: tooltip `J1.2 · /V_Load`. Click a pad: select its net (everything else dims to
  0.25 opacity, the net's copper is drawn bright in a highlight group) and emit a
  `pad-click` event with the pad id (form.js uses it in pick mode). Esc clears.
- Overlays API (used by results.js): `viewer.setOverlay(name, {image, bbox} | svgString)`,
  `viewer.clearOverlay(name)`, `viewer.zoomTo(x, y, mm)`, `viewer.mark(id, x, y, severity)`.

## Configuration (cuprum.toml, next to the .kicad_pro)

```toml
[environment]
ambient_c = 30            # °C
airflow = "natural"       # natural | forced
air_speed_ms = 0          # used when forced
copper_rise_c = 10        # allowed temperature rise of the copper
fab = "generic"           # generic | jlcpcb | pcbway: manufacturing rule set

[nets."/V_Load"]
kind = "power"            # power | ground | signal | analog | switching | highspeed
v_max = 60                # V, worst case relative to GND
source = "declared"       # declared | inferred | default

[[currents]]              # one DC case; injections sum to zero
name = "Carga a plena corriente"
net = "/V_Load"
injections = [ { pad = "J1.2", amps = 14.5 }, { pad = "Q1.2", amps = -7.25 }, { pad = "Q2.2", amps = -7.25 } ]
fault_amps = 0            # short-circuit current for the fusing check (0 = skip)

[parts.R5]
power_w = 1.05
heatsink = false          # true: the part sheds its heat elsewhere, not into the board
theta_jb = 0              # °C/W junction to board (0 = report board temperature only)
t_max_c = 125
source = "inferred"

[parts.Q1]
soa = [[1, 60], [10, 6]]  # optional: DC SOA points (V, A) from the datasheet
```

A pad is written `REF.NUMBER`. A free point (when current enters through a wire soldered to a
plane) is `{ x = 30.0, y = 10.0, layer = "B.Cu", amps = … }`.

## Inference (infer.py)

Each rule returns value + provenance `inferred` + a one-line `why` shown in the form.

- **Net voltage from the name**: `+12V`, `12V`, `VCC_5V`, `+3V3`, `3.3V`, `VBUS` (5 V),
  `VBAT` (ask), `GND*`/`*GND`/`VSS` → ground (0 V, kind `ground`).
- **Regulator outputs**: a part whose value or lib id matches a known regulator family
  (AMS1117-x.x, LM1117, AP2112, MCP1700, LM78xx, TPS…, any value with `-3.3`/`-5.0` suffix)
  gives its output net that voltage; its input net gets v_max ≥ output.
- **Power nets**: nets that touch a resistor ≤ 0.1 Ω (shunt), a fuse, a power connector pin
  (connector footprint with pads ≥ 2 mm), a regulator in/out pin, or whose tracks are mostly
  ≥ 0.8 mm wide; ground nets.
- **Switching nets**: net names containing `SW`, `PHASE`, `LX`, or nets between a regulator SW
  pin and an inductor.
- **Analog nets**: nets touching op-amp/comparator/ADC/reference inputs (lib id or value
  matching common families), or names with `SENSE`, `ADC`, `REF`, `VREF`.
- **Copper thickness and layer count** from the stackup.
- **Part power** (only when the needed current is declared): resistor I²R from a current case
  through it; diode Vf·I (Vf 0.45 V Schottky, 0.8 V silicon unless a field says otherwise);
  linear regulator (Vin − Vout)·Iout.
- **Fuse rating** from the value (`2A`, `500mA`) → default `fault_amps` of the nets behind it.
- Part fields win over everything: a symbol field `Cuprum_P`, `Cuprum_Vmax`, `Cuprum_I`,
  `Cuprum_Tmax`, `Cuprum_ThetaJB` is read as `declared`.

## Form (web/form.js)

Right-hand panel with steps; every field shows its provenance as a coloured ring
(declared green, inferred amber, default grey) and the `why` on hover. Editing a field makes it
`declared`. A "Confirmar todo" button turns visible inferred values into declared.

1. **Entorno**: ambient, airflow, speed, copper rise, fab.
2. **Redes**: table of nets sorted power → analog → switching → rest; kind (select), v_max.
   Filter box. Clicking a row highlights the net on the board.
3. **Corrientes**: list of cases. "Nuevo caso" → choose net → pick mode: clicking pads on the
   board adds injections; each gets an amps field and an entra/sale toggle. Shows the sum,
   which must be 0 to save. Optional fault current.
4. **Componentes**: parts with power > 0 or inferred heat; power, heatsink, θjb, Tmax, SOA.
5. **Correr**: button, progress list (one line per check with its state), then the results tab.

Required data missing for a check is listed at the top of step 5 ("sin corrientes declaradas,
el chequeo de densidad informa capacidad, no pasa/falla").

## Checks

Each check module exposes `CHECKS = [Check(id, group, title, needs, run)]`; `run(ctx)` returns
`Result(status, summary, findings, overlays, data)`. `status` is `pass | warn | fail | info |
skipped`; a finding has `severity`, `message`, `where` (x, y, layer, net, refs), `provenance`.

| Group | Check | Method | Pass rule |
|---|---|---|---|
| Integrity | DRC + schematic parity | `kicad-cli pcb drc --schematic-parity --severity-all --refill-zones --format json` | no errors |
| Integrity | ERC | `kicad-cli sch erc --format json` | no errors |
| Integrity | Fab rules | DRC against the bundled `.kicad_dru` of the chosen fab (min track, space, annular ring, drill, hole-to-copper, silk to pad) | no errors |
| Current | Current density | DC solver per current case; current per unit width at each cell vs the IPC-2152 width for `copper_rise_c` | max ratio ≤ 1 |
| Current | Capacity without data | per power net, narrowest neck by erosion between its pads → amps it carries | info |
| Current | Vias | current through each via from the solver vs IPC via capacity (barrel 25 µm) | ≤ 1 |
| Current | Thermal reliefs | spokes of pads in a current path: solver current vs spoke capacity | ≤ 1 |
| Current | Fusing | Onderdonk: the narrowest copper in a fault path must survive `fault_amps` for 1 s | survives |
| Voltage | DC drop | solver: drop between injections, loss in W | drop ≤ 2 % of v_max (warn) |
| Voltage | Ground offset | potential of every analog part's ground pin during each case | ≤ 10 mV warn |
| Voltage | Kelvin sense | for every shunt (R ≤ 0.1 Ω): error voltage seen by the sense nets attached to its pads vs ideal | ≤ 1 % of shunt drop |
| Voltage | Clearance by voltage | min copper distance between every pair of nets with known v_max, vs IPC-2221B (B2 outer uncoated, B1 inner) | meets table |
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

- **dc.py**: grid of `step` mm (default 0.2, coarser automatically if the grid exceeds 3 M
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

`cuprum-results/<timestamp>.json` next to the project plus `latest.json`, and the HTML report.
The results tab lists findings by severity; clicking one calls `viewer.zoomTo` and shows its
marker. Maps (current density, potential, temperature) are overlay images with a colour bar,
one selector per case and layer.
