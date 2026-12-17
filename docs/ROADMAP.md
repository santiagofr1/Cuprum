# Cuprum — roadmap

Phases from today's code to the architecture in [ARCHITECTURE.md](ARCHITECTURE.md). Each phase is a
GitHub milestone (named in Spanish: `F0 · Estabilizar`, `F1 · Modelo de placa` …); each line is an issue. Within a phase, issues are listed in working order; an
issue starts when the ones it depends on are closed.

Rules for every phase:

- The full test suite is green after every merged issue.
- The current interface keeps working until the new one replaces it.
- A bug is reproduced by a test board or case before it is fixed.
- Documentation (`DESIGN.md`, this file, `ARCHITECTURE.md`) is updated in the same pull request.

```
F0 ─► F1 ─► F2 ─┬─► F4 ─► F5 ─► F8
            F3 ─┘      └──► F6 ─► F7
```

F3 can run in parallel with F2. Checks of F6 can be pulled earlier when urgent, written against
`BoardModel`.

## F0 · Stabilize

Fix what the review found and give the suite its own boards, so the restructuring has a safety net.

| Order | Issue | Depends on |
|---|---|---|
| 1 | #22 Own test boards in the repository, one case per bug found | — |
| 2 | #23 The server accepts requests from any web page | — |
| 3 | #26 `cuprum.toml` and results written atomically | — |
| 4 | #27 Saving overwrites changes made outside the web | — |
| 5 | #24 Cancel a run (cooperative, on the current runner) | — |
| 6 | #25 Forms hang during a run | — |
| 7 | #29 Two runs in the same second | — |
| 8 | #54 Energy balance of the thermal solve in the report | — |
| 9 | #90 Run Cuprum in Docker: image, compose, the same image in CI | — |
| 10 | #36 CI with KiCad in a container | #22, #90 |

Exit: the suite runs without `~/Git/cargaelectronica`, inside the Docker image too, and CI is green on every push.

## F1 · Board model

Cuprum stops depending on `pcbnew` (removed in KiCad 11).

| Order | Issue | Depends on |
|---|---|---|
| 1 | #60 `BoardModel`: plain-data board model, first filled by a pcbnew adapter | F0 |
| 2 | #31 Index the board by net once (falls out of #60) | #60 |
| 3 | #55 Snapshot file to run without KiCad | #60 |
| 4 | #61 Move solvers and checks to `BoardModel` (one pull request per group) | #60 |
| 5 | #62 Own `.kicad_pcb` reader, zones refilled by kicad-cli, parity test | #60 |
| 6 | #63 Remove pcbnew and the venv with system site packages | #61, #62 |

Exit: `grep -r pcbnew cuprum/` finds nothing outside `ingest/`; the suite runs in an isolated venv
with only `kicad-cli` installed.

## F2 · Engine

| Order | Issue | Depends on |
|---|---|---|
| 1 | #64 Checks with declared inputs and outputs, graph and cache | #61 |
| 2 | #66 Results per run with stable finding ids (also closes #32) | #64 |
| 3 | #65 Worker processes with progress and cancellation | #64, #55 |
| 4 | #30 Multigrid solver and warm start | — |
| 5 | #56 Adaptive triangular mesh (includes the diagonal track case of #28) | #61 |
| 6 | #67 Worst case corners | #64 |

Exit: a second run without changes takes under a second; Potencia's full run is faster than today's
sequential run; cancelling takes under 2 s.

## F3 · Settings and circuit model

| Order | Issue | Depends on |
|---|---|---|
| 1 | #68 Settings schema with pydantic, tomlkit, versions and migration | F0 |
| 2 | #39 Power tree: regulators with efficiency, input current computed | #68 |
| 3 | #40 Series links between nets | #39 |
| 4 | #41 Voltage budget per load with tolerance and remote sense | #39, #40 |
| 5 | #42 Point to point resistance | #61 |
| 6 | #57 `AGENTS.md`: guide to `cuprum.toml` for agents | #68 |
| 7 | #58 Import a KiPI setup | #39, #40 |

Exit: Potencia and Control are described by a power tree and their current cases come from it.

## F4 · API and clients

| Order | Issue | Depends on |
|---|---|---|
| 1 | #69 `Session` API | #65, #66, #68 |
| 2 | #70 HTTP server on FastAPI with session token | #69 |
| 3 | #71 CLI with Typer, SARIF and JUnit | #69 |
| 4 | #21 MCP server | #69 |
| 5 | #37 Watch mode: run on save | #64, #69 |
| 6 | #72 KiCad plugin over the IPC API | #69 |
| 7 | #38 Findings inside KiCad | #72 |

Exit: web, CLI, MCP and plugin share `Session`; no logic lives in a client.

## F5 · Interface

| Order | Issue | Depends on |
|---|---|---|
| 1 | #73 Svelte 5 + TypeScript + Vite frontend and board viewer | #70 |
| 2 | #74 Settings forms generated from the schema | #73, #68 |
| 3 | #75 Power tree editor | #73, #39 |
| 4 | #76 Review in three panes: inspector, provenance, accept, show in KiCad | #73, #66 |
| 5 | #77 Compare with an earlier run on the board | #76 |
| 6 | #43 Current arrows and vias ranked by current | #73 |
| 7 | #44 Stackup what-if | #73 |
| 8 | #59 CSV export and a thumbnail per finding | #66 |
| 9 | #91 Spreadsheet-style tables | #73, #74 |
| 10 | #92 Probe values at any point of the board | #73, #66 |
| 11 | #93 Adjustable colour scale | #73 |
| 12 | #94 Stackup cross-section to scale | #73 |
| 13 | #95 Two results side by side | #73 |
| 14 | #78 Report as a single-file build of the same components | #73 |

The screens follow [UI.md](UI.md).

Exit: the old `cuprum/web/*.js` and `report.js` are deleted.

## F6 · New checks

| Issue | Note |
|---|---|
| #50 Thermal reliefs on power nets | Highest value for power boards |
| #49 Creepage and clearance by IEC 62368-1 / 60664-1 | Needed for products that are sold |
| #51 More fabrication checks | slivers, mask bridges, silkscreen, drill to copper |
| #47 Reference plane, stubs, differential pairs | |
| #84 Return of high currents across the board | uses the power tree |
| #48 Filters to scope each rule | |
| #46 User rules as checks | public check API |
| #33 Assembled board clearance (A6/A7) | |
| #34 Local convection and radiation coefficient | |
| #35 Via barrel loss as heat | |
| #52 Calibrate the thermal model with measurements | |
| #53 Two-resistor thermal model per part | |
| #85 Mechanics: height, mounting holes, heatsink area | |
| #88 Part data from datasheets | values arrive as `proposed` |

## F7 · Advanced analysis

| Issue | Note |
|---|---|
| #81 Thermal transient | |
| #82 Loop inductance | base for #83 and #45 |
| #83 Coupling between switching and sense nets | |
| #45 PDN impedance (AC) with target impedance | the largest item |
| #86 Loop stability from the schematic | |
| #87 Signal integrity: controlled impedance | |
| #96 3D view of layers, vias and current | after all of F5 |

## F8 · Distribution

| Order | Issue | Depends on |
|---|---|---|
| 1 | #79 Packaging with uv and pyproject; plugin in KiCad's content manager | #63, #72 |
| 2 | #80 Publish the repository | #79 |
