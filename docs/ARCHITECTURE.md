# Cuprum — target architecture

This document describes where Cuprum is going: the layers, the data they exchange, the technology
of each part and the rules every change follows. [DESIGN.md](DESIGN.md) describes the code as it is
today; [ROADMAP.md](ROADMAP.md) lists the phases and issues that take it from one to the other;
[DECISIONS.md](DECISIONS.md) records why each choice was made.

## 1. Goals and constraints

1. **A bench test before the board exists.** Every check works on the real copper of every layer,
   with the thickness from the stackup, and draws its result on the board.
2. **Nothing is guessed silently.** Every input carries its provenance (`declared`, `field`,
   `inferred`, `proposed`, `default`, `missing`) and the report shows it next to every result.
3. **Independent of KiCad's internals.** The `pcbnew` SWIG bindings are deprecated since KiCad 9 and
   removed in KiCad 11. Only the ingest layer knows KiCad; everything else works on plain data.
4. **One engine, many clients.** The web interface, the command line, the MCP server for Claude and
   the KiCad plugin are thin layers over one Python API (`Session`).
5. **Reproducible and testable without KiCad.** A board can be saved as a snapshot and checked on a
   machine without KiCad; the test suite runs on boards that live in this repository.
6. **Reproducible environment, any system.** A Docker image (KiCad 10, ngspice, Python) is the official way to
   run and test Cuprum on Linux, Windows and macOS; running natively stays supported.
7. **Measured accuracy.** Every solver is compared automatically with other tools and closed-form cases;
   the accuracy table is published.
8. **Local and private.** The server binds to 127.0.0.1, nothing leaves the machine.
9. Code, identifiers, documentation and the user interface are in English. Decimal separator is `.`.

## 2. Layers

```
 ┌───────────────────────────────── clients ──────────────────────────────────┐
 │  Web UI (Svelte)   │  CLI (Typer)   │  MCP server   │  KiCad plugin (IPC)  │
 │        │ HTTP + SSE (FastAPI)        │               │                      │
 └────────┴──────────────┬──────────────┴───────────────┴──────────────────────┘
                         ▼
                 Session API  (session.py)            §8
                         │
     ┌───────────────────┼─────────────────────────┐
     ▼                   ▼                         ▼
  Settings +        Engine (plan, cache,       Results store
  CircuitModel      processes, cancel)  §6     (runs, findings,
  §5                     │                      maps, history) §7
     │                   ▼
     │        Checks ── Solvers ── Mesh/Grid
     │                   │
     └─────────► BoardModel (plain data)  §3
                         ▲
        ┌────────────────┤
   .kicad_pcb reader   snapshot file                        §4
   + kicad-cli         (.cuprum)
```

Dependencies only point downwards. A module never imports from a layer above it, and nothing outside
`cuprum/ingest/` imports `pcbnew` or the KiCad IPC client.

## 3. Board model (`cuprum/model/board.py`)

Immutable dataclasses holding only Python, numpy and shapely values. Millimetres everywhere, KiCad
orientation (y grows down), no origin offset.

| Type | Content |
|---|---|
| `BoardModel` | `meta` (name, source path, KiCad version, content hash), `stackup`, `outline`, `nets`, `tracks`, `vias`, `zones`, `footprints`, `pads`, `mask`, `silk`, `rule_areas` |
| `Stackup` | copper layers in stack order (name, thickness µm, provenance), dielectrics (thickness, εr, thermal conductivity), board thickness |
| `Outline` | board polygon with holes; slots and cut-outs listed apart (creepage needs them) |
| `Net` | code, name, net class |
| `Track` | net, layer, start, end, width; arcs with their mid point |
| `Via` | net, position, drill, diameter per layer, layer span, kind (through, blind, buried, micro), tented |
| `Zone` | net, layers, filled polygons per layer, thermal relief gap and spoke width, pad connection mode, priority |
| `Footprint` | ref, value, fpid, side, position, rotation, attributes, courtyard, fab outline, symbol fields, height when known |
| `Pad` | id `REF.NUM`, net, layers, polygon per layer, drill or slot, plated, mask opening per outer layer, zone connection override |

Derived geometry is computed once and cached on the model:

- `copper(net, layer)`: union of zone fill, tracks, pads and via rings of one net on one layer.
- `copper_all(layer)`: the same for every net, keyed by net.
- `index`: an STRtree per layer for proximity queries.

`BoardModel.hash` is a content hash (not the file mtime): the engine cache keys on it.

The viewer JSON (`board_json`) is produced from `BoardModel`, so the picture and the computation use
exactly the same polygons.

## 4. Ingest (`cuprum/ingest/`)

Two adapters produce the same `BoardModel`:

| Adapter | When | How |
|---|---|---|
| `kicad_files/` | default | Own s-expression reader for `.kicad_pcb` (and `.kicad_sch` where needed). Zones are refilled on a temporary copy with `kicad-cli pcb drc --refill-zones --save-board`, then read from their `filled_polygon` entries. `shapes.py` turns every pad shape (circle, rect, oval, roundrect, chamfered, trapezoid, custom primitives) into a polygon and applies the solder mask expansion hierarchy (board, footprint, pad). |
| `snapshot.py` | tests, CI, sharing a case, worker processes | A zip with `model.json` (everything but geometry), `geometry.bin` (shapely WKB) and a format version. No KiCad needed to read it. |

Other KiCad tools are reached through `kicad_cli.py`: schematic netlist (`kicadxml` and `spice`), DRC
and ERC as JSON. They run on temporary copies with timeouts and their temporary paths never reach a
message.

**Parity test.** Where KiCad still has its Python library, every test board is read with it too and compared per net and
layer (symmetric difference of copper area below 0.1 %, same pads, vias and stackup).

## 5. Settings and circuit model

### Settings (`cuprum/model/settings.py`)

- One pydantic v2 schema for everything in `cuprum.toml`: environment, nets, parts, heatsinks, power
  tree, corners, run selection, accepted findings.
- From that schema come: validation on save, the JSON Schema the web forms are generated from, the
  MCP tool schemas and the key table of `AGENTS.md`.
- The file is written with tomlkit, so comments and order written by hand survive a save.
- `schema = N` at the top; migrations upgrade older files when they are opened (keeping a copy of the
  original the first time).
- Saving carries the revision the client read; a file changed in between is a conflict, never
  silently overwritten.

### Provenance

`Value(value, source, why)` stays the carrier of every input. Sources, by precedence:

| Source | Meaning |
|---|---|
| `declared` | written by the person (form or file) |
| `field` | a `Cuprum_*` symbol field |
| `proposed` | written by an agent (MCP) or taken from a datasheet lookup; shown apart until confirmed |
| `inferred` | a rule of `cuprum/infer/`, with its `why` |
| `default` | a generic assumption, with its `why` |
| `missing` | no value |

### Circuit model (`cuprum/model/circuit.py`)

The power tree replaces hand-made current cases as the main electrical input:

- **Sources and regulators**: output and input pins, target voltage and accuracy, efficiency or
  quiescent current, remote sense point, current limit.
- **Loads**: supply and ground pins, current (split evenly or by pin group), voltage tolerance.
- **Series links**: parts that pass DC between nets (shunts, ferrites, fuses, 0 Ω, load switches)
  with their resistance.
- **Scenarios**: which loads draw what at the same time.

Current cases for the solvers are derived from the tree (each regulator's input current computed
from what it feeds, solved from the loads upwards). Hand-made cases remain possible for currents the
tree cannot express (a wire soldered to a plane, a fault).

## 6. Engine (`cuprum/engine/`)

### Checks and artifacts

A check is declared, not just called:

```python
Check(                                     # cuprum/checks/__init__.py
    id="current.density", group="Current", title="Current density",
    needs=["currents"],                    # data the person must provide (shown in Review)
    inputs=("board", "settings.environment", "dc"),    # engine/registry.py; a name of an artifact means all of them
    cost="slow",                           # fast | slow
    run=run_density, run_without=capacity_without_data,
)
```

Results shared between checks (the DC solve of each case, the thermal solve of each scenario, the DRC
report) are **artifacts** with one declared producer. The planner builds the graph from the selected
checks, keeps only what they need and orders it.

### Cache

Each artifact and check result is stored under a key: the hash of its inputs (board hash, the part of
the settings it reads, the corner) plus the version of the code that produces it. Memory first, then
`cuprum-results/.cache/`. Running again without changes recomputes nothing; changing one net
recomputes only what depends on it. This is what makes "run on save" (watch mode) cheap.

### Execution

- Worker processes (`ProcessPoolExecutor`, spawn). A worker loads the board from the snapshot and its
  inputs from the cache; nothing large is pickled.
- Progress goes back through a queue. Cancelling terminates the workers.
- No global lock: settings can be read and saved while a run is going on.
- Two modes: `quick` (only `fast` checks, the default on save) and `full`.
- Process count and memory are bounded (development machine: 14 GB).

### Solvers and meshes (`cuprum/solvers/`, `cuprum/geometry/`)

- The DC solver works on a triangular mesh that is fine on narrow tracks and coarse on planes (`mesh.py`, scipy's Delaunay and
  our own linear elements: `triangle` is not free for commercial use). The uniform grid stays as an option.
- The thermal solver stays on the grid: its cells hold the share of copper of each layer, so narrow tracks are not cut.
- The linear backend is pluggable: sparse direct solve for small systems, conjugate gradients with an
  algebraic multigrid preconditioner (pyamg) for large ones, warm-started from the previous solve.
- Solvers never see KiCad objects, only the board model and numbers.

### Corners

The worst case is a first-class input: copper thickness tolerance, maximum ambient, current factor.
Each corner is its own set of artifacts; a result is the worse of nominal and worst case.

## 7. Results (`cuprum/results.py`)

```
cuprum-results/
  latest                 # the id of the newest run
  20270110-142002-123/
    summary.json         # one line per check: status, summary, elapsed, counts
    findings.json        # every finding with its stable id, location, refs, nets, provenance
    maps/<map id>.npz    # values, and their picture in a .png next to it
    report.html
  .cache/                # engine artifacts
```

- Written atomically (temporary file, then rename).
- **Stable finding id**: hash of (check, rule, sorted refs, sorted nets, location rounded to 1 mm).
  History, accepted findings and run comparison all use it.
- Retention: the last N runs (configurable), always keeping the one history compares with.
- Exports: CSV, JSON, SARIF (code scanning) and JUnit.

## 8. Session API (`cuprum/session.py`)

The single entry point for every client. No HTTP in it.

```python
s = Session.open(path)                 # folder, .kicad_pro, .kicad_pcb or .cuprum snapshot
s.info()                               # project, board summary, what is missing
s.settings() -> SettingsView           # merged values with provenance + revision
s.update_settings(body, base_rev)      # the whole declared values; raises Conflict when the file changed
s.patch_settings(patch, base_rev, proposed=False)   # only what it names; proposed never overwrites a person
s.plan(selection=None, mode="full")    # checks, missing data, estimated time
job = s.run(selection=None, mode="full", jobs=None)   # one at a time
job.events()                           # progress, check, done
job.cancel(); job.wait()
r = s.results("latest")
r.summary(); r.findings(filter, offset, limit); r.map_png(map_id); r.export("sarif")
s.accept(finding_id, reason)
s.compare(run_a, run_b)                # new, fixed, still
s.snapshot(path)
s.kicad_status(); s.show_in_kicad(finding_id); s.mark_in_kicad(run); s.clear_kicad_markers()
```

The corners of §6 are read from the settings, so `run` takes none. [DESIGN.md](DESIGN.md), "Session", lists every call.

## 9. Clients

### HTTP (`cuprum/api/http.py`)

- FastAPI on uvicorn; routes mirror `Session`; pydantic models; OpenAPI published so the frontend
  generates its TypeScript client.
- Run events over Server-Sent Events.
- Security: bind to 127.0.0.1, allowed `Host` only, `Origin` checked, JSON content type required on
  writes, and a random **session token** in the URL the browser opens (as Jupyter does), kept after that in a
  cookie per port; other clients send it in `Authorization`. `CUPRUM_TOKEN` fixes it (containers).

### MCP (`cuprum/api/mcp.py`)

- Official `mcp` Python SDK, stdio transport, `cuprum mcp`.
- Tools mirror `Session` with short answers first and detail on request; maps only as images.
- Values it writes are `proposed`, never `declared`.
- Nothing may reach stdout except the protocol (file descriptor 1 is redirected while working).

### CLI (`cuprum/cli.py`)

```
cuprum open [PROJECT]
cuprum run PROJECT [--mode quick|full] [--only ...] [--skip ...] [--format text|json|sarif|junit] [-o FILE] [--fail-on warn|fail] [--watch]
cuprum snapshot PROJECT -o board.cuprum
cuprum report PROJECT [-o FILE]
cuprum resistance|list|validate|import-kipi PROJECT ...
cuprum trust PROJECT [--yes] [--revoke]     # the user rules of the project (docs/RULES.md)
cuprum mcp [PROJECT]
cuprum bug-report [PROJECT] [-o FILE] [--board]
cuprum plugin install [--dir FOLDER]
```

- Exit codes: 0; 1 problems found; 2 wrong usage or it could not be done.
- No `report --pdf`: print the HTML report from a browser.

### KiCad plugin (`kicad_plugin/`)

- KiCad IPC API plugin (`kicad-python`): a "Check with Cuprum" button in the PCB editor that saves the
  board, opens or reuses a session for the project and opens the browser. It only launches.
- Cross-probing is done by the server (`cuprum/kicad.py`), so it works however Cuprum was started:
  "Show in KiCad" on a finding selects and zooms to its objects in the editor that has that board open,
  and "Mark in KiCad" puts the errors and warnings of the run in its DRC markers (D21).
- A running server is found through a file only its user can read ([DECISIONS.md](DECISIONS.md), D20).

### Running in Docker

- `Dockerfile` on `kicad/kicad:10.0` (kicad-cli), ngspice, the
  Python dependencies installed with uv; a non-root user with the host's UID so written files keep
  their owner.
- `compose.yaml`: the port published on `127.0.0.1:8765` only (the server listens on `0.0.0.0`
  inside); a projects folder mounted where `cuprum.toml` and `cuprum-results/` are written; a memory
  limit.
- The project picker only shows mounted folders when running in a container.
- `./cuprum.sh --docker [PROJECT]` builds or pulls the image, mounts and maps host paths.
- MCP: `docker run -i --rm … cuprum mcp` over stdio.
- The KiCad plugin needs Cuprum running natively: a container cannot reach the socket of the host's KiCad, so there
  `plugin install` refuses and "Show in KiCad" is not offered.

## 10. Frontend (`frontend/` → `cuprum/web/dist/`)

Screens, layout, visual language and interaction: [UI.md](UI.md).

- Svelte 5 + TypeScript + Vite. The built files are committed in `cuprum/web/dist/` so running from
  git needs no Node; CI checks they are up to date.
- API client generated from the OpenAPI schema.
- Components:
  - `BoardView`: layers, nets, pads, vias, footprints, overlays (vector and image), selection, zoom.
    SVG first; the drawing sits behind an interface so it can move to PixiJS (WebGL) for large boards.
  - `PowerTreeEditor` (Svelte Flow): sources → regulators → loads → series links, inferred and
    confirmed.
  - `SettingsTables`: generated from the JSON Schema, a provenance chip on every value.
  - `RunPanel`: selection, modes, progress, cancel.
  - `ReviewPanel`: groups with status rings, the board with the check's map, an inspector with the
    finding, its inputs and their provenance, "Accept with reason" and "Show in KiCad".
  - `CompareView`: new, fixed and remaining findings against an earlier run.
  - `DataGrid`: spreadsheet-style editing of nets, parts, loads and heatsinks (cell editing, ranges,
    copy and paste with spreadsheets, provenance chip per cell), next to the forms.
  - `Probe`: click any point of the board for voltage, current density, temperature, layer and net;
    pinned probes compare points.
  - `ColorScale`: manual or automatic range, saturation, linear or log, colour-blind safe palettes
    (viridis, cividis); the legend and the report keep the scale used.
  - `StackupView`: cross-section drawn to scale with thickness, material, εr and conductivity of
    every layer and their provenance; the stackup what-if is edited here.
  - `SplitView`: two maps side by side with synchronized zoom and pan (before against after, two
    scenarios or layers).
  - Later: a 3D view of layers, vias and current.
- The HTML report is a single-file build of the same components with the data embedded
  (`vite-plugin-singlefile`): no second viewer to maintain.
- Strings live in one place per component; the interface is English.

### What professional tools do and Cuprum keeps

The layout (workflow steps on the left, the board in the centre, properties on the right), the
findings list that jumps to the board, pass/fail tables per load and via, a graphical power tree and
accepted findings with a reason are the same as in HyperLynx, SIwave, PowerDC, Altium's PDN Analyzer
and KiPI. Cuprum differs on purpose in showing the provenance of every value, summarizing in words,
running on save and being a local web page.

### Usage flow

1. **Open**: from KiCad's button, `cuprum open`, or the picker.
2. **Set up**: confirm the inferred power tree, nets and parts; missing data is listed with the
   check it unlocks.
3. **Run**: quick checks run on every save of the board; the full run is on demand.
4. **Review**: one group at a time, findings on the board, accept with a reason or fix in KiCad.
5. **Compare** with the previous run, export the report, or let CI fail the pull request.

## 11. Technology

| Part | Choice | Why |
|---|---|---|
| Core, solvers, checks | Python 3.11+, numpy, scipy, shapely | Written and tested; unmatched numeric ecosystem |
| Linear solves | scipy direct + pyamg-preconditioned CG | Multigrid handles the copper/FR4 contrast that Jacobi does not |
| Triangular mesh | scipy Delaunay + own linear elements | Nothing to compile, no licence limits |
| Hot loops (later, only if profiling says so) | Rust via PyO3 + maturin | Speed where it is measured, no rewrite |
| KiCad files | own s-expression reader + kicad-cli | Survives KiCad 11, works headless |
| Settings | pydantic v2 + tomlkit | One schema for validation, forms, MCP and docs; comments kept |
| HTTP | FastAPI / Starlette + uvicorn | Validation, OpenAPI, SSE, trusted-host middleware |
| MCP | `mcp` Python SDK (FastMCP), stdio | Official |
| CLI | Typer | Subcommands with typed options |
| KiCad plugin | IPC API with `kicad-python` | The supported plugin interface from KiCad 9 on |
| Frontend | Svelte 5, TypeScript, Vite | Small runtime, components shared with the report |
| Board drawing | SVG, PixiJS when needed | Vector precision now, WebGL for big boards |
| Power tree | Svelte Flow (xyflow) | Node editor |
| Plots | uPlot | Light, fast |
| Tests | pytest, hypothesis, Playwright, Vitest | Units, solver properties, interface |
| Environment | uv + pyproject.toml | Reproducible, `uv tool install cuprum` |
| Container | Docker image on `kicad/kicad:10.0`, `compose.yaml` | Same KiCad, ngspice and Python everywhere |
| CI | GitHub Actions on the Cuprum image | The image people run is the one tested |

## 12. Package layout (target)

```
cuprum/
  model/        board.py  circuit.py  settings.py  settings_file.py  values.py
  ingest/       kicad_files/{sexpr,pcb,sch,shapes,outline}.py  kicad_cli.py  snapshot.py
  infer/        nets.py  regulators.py  parts.py  power_tree.py
  geometry/     ops.py  raster.py  mesh.py
  solvers/      linear.py  dc.py  sections.py  thermal.py  thermal_board.py
  engine/       registry.py  graph.py  cache.py  executor.py  context.py
  checks/       one module per group (check ids do not change)
  results/      store.py  findings.py  history.py
  export.py     settings_patch.py
  report/       build.py
  api/          http.py  mcp.py
  session.py
  kicad.py  instances.py  kicad_install.py
  cli.py
  web/dist/     built frontend (committed)
frontend/       Svelte + TypeScript sources
kicad_plugin/   IPC API plugin
Dockerfile, compose.yaml
tests/
  boards/<name>/   small KiCad projects made for testing, with cuprum.toml, snapshot and expected values
docs/
```

## 13. Testing

| Level | What | Where |
|---|---|---|
| Unit | model, readers, settings, findings ids | `tests/unit/` |
| Solver properties | conservation of current, symmetry, energy balance, refinement convergence (hypothesis) | `tests/solvers/` |
| Golden boards | each test board with values computable by hand; a healthy twin for every defect | `tests/boards/` |
| Reader parity | own reader against pcbnew, where it is installed | `tests/test_reader_parity.py` |
| Validation | the same test boards through padne, KiPI, kicad-irdrop, Elmer FEM and closed-form cases; an accuracy table per check; tolerances fail CI (own Docker image `cuprum-validation`) | `tests/validation/` |
| Interface | Playwright on the built frontend; Vitest for components | `tests/ui/`, `frontend/` |
| Performance | time and memory budgets per board for quick and full runs | `tests/perf/` |

Test boards are generated by scripts where possible, so a case is reproducible, a parameter can be
varied and the expected value is computed next to it. Every bug enters with a test board or case that
reproduces it, before the fix.

## 14. Migration

The move is incremental: the full suite stays green after every step and the current interface keeps
working until the new one covers it. Phases and issues are in [ROADMAP.md](ROADMAP.md).
