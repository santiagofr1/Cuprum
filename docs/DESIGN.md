# Cuprum — design

> This document describes the code as it is today. Where it is going: [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md) and [DECISIONS.md](DECISIONS.md).

Cuprum checks a KiCad 10 project the way a bench test would, before the board is made.
You point it at a project folder; it opens the board in the browser, asks for the
electrical data it cannot infer (currents, voltages, power per part), runs every check and
draws the results on the board.

```
./cuprum.sh                              # opens http://127.0.0.1:8765 on the project picker
./cuprum.sh open ~/projects/my-board     # opens that project directly (folder, .kicad_pro or .kicad_pcb)
./cuprum.sh run ~/projects/my-board      # headless: uses cuprum.toml, writes the report, exit code 1 on errors
```

## Principles

1. **Nothing is guessed silently.** Every input value carries a provenance:
   `declared` (present in `cuprum.toml`), `field` (a `Cuprum_*` field of the schematic symbol),
   `inferred` (derived from the project by a rule in `infer.py`, with a short English `why`),
   `default` (a generic assumption, with `why`) or `missing` (no value yet). The report shows it
   next to every result.
2. **Ask the question backwards when data is missing.** Without a current, a net still gets
   "its narrowest neck carries X A at +ΔT"; without a voltage, a clearance still gets
   "this gap holds X V by IPC-2221C" (B1, B2 or B4; B5, A6 or A7 on an assembled board).
3. **The real copper is the model.** Every check works on the filled zones, tracks, pads and
   vias of every copper layer (inner layers included), with the thickness from the stackup.
4. **One geometry for drawing and computing.** The viewer draws the same polygons the solvers
   rasterize, so maps line up with the copper exactly.
5. Code, identifiers, docs and the whole user interface are in English (`web/` strings live in one
   `STRINGS` object per JS file). Decimal separator is always `.`.

## Layout

```
cuprum.sh                 launcher: creates .venv (on its own, python3 3.11 or newer), installs requirements.txt once,
                          runs python -m cuprum "$@"
                          `--docker` (anywhere in the arguments) runs the same in the image instead, see "Docker"
requirements.txt          what the program needs
kicad_plugin/             the KiCad plugin, "Check with Cuprum" (see "KiCad")
Dockerfile, compose.yaml, .dockerignore   the image (targets runtime and test) and its compose services
cuprum/
  __main__.py             python -m cuprum
  cli.py                  the command line, on Typer (see "Command line"); legacy.py: its forms of before the subcommands
  agents.py               `list` (the board and what is inferred, as JSON) and `validate` (cuprum.toml: the schema, the board,
                          the power tree and what has no data); neither writes or migrates anything
  schema_doc.py           the key tables of AGENTS.md from the JSON Schema, plus where each value is found; a test fails when
                          they are out of date (`python -m cuprum.schema_doc AGENTS.md`)
  project.py              find .kicad_pro/.kicad_pcb/.kicad_sch in the folder; Project dataclass
  session.py              Session, the API of every client (see "Session"): the one `State` (project, board, facts, netlist,
                          inferred, cached board JSON, last results), settings, runs (Job), results, the other actions
  settings_patch.py       a partial change of cuprum.toml merged by name; what a person declared is kept from proposed ones
  export.py               a run as JSON, CSV, SARIF 2.1.0 or JUnit
  kicad.py                a running KiCad over its IPC API: show a finding, DRC markers (see "KiCad"); instances.py: the
                          servers that are running; kicad_install.py: `plugin install`
  picker.py               recent list (~/.config/cuprum/recent.json), folder browsing, project search
  model/board.py          BoardModel and its parts (layers, tracks, vias, zones, pads, footprints): plain data in mm, the only
                          board the rest of the program sees; copper(net, layer) and mask_openings(layer), worked out once
  model/encode.py         BoardModel to bytes and back (JSON + WKB), also the base of BoardModel.content_hash
  ingest/                 readers that make a BoardModel: load_board(path); snapshot.py (see "Snapshots"); kicad_files/, the reader of
                          .kicad_pcb (see "Reading a board"): sexpr.py (syntax), kicad_cli.py (filled zones), pcb.py (items),
                          shapes.py (polygons of pads and drawings, outlines), stackup.py
  board.py                board_facts(): pads/nets/tracks summary for the inference
  solvers/mesh.py         triangles for the copper of a net; dc_mesh.py solves on them
  iec60664.py             the tables of IEC 60664-1 with their sources, and the rules to read them
  surface_path.py         shortest path between two sets of copper, along the board surface or through the air
  geometry.py             Grid rasterizer (cells whose centre is in the copper; parts under 1.5 cells are widened to that, so
                          tracks stay whole)
  board_json.py           geometry -> JSON for the viewer (SVG path strings, mm, y down)
  values.py               Value(value, source, why): the provenance carrier
  schematic.py            netlist via kicad-cli (kicadxml): components, values, fields, pins, nets;
                          parse_value / parse_rating
  infer.py                inference of nets and regulators (see "Inference"); infer_parts.py: heat
                          candidates, limits, ratings, part_power()
  model/circuit.py        the power tree and its solve; power_tree.py completes it from the schematic
  model/settings.py       the schema of cuprum.toml (dataclasses read by pydantic), declared_from_dict(), json_schema()
  model/settings_file.py  cuprum.toml on disk: edits that keep comments and order (tomlkit), schema versions, migrations
  config.py               which file a project uses, load/save, merged();
                          config_validate.py: validation of declared values before saving (the schema, then the board)
  api/                    mcp.py (the MCP server, see "MCP server"), http.py (FastAPI on uvicorn: routes into Session calls),
                          security.py (who may talk to it),
                          models.py (the shapes of the OpenAPI)
  runner.py               one run: plan, engine, results
  engine/                 what is kept between runs and how the rest is worked out (see "Engine"): registry.py (inputs, artifacts),
                          keys.py, codec.py, store.py, graph.py (plan), executor.py, pool.py (worker processes), limits.py
  fab_rules.py            fab limits by via / PTH pad and by the copper weight of each layer, as .kicad_dru rules
  checks/                 one module per check group, registered in checks/__init__.py; thermal.py (3 checks) with
                          thermal_data.py (part powers, the cached per-scenario solve, heatsink temperatures), parts.py (resistors,
                          capacitors), parts_semi.py (semiconductors, SOA), switching.py, emc.py (decoupling, and the
                          checks of signals.py, refplane.py and routing.py, see "Routing of fast nets") with kicad_happy.py, assembly.py, circuit.py (SPICE, user simulations),
                          mechanics.py (heights, heatsink area, screws, see "Mechanics"),
                          history.py (runs last); netpath.py is the shortest-path-along-copper helper
                          (raster graph of one net, all layers, vias as edges) used by the hot loop and decoupling
  solvers/                dc.py (current/voltage FEM on the grid), sections.py (cross sections of the copper and
                          their current), thermal.py (conductance network, pure numpy),
                          thermal_board.py (copper fill, vias, part heat, two-pass copper loss on a real board)
  resistance.py           point to point resistance (see "Point to point resistance")
  results.py              the results folder: write, read, queries, finding ids, accepted findings, retention
  compare.py              two stored runs compared: new, fixed and still by finding id, and their key values
  report.py               self-contained HTML report (see "Report"); report_static.py draws the print pictures of the maps
  web/dist/               the built interface and report template (from frontend/, committed; see "Interface")
tests/                    pytest on the generated boards of tests/boards (see its README.md); boards_common.py copies and loads one,
                          phase5_common.py holds the configuration of `Load`, the board most tests use
tests/validation/         accuracy.py compares the solvers with formulas, kicad-irdrop and a 3D finite element model (fem3d.py)
                          and writes docs/ACCURACY.md; tests/test_validation.py runs the same cases
docs/DESIGN.md            this file
```

## Board model

- `cuprum/ingest` reads a file into a `BoardModel` (`cuprum/model/board.py`); solvers, checks, viewer and server only know the model, and
  a test fails if a KiCad object shows up anywhere else. The model does not change after loading, so a run and a request can read it at
  the same time.
- Copper layers in stack order, each with the name the user gave it and its standard name (`F.Cu`, `In1.Cu`… `B.Cu`).
- Copper thickness and dielectric thickness per layer: parsed from `(setup (stackup (layer …)))`
  in the `.kicad_pcb` file. When missing: 35 µm, 1.6 mm board, `default` provenance.
- Geometry per (net, layer) = union of filled zone polygons + tracks (segment buffered by
  width/2; arcs approximated) + pads on that layer. Vias join the layers they span.
- Coordinates: millimetres, KiCad orientation (y grows down). No origin offset anywhere:
  points the user clicks are stored in board coordinates as KiCad shows them.

### Reading a board

1. `kicad_cli.py` copies the board, its project and its rules to a temporary folder and runs `kicad-cli pcb drc --refill-zones --save-board`
   there, with every DRC test off (half the time, the same zones). That also converts files of older versions and renews the teardrops. The
   last four texts are kept in memory. A KiCad 10 file without zones is read as it is.
2. `sexpr.py` turns the text into nested lists (85 MB take about 8 s with the next step).
3. `pcb.py` builds the model. Items name their layers by KiCad's own names; pads and drawings of a footprint are written from its origin before
   turning it, with absolute angles, and the back side needs no mirror. Mask expansion: pad, else footprint, else board; nothing for a pad
   without copper. Vias: their own tenting, else the one of the board.
4. `shapes.py` draws curves with at most 0.001 mm of error.

Copper drawn as a shape (`gr_*` with its net, `fp_*` without one) is copper of the model too (`BoardModel.drawings`).

How pads join zones is in the model too: `Zone.connect` (`thermal`, `solid`, `none`, `tht`), its gap, spoke width and drawn outline; on a
pad, `connect`, `gap` and `spoke_width` when it, or for `connect` its footprint, overrides the zone (the pad wins over the footprint); and
`BoardModel.min_spokes` from `min_resolved_spokes` of the `.kicad_pro`, 2 without one. The spoke angle is not read: the spokes are measured
on the filled copper.

Known limit: a text on a solder mask or copper layer counts as a solid box around it.

`tests/test_reader_parity.py` compares the result with KiCad's own library, where it is installed, on every test board and on boards with all the
pad shapes, rotations, sides and kinds of via: the copper of each net and layer differs by less than 0.1 %.

## Snapshots

`cuprum.sh snapshot <project> -o board.cuprum` writes what Cuprum reads from a project (board model and netlist, no paths) to a zip:
`snapshot.json` (format version), `model.json`, `geometry.bin` (WKB) and `netlist.json`. Format 2 added how pads join zones; a file of
format 1 still opens, and the thermal reliefs check skips it because it cannot know. Opening that file works like opening a project, with no
KiCad installed; the declared values are read from the `cuprum.toml` next to it, which is not inside. The checks that work on the KiCad files
(DRC, ERC, fab rules, SPICE, kicad-happy) have the need `kicad_files` and are skipped with that reason. The same board always gives the same file.

## API (api/)

`http.py` is a FastAPI application on uvicorn (h11, one socket bound by `make_server` before it runs, port 8765 or the next free of 20);
it serves the files of `web/` and the API. It holds one `Session` and no logic of its own.

**Who may talk to it** (`security.py`, an ASGI middleware around the whole application, checked before the body is read):

1. `Host` must be `127.0.0.1:<port>` or `localhost:<port>` (anything else: 403; an HTTP/1.1 request without it: 400).
2. An `Origin` header must be `http://` plus one of those (`null` too: 403).
3. Everything but `GET`/`HEAD` of `/`, `/static/*` and `/api/hello` (see "KiCad") needs the **session token**: the cookie, or `Authorization: token <token>`; else
   401. That covers every `/api` address, `/openapi.json` and any unknown one. A token is compared in constant time.
4. A POST, PUT or DELETE with a body (a `Content-Length` above 0 or a `Transfer-Encoding`) must be `application/json` (415; an invalid
   `Content-Length`: 400). A POST without a body needs no content type.

The token is random in each process (`secrets.token_urlsafe(32)`), or `CUPRUM_TOKEN` (at least 8 of letters, digits, `. _ ~ -`; empty counts as
unset) to keep the same address. It is shown once, in the address printed at start (`Cuprum: http://127.0.0.1:8765/?token=...`), which is also
what the browser is opened with; there is no access log. `GET /?token=<token>` answers 303 to `/` with the cookie `cuprum_token_<port>`
(`HttpOnly; SameSite=Strict; Path=/`, gone when the browser closes), so the token leaves the address bar; a wrong one is 401. The port is in the
name because browsers share the cookies of a host between ports: two instances do not log each other out. The page opened without the cookie says
where the address is.

Limits: the address with the token is an argument of the browser's process while it starts, which other users of the computer can list; and
the browser sends the cookie to whatever else listens on 127.0.0.1 (another port is the same site), which the `Origin` rule keeps from acting
through the browser.

**OpenAPI** at `/openapi.json` (no documentation pages: theirs load scripts from a CDN). Routes return what `Session` gives, the board and
the newest results as the bytes serialised already (the board also gzipped): the models of `models.py` only document them, so nothing is validated
or copied on the way, and `tests/test_api.py` validates real answers against them, unknown keys forbidden. The body of `PUT /api/config` is the
schema of `cuprum.toml` (`model/settings.py`) plus `base_revision`; the events of a run are `ProgressEvent`, `CheckEvent` and `DoneEvent`. The
operation ids are the names of the functions. Errors are `{error}` (`{errors: [{path, message}]}` for invalid settings); every answer has
`Cache-Control: no-store`.

A run works on the `State` and the declared values it started with and holds no lock, so the forms read and save meanwhile. What is saved during a
run counts for the next one.

Run ids: a run is named `YYYYmmdd-HHMMSS-mmm` (`runner.new_run_id`: milliseconds, never repeated and always after the previous one in the
process, skipping a name already taken). `Job.id` is created once, passed to `run_all` and is the id in the results, the file name
and the SSE events. Older names without milliseconds still sort before newer ones and show the same date in History.

Cancelling: the worker processes are terminated (and killed if they are still there after 0.7 s), which takes under a second wherever they are.
What runs in the main process checks `Context.stop` (from `progress`, the solver loops and `Context.run_process`, which starts every program in
its own session, polls it every 0.1 s and kills its process group on cancel or timeout).

Every file Cuprum writes (`cuprum.toml`, `recent.json`, the files of a run) goes through `files.write_atomic`: the
data is written to a temp file in the same folder, fsynced and renamed over the old one, so a crash leaves either the old or the new file.
A symlink stays a link, the mode of an existing file is kept.

| Method | Path | Body / result |
|---|---|---|
| GET | `/` and `/static/*` | the interface (`web/dist/index.html`) and `web/` files |
| GET | `/new` | 303 to `/`; needs the token |
| GET | `/api/state` | `{project: null \| {name, dir, pro}}` |
| GET | `/api/recent` | `[{name, pro, dir, opened_at, exists}]` from `~/.config/cuprum/recent.json`, newest first, max 15 (a project goes to the top when opened) |
| DELETE | `/api/recent?pro=<path>` | removes one entry, returns the list |
| GET | `/api/browse?dir=<path>&hidden=1` | `{dir, parent, entries: [{name, path, kind: dir\|project, has_project}]}`; default dir = home; folders sorted, hidden folders omitted unless `hidden=1`, `.kicad_pro` files as `project` entries, symlinks resolved; unreadable folder: 403 `{error}` |
| GET | `/api/search?q=<text>&root=<path>` | `{root, results: [{name, pro, dir}], truncated}`: `.kicad_pro` files under root (default home) whose file name or parent folder contains q (case-insensitive); depth ≤ 8, skips hidden folders, `.git .venv venv node_modules __pycache__ .cache snap` and `*-backups`; stops at 200 results or 3 s (`truncated: true`) |
| POST | `/api/open` | body `{path}` (folder, .kicad_pro or .kicad_pcb): loads it like the CLI (same English errors, 400), adds it to recent, returns `{project, board}`; 409 while a run is active |
| GET | `/api/board` | board JSON (below), cached; recomputed when the .kicad_pcb mtime changes |
| POST | `/api/reload` | reload project files, returns the new board JSON |
| GET | `/api/config` | merged JSON for the form (`accepted`: the `[[accept]]` entries of the file): `toml_path` (the file Save writes), `toml_revision` (sha256 of the toml read, "" when none), every field `{value, source, why}` (a net row and a current case also list their `proposed` keys), nets sorted power, ground, switching, analog, highspeed, signal, heat-candidate parts, declared values, enums |
| PUT | `/api/config` | declared values only (same structure as the toml); validated, saved to the project's toml (see "Configuration"); returns the merged JSON or 400 `{errors: [{path, message}]}`. Optional `base_revision` (the `toml_revision` the form was read at): if the file differs when saving, 409 `{error, conflict: true}` and the file is untouched; the form shows the message with a Reload button and keeps its draft until pressed |
| POST | `/api/tree` | the power tree of unsaved settings: the body of `PUT /api/config` without `base_revision`, validated the same way (400 `{"errors"}`); tables of the tree the body has none of are the saved ones. Writes nothing |
| GET | `/api/infer` | inference results only |
| PUT | `/api/run-selection` | body `{checks: [ids] \| null}` (null = all): saves `[run] checks` in the project's toml, keeping the other declared values; returns `{checks, previous_revision, revision}` (`checks` as stored, null when everything is selected; the toml revisions before and after: the form follows `revision` only when `previous_revision` is the one it has, so an outside change is not hidden); 400 for unknown ids or a non-list, 409 while a run is active |
| POST | `/api/resistance` | body `{a, b}`: two ends of a net, each `"REF.NUM"` or `"x,y,layer"` (see "Point to point resistance"); returns `{net, a: {label, x, y}, b, ohms, maps: [{id: density\|potential, title, layer, png_base64, bbox, colorbar}]}`; 400 for bad ends, 409 without a project. It holds no lock while it solves and writes nothing |
| POST | `/api/run` | start a run of the stored selection (read when the run starts), returns `{id}`; body `{mode: "quick"}` (optional) leaves out the slow checks; 400 when nothing is selected; 409 while one is active |
| POST | `/api/run/<id>/cancel` | asks the run to stop: 200 `{id, cancelling: true}`; 404 for an unknown id, 409 when it already finished. The run ends with `done {id, cancelled: true}` and writes no results, report or history file; the previous results stay |
| GET | `/api/run/<id>/events` | Server-Sent Events: `progress` (`{phase: "start", checks}` first, then `{check, state: "running"}` and `{check, message}`), `check` (`{id, group, title, status, summary, elapsed_s, findings, overlays}`), `done` (`{id, counts, elapsed_s}`, or `{id, cancelled: true}`) |
| GET | `/api/watch` | run on save: `{enabled, mode, run_id, running, board, error, modified}` (`modified`: when the board, a sheet or `cuprum.toml` was last written); `run_id` is the last run of the project, started by anyone, and `board` changes when the board was read again |
| PUT | `/api/watch` | body `{enabled, mode: "quick" \| "full"}` (quick by default): turns run on save on or off, returns the same |
| POST | `/api/bug-report` | body `{board: bool}` (false by default): the bug report zip as a download; 409 for `board` without a project |
| GET | `/api/rules` | the rule files of the project, as they would run, their digest and whether they are trusted |
| POST, DELETE | `/api/rules/trust` | body `{digest}`: trust what was shown (409 when the files changed since); DELETE stops trusting |
| GET | `/api/results` | the runs kept, newest first: `[{id, version, project, started, elapsed_s, mode, counts}]` |
| GET | `/api/results/<id>` | a whole run in one JSON, maps included (`latest` is the newest one, here and below); 404 when there is none |
| GET | `/api/results/<id>/summary` | the run without findings (`n_findings: {severity: n}` in each row) nor pictures |
| GET | `/api/results/<id>/findings` | `{total, offset, findings}`; filters `check`, `group`, `severity`, `net`, `ref`, `new=1`; pages with `offset` and `limit` (100) |
| GET | `/api/results/<id>/maps/<map id>` | one map as PNG |
| POST | `/api/results/<id>/accept` | body `{id, reason, base_revision?}`: writes the `[[accept]]` (`Session.accept`) and returns the merged JSON of `/api/config`; 400 `{errors}` (empty reason, a note), 404 for an unknown run or finding, 409 `{error, conflict: true}` when the file is not at `base_revision`. It counts from the next run |
| GET | `/api/checks` | the check plan, computed from cached state (needs vs merged config, never waits for a run): `[{id, group, title, needs, missing: [{need, message, tab}], has_fallback, selectable, selected, quick, last_elapsed_s, objects, coverage}]` (the Run tab lists `missing`; `last_elapsed_s` is the time of the check in the newest result file in which it ran, else null) |
| GET | `/api/report` | the report of the last run (`<id>/report.html`, built when missing or older than its `summary.json` or the report code, see "Report"); `?download=1` adds `Content-Disposition: attachment`; 404 before the first run |

Bind to 127.0.0.1 only. Routes that call `Session` run in threads; the events of a run are
streamed by the event loop, which looks for new ones every 50 ms (`Job.since`), so a waiting client holds no thread. Without a loaded project every project
endpoint answers 409 `{error: "No project loaded"}`. The server holds one `Session` (below) and no logic of its own;
`POST /api/open` is refused (409) while a run is active.

## Session (session.py)

The entry point of the command line, the web server and the MCP server; no HTTP in it. `Session()` is empty;
`Session.open(path, load=True)` takes a folder, `.kicad_pro`, `.kicad_pcb` or snapshot (`load=False` reads the board only when
something needs it, so `list`, `validate` and `snapshot` do not). The loaded project is one `State` object swapped under
`lock`; `toml_lock` covers writes of `cuprum.toml` and the start of a run, and no lock is held while a run works.

| Call | What it does |
|---|---|
| `open_project(path, load, remember)`, `load()`, `reload()`, `reload_if_changed(wait)` | the project; `remember` adds it to the recent list |
| `info()`, `project_info()`, `board_json(compressed)`, `board_payload()` | `info`: project, board summary and what the selected checks lack |
| `settings()`, `inference()` | `SettingsView(values, path, revision)`: merged values with provenance |
| `update_settings(body, base_rev)` | replaces the declared values (the web PUT): `Invalid`, `Conflict` |
| `patch_settings(patch, base_rev, proposed)` | changes only what the patch names (below) |
| `accept(finding_id, reason, base_rev, run)` | writes or updates an `[[accept]]` for an error or warning of a run |
| `select(only, skip)`, `set_selection(ids)` | ids of `--only` / `--skip`; save `[run] checks` |
| `plan(selection, mode)` | `Plan(checks, missing, estimated_s, untimed)`, times from the last runs; never waits for a run |
| `run(selection, mode, jobs)`, `cancel_run(id)` | a `Job`: `id`, `events(keepalive)` (replayed from the first, `ping` in silences), `since(i)` (without waiting), `cancel()`, `wait()`, `finished`, `result`, `error`; one at a time (`Busy`) |
| `watch(mode, selection, jobs, run_now, on_run, on_error)`, `unwatch()`, `watch_status()` | run on save (below) |
| `results(run)`, `history()`, `latest_json()` | `Results`: `summary()`, `read()`, `findings(filter, offset, limit)`, `map_png(id)`, `export(fmt)`, `folder`, `report_path` |
| `maps(run)`, `map_picture(id, run)` | the maps of a run with their scale; one as a PNG over the board (`report_static.map_picture`) |
| `compare(a, b)` | new, fixed and still problems by finding id (the rule of History); checks not run in both are listed apart |
| `report()`, `resistance(a, b, maps)`, `snapshot(path)` | |
| `bug_report(path, board)` | the zip of "Logs and bug reports" |
| `list_board()`, `validate()`, `import_kipi(path)`, `import_datasheets(folder)` | `agents.py`, `kipi.py` and `datasheets.py` |
| `kicad_status()`, `show_in_kicad(id, run)`, `mark_in_kicad(run)`, `clear_kicad_markers()` | "KiCad (kicad.py, kicad_plugin/)" |

**Patches** (`settings_patch.py`) have the structure of the file without `[run]` and `[[accept]]`: named tables are merged by
name, `[[currents]]` by `name` (`{name, remove: true}` removes a case), `copper_um` by layer; `None` removes a key or an entry.
With `proposed=True` every written value that can be marked is listed in `proposed`, and a change or removal of a value a
person declared raises `Refused`, naming each, with nothing written. The person also declares in symbol fields (`Cuprum_P`,
`Cuprum_Tmax`, `Cuprum_ThetaJB`, `Cuprum_ThetaJC`, `Cuprum_Heatsink` of a part, `Cuprum_R` of a link): a proposed patch cannot write over those
from the file either. A value written equal to the declared one stays as it
is; with `proposed=False` that confirms it. In a case, `name`, `net` and `scenario` cannot be marked: they may be changed by a
proposed patch only when all the case could mark is marked. Only the errors the patch introduces refuse it.

**Exports** (`export.py`): `json` is the run without pictures; `csv` one row per finding; `export.table(run, name)` gives
the `findings`, `vias`, `drops` or `temperatures` CSV (UTF-8, decimal point, an apostrophe before text that starts with
= + - @ and is not a number), also on `GET /api/results/{run}/export/{name}.csv`, `NoTable` (404) when the check did not
run or the run is too old to have kept it; `sarif` 2.1.0 with a rule per check, levels error / warning / note, the board file as location (relative to the root of its
git repository, else its name),
the finding id in `partialFingerprints["cuprumFindingId/v1"]` and accepted findings as suppressed; `junit` a test case per
check, `fail` a failure, `skipped` and `notrun` skipped.

## Run on save (watch.py)

A `Watcher` thread of the `Session` looks at the files of the project by path every 0.3 s: the `.kicad_pcb` (or the snapshot) and
every schematic sheet reached from the root one (`schematic.sheet_files`, sub-folders included; autosaves and locks are not sheets).
Polling needs no dependency, works through the mounts of a container and sees a save that renames a temporary file over the old
one. A change counts when the files have been still for 1 s, the board exists and the hash of their content is not the one of
the last run asked for, so a save without changes runs nothing. One run at a time: while one is active (also one the person
started) a single flag remembers that another is owed, so only the last state is run. `cuprum.toml`, `cuprum-results/` and the
other files Cuprum writes are not watched, so it cannot trigger itself; neither are `.kicad_pro` and `.kicad_dru`. The run is an
ordinary `Session.run` in quick mode unless said otherwise; the engine cache keeps what did not change. Opening another project
turns it off.

The top bar has the box and the mode; while it is on, the page asks `/api/watch` every second, follows a run it did not start
through its events, and reads the board again when it changed. `run --watch` runs once and then after every save until Ctrl-C
(exit 0); a machine format needs `-o`, written again by each run. The same file list decides when the schematic is inferred
again (`_stamp`).

## KiCad (kicad.py, kicad_plugin/)

`kicad.connect(pcb)` asks each socket a KiCad may listen on (`KICAD_API_SOCKET`, `kicad/api*.sock` in the temporary folder
and in the flatpak's; `CUPRUM_KICAD_SOCKET` replaces them) which board it has open, and takes the one with the project's.
A snapshot or a container (`CUPRUM_BIND`) has none. Calls are serialised by `Session.kicad_lock`.

A finding selects, in order: the footprints it names (`where.refs`, `data.components`); else the copper within 1 mm of its
point, the nearest of each of its nets, on its layer for tracks (nets may be named among the refs, as in clearance); else
all tracks, vias and pads of its nets. Then `zoomFitSelection`. With nothing to select, the selection is left alone and the
message gives the coordinates. `GET /api/kicad` says whether the board is reachable, and only then Review shows "Show
in KiCad" on the findings that name a place; `POST /api/kicad/show {id, run}` does it (409 with the reason when it cannot).

**DRC markers** (`mark`): the errors and warnings of a run that have a place on the board (accepted ones and notes are not
put), errors first and at most 100 (each is an undo step), with `Cuprum <check>: <message>` as text, the position of the
finding (else of the first object it selects) and up to 4 of those objects. The markers put before are deleted, the new
ids kept in the Session, and the DRC dialog is opened; one that was already open shows them when reopened. KiCad does not
write markers in the board file, but the editor counts the board as changed. "Run DRC" replaces them, and after a restart of
Cuprum they can only be removed in KiCad ("Delete All Markers"). Review has "Mark in KiCad" and "Clear marks" when
the board is reachable; `POST /api/kicad/markers {run}` and `DELETE /api/kicad/markers` do it.

`kicad_plugin/` (`plugin.json`, `check_with_cuprum.py`, icons, `requirements.txt`) is copied by `cuprum plugin install`
(`kicad_install.py`) to `<documents>/kicad/10.0/plugins/com.github.santiagofr1.cuprum` (`~/.local/share/kicad/10.0/plugins`
on Linux, `KICAD_DOCUMENTS_HOME` honoured) with `cuprum.json`: the Python and folder of this Cuprum. The button saves the board
through the API (the board only: the schematic must be saved in its editor) and starts `cuprum open --reuse <pcb>` detached;
it waits up to 8 s to report on stderr, which KiCad shows, a Cuprum that could not start.

`instances.py`: every `cuprum open` outside a container writes `run/<pid>-<port>.json` in the data folder (folder 0700, file
0600: port, token, key) and removes it when it ends. `find(project)` drops files of dead processes, asks each server to
prove the key on `/api/hello` (public, tells only the proof and the version), then reads its `/api/state` with the token,
never through a proxy; a server of another version or with another project open is not used.

## Logs and bug reports (log.py, bug_report.py)

Each process started through the command line (web server, `run`, `mcp`, ...) writes `logs/<date>-<pid>.log` in the data folder:
`CUPRUM_DATA_DIR`, else `$XDG_DATA_HOME/cuprum` (`~/.local/share/cuprum`), `%LOCALAPPDATA%\Cuprum` on Windows,
`~/Library/Application Support/Cuprum` on macOS; with `--docker`, the folder of the recent projects. A file rotates at 1 MB (two
older kept) and the last ten sessions are kept. It holds the version and system, the command and its exit code, the boards read,
each run with the status and time of its checks, the requests that change something or fail (never the query) and the
tracebacks. The `cuprum` logger does not propagate, so nothing goes to the terminal or to the MCP protocol.

Lines are redacted as they are written (`log.redact`): the session token, e-mail addresses, the user's login and full name, the
computer's name, the folder of each project opened (`<project>`) and Cuprum's own (`<cuprum>`); of any other path in a home
folder, under `/media`, `/mnt`, `/srv`, `/data`, `/projects`, `/Volumes` or on a Windows drive only the file name stays (from
`site-packages` on for a library).
Names of nets, parts and project files are part of the board and stay.

`cuprum bug-report [PROJECT] [-o FILE] [--board]`, `POST /api/bug-report` and `Session.bug_report` zip `README.txt`,
`versions.txt` (Cuprum, Python, kicad-cli, ngspice, every Python package), `system.txt`, the logs of the last five sessions,
the project's `cuprum.toml`, redacted again, and only on request `board.cuprum` (the snapshot: the design, unredacted).
`tests/conftest.py` points `CUPRUM_DATA_DIR` at a temporary folder.

## Engine

A check declares `inputs`, the names of everything its result depends on (`engine/registry.py`: `board`, `netlist`, `inferred`, `settings.*`,
`project.files`, `tool.*` and the artifacts below), and `cost` (`fast` or `slow`). `Context` notes what a check really reads:
`tests/test_engine.py` runs every check alone and fails when it reads something it did not declare, and a result made that way is never kept.
`inputs=None` is a check that always runs (the user's simulations, which may read anything, and History).

**Artifacts** are results several checks share: `dc` (one per current case), `sections` (cross sections of a case), `thermal` (one per scenario)
and `drc`. Each has a producer, a key and the artifacts it needs. The key of a `dc` takes only the copper of its own net, so a change in another
net does not solve it again.

**Keys.** The key of a result is a hash of its inputs and of the code of Cuprum, numpy, scipy and shapely: any update starts afresh.
`project.files` hashes the KiCad files of the project, and the libraries and sheets they name outside its folder; programs count by path, size
and date.

**Store.** `cuprum-results/.cache/`, one file per key, 500 MB at most (the least used go first). It also keeps the board with its zones filled, the
netlist and the print pictures of the report. It can be deleted at any time. The format is JSON plus compressed arrays and builds only Cuprum's
own classes: not pickle, since projects are shared and reading a pickle runs code. Opening a project does not create the folder.

**Run.** `graph.plan` takes the checks whose result is not kept and the artifacts they wait for. `executor.execute` does the slow tasks in worker
processes and the fast ones in the main process, each as soon as what it waits for is done; History goes last. With one job, or a single slow task,
everything runs in order in the main process. A worker reads the board from the store; results go through the pipe. The number of workers is the
least of 8, the cores, and 60 % of the free memory divided by what a worker may take (1.6 GB, which is kicad-cli, or the solve of a large net);
`[run] jobs` and `memory_gb` in the toml, `CUPRUM_JOBS` and `--jobs` change it. A row of the results says `kept: true` when it comes from an
earlier run; its `elapsed_s` is then 0 and `took_s` the time it took then. The time of a check includes the artifacts it was the first to need.

**Corners** (`corners.py`). `[corners]` declares the worst case: copper tolerance, highest ambient, factors of current and resistivity. `worst_case` turns
it into declared values, and a second `Context` is made with them; a tolerance, then, is thinner copper for every check. The checks marked `corners=True`
whose key changes there run in both, and `combine` gives one row: findings and maps of the worse one, the other in the summary and in `data.corners`.
What does not change (an artifact with the same key) is worked out once. Declared part powers and fault currents stay as they are; powers worked out from the currents
follow them. The checks of the files themselves (DRC, stackup, fab) have no worst case.

**Quick mode** (`--quick`, `mode: "quick"`): only the checks that are fast and need no artifact.

**Budgets.** `tests/perf/budgets.json` has the time and memory of the quick, full and unchanged runs of two boards, and the time of each slow check.
`tests/perf/test_perf.py` fails when one goes over by more than 20 %, or when a quick run takes over 5 s or an unchanged one over 1 s. CI runs it alone,
on pull requests, main and daily, and keeps the times of each run for 90 days (artifact `perf`). The budgets are measured in CI itself, and a
slower computer gets more time, in proportion to a fixed job timed on both. `python tests/perf/measure.py --write perf.json`, with those artifacts, makes new ones.
Nothing is compared outside the Docker image, where kicad-cli can take seconds and 1.5 GB more.

`Load` with four current cases, 12 threads: 16.2 s in one process, 10.3 s with four workers, 0.5 s when nothing changed (the run itself; reading the board and starting add 3 s the first time).

## Docker

`Dockerfile` has two targets on `kicad/kicad:10.0` (Debian, KiCad 10, Python 3.13, ngspice): `runtime` (uv venv on the system
python, requirements in their own layer, code in `/opt/cuprum`, user 1000, entrypoint `python -m cuprum`) and
`test` (adds `requirements-dev.txt`, Chromium for Playwright and `tests/`; entrypoint pytest). Environment variables:

- `CUPRUM_BIND`: address the server binds (default `127.0.0.1`; the image sets `0.0.0.0`). When set, a busy port is an error (no next
  port is tried), because the container listens on the port number that is published. The Host and Origin rules do not change: the browser
  still says `127.0.0.1:<port>`.
- `CUPRUM_ROOTS`: folders (os.pathsep separated) the container shares. `roots.py`: browse, search, `/api/open` and the project of the
  command line must resolve (symlinks, `..`) inside one of them, else 403 "Outside the folders shared with the container"; browse without
  a folder starts at the first root and offers no parent above a root. Unset: no limit.
- `CUPRUM_TOKEN`: the session token (see "API"), random when unset or empty.
- `CUPRUM_COMMIT`: the commit shown in the report (the image label `cuprum.commit` too).

`cuprum.sh --docker [command] [project] [options]` builds `cuprum:local` when missing or when its label differs from the commit (always with a dirty
tree), mounts at the same absolute path as on the host `$CUPRUM_PROJECTS` (when the project is inside it or none is given) or else the
parent of the project folder (the folder itself when that parent is `$HOME` or `/`; `$HOME` and `/` are never mounted), keeps recent projects
in `~/.config/cuprum-docker`, and runs with `--user $(id -u):$(id -g) --cap-drop ALL --no-new-privileges --memory ${CUPRUM_MEMORY:-6g}`,
publishing `127.0.0.1:<port>` only (only for the web interface). `run -o FILE` is written by the script from what the container
prints, so FILE may be anywhere; `snapshot` and `report` write in the container, so their file must be inside the mounted folder. For the server it makes the token (or takes `CUPRUM_TOKEN`), passes it
in the environment and opens the browser with it; the container prints the address. `compose.yaml` does the same for systems without bash (`CUPRUM_PROJECTS`, the test boards by default;
for the `test` service any value will do). `cuprum.sh --docker mcp` runs the MCP server with `docker run -i` (no terminal, no
port).

## Command line (cli.py, legacy.py)

`cli.py` is a Typer application with one subcommand per action: `open`, `run`, `snapshot`, `report`, `resistance`, `list`,
`validate`, `import-kipi`, `import-datasheets`, `export`, `calibrate`, `mcp`. Each calls `Session` and turns the answer into text; a new one is a function with
`@app.command` (`plugin` will be a sub-application). `cli.main(argv)` returns the exit code. When the first word is not
a command or `--help`, the arguments go to `legacy.py`, the argparse parser of the single-command forms (`cuprum [PROJECT]
[--run|--snapshot FILE|--list|...]`), which calls the same actions. So a folder called like a command must be given as `./run` or
`cuprum open run`.

`run` prints `[PASS|WARN|FAIL|INFO|SKIP|NRUN] Group · Title — summary` per check, then where the results are. With `--format
json|sarif|junit` it prints the export of the run (see "Session") and the folders go to stderr; while it works, file descriptor 1
points to stderr (`only_document`), so nothing a library or a program writes gets into the document. `-o` writes it to a file.
`report` writes the report when it is missing and prints its path, or copies it with `-o`. There is no PDF: it would need a
browser engine or a heavy library.

`export PROJECT findings|vias|drops|temperatures` writes that table of the last run as CSV (see "Session"), to stdout or
to `-o FILE`; 2 when there is no run or the run cannot give the table.

`run --watch` is described in "Run on save".

Exit codes: 0; 1 a check that ran fails (`--fail-on warn`: or warns), or `validate` / `import-kipi` / `import-datasheets` find errors; 2 wrong usage or
the command could not be carried out; 130 interrupted. The old forms keep their own: 1 for any of these (2 for what argparse
refuses).

## MCP server (api/mcp.py)

`cuprum mcp [PROJECT]`: the official `mcp` SDK (2.x, `MCPServer`) over stdio. One `Session` per server, and every tool is a few calls
to it: `open_project`, `get_settings` (by section, name and source; `filters` has the checks that can be filtered and their coverage), `propose_current`, `set_settings`
(`patch_settings(proposed=True)`), `run_checks`, `get_findings`, `get_map`, `get_report`, `compare_runs`, `resistance`.

- **Short answers.** JSON text, no structured duplicate. Lists come in pages (`total`, `offset`, `items`, `next_offset`) cut at
  12000 characters, strings at 300 and lists inside an item at 40. Values are `[value, source]`, with the why only when a name
  narrows the rows to five or fewer. Maps are sent only as a PNG over the board (`Session.map_picture`) with their scale.
- **stdout.** While serving, the SDK moves the protocol to a private descriptor and points 1 at stderr and 0 at the null device;
  the workers and `kicad-cli` inherit that. After serving, `serve()` leaves 1 on stderr, so text Python still had buffered
  cannot follow the protocol. The CLI imports and opens the project under `only_document`.
- **Runs.** `run_checks` reads the events of the `Job` five times a second and reports progress (checks done of those selected,
  repeated at least every 10 s). A cancelled call, or the end of stdin, cancels the job.
- **Writes.** Proposed only (see "Patches"); no tool accepts a finding, that is the person's call; `set_settings` takes the revision `get_settings` gave. In a
  container `open_project` keeps to `CUPRUM_ROOTS`.

## Project picker (ProjectPicker.svelte)

Shown when `/api/state` has no project and when the header button "Open project" is pressed. A centred column over the board
view: title "Open a KiCad project"; search box (debounce 300 ms, Enter opens the first or the highlighted result, arrows
move; label "in: <root>" with a "change" button that sets the root to the folder being browsed; root defaults to home);
"Recent" (name, dimmed path, "2 h ago", missing files dimmed with a Remove button); "Browse" (breadcrumb with clickable
segments, Up, folders with a "KiCad" tag when they hold a .kicad_pro, project files open on click). While loading it says
so; errors appear inline. After opening, the page swaps to the board without reloading, the tab title becomes
"Cuprum · <project>" and the project path is the tooltip of the name in the header.

## Board JSON (viewer input)

```json
{
  "project": "Load",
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

## Viewer (frontend/src/board/svg.ts)

- One inline `<svg>` in mm. Groups in draw order: outline, copper layers (bottom first), highlight, vias, pads, footprint
  outlines, overlays (results), reference texts, marks, markers, pins.
- Colours: F.Cu `#c83434`, B.Cu `#4d7fc4`, inner layers `#c2a000`, `#3fa34d`, `#a050c0`, …; copper at 0.75 opacity, pads
  `#d4a017`, vias `#b0b0b0`, outline `#d0d0d0`.
- Pan: drag. Zoom: wheel around the cursor (factor 1.15). "Fit" button fits the board.
- Layer panel: one checkbox per copper layer, plus pads, vias, footprints, references, maps. A map of one layer also hides
  with that layer. References show when zoomed in enough. "View from below" mirrors the view, draws B.Cu on top and fades
  the pads and outlines that exist only on the side facing away.
- Hover a pad: tooltip `J1.2 · /V_Load`. Click a pad: select its net (everything else dims, the net's copper is drawn
  semi-transparent in its layer colour with a light edge and its pads and vias get a white ring) and emit a `pad-click`
  event. A click anywhere else (not a drag) or Esc clears; with a tool or in pick mode clicks go to it.
- API of the steps: `setOverlay(name, {image, bbox} | svg, layer)`, `clearOverlay`, `zoomTo(x, y, mm)`, `mark`,
  `setMarkers`, `selectNet(code)`, `selectFootprint(ref or [refs])`, `showFinding(where)`, `setPicker(fn)` (clicks go to
  `fn({kind: pad|copper|none, pad, net, netName, x, y, layer})`), `setTool(fn)` (the same for a tool on the board, before
  the picker).

## Interface (frontend/, served at /)

Svelte 5 + TypeScript + Vite, built into `cuprum/web/dist/` (committed; fixed file names, fonts included, nothing loaded from
the network). `GET /` serves its page; its data need the token, which opening `/?token=` leaves in a cookie. It has the
project picker, the board view, the selected pad and net in the inspector, the bug report, the Run controls of the top bar and
the Setup, Review and Compare steps (Setup says how many values are missing, Review has the worst status of the checks).

- `src/api/schema.d.ts` is generated from `frontend/openapi.json`, the server's OpenAPI (`tests/test_frontend.py` keeps it
  current); `client.ts` has typed helpers that throw `ApiError(status, message)`.
- `src/board/`: `BoardDrawing` (`drawing.ts`) is what the interface needs of a drawing; `SvgBoard` (`svg.ts`) is the
  viewer (above); the geometry is in `view.ts`, without DOM.
- `src/components/`: `BoardView` wraps the drawing, `LayerPanel`, `ProjectPicker`, `TopBar`, `Steps`, `Inspector`,
  `BugReportDialog`. Below 900 px the steps become a row, the inspector drops below the board and the layer panel starts closed.
- `window.cuprum.viewer` is the drawing, for the browser tests.
- Setup (`src/settings/`, `src/components/settings/`): the power tree (below) and the forms in tabs
  (Environment, Nets, Parts, Loads, Heatsinks, Currents, Stackup) beside the board, under it below 1200 px. `draft.ts` and `currents.ts` are the logic of the forms without DOM
  (unit tested). `store.svelte.ts` holds what the server said, the draft, the errors by path and the unsaved state;
  an unsaved draft survives a board reload, and opening another project or closing the tab asks first. `Field.svelte` takes
  the control, limits, choices and help of a value from `schema.json`, which `npm run gen:api` extracts from the `Toml*`
  schemas of `openapi.json` (`scripts/gen-schema.mjs`); labels are in the components. `ProvenanceChip.svelte` says the
  source in words, with the why in a tooltip (hover and focus) and a Confirm button on proposed and inferred values.
  `ResistanceTool.svelte` is among the board tools.
- Tables (#91): Nets, Parts, Loads and Heatsinks are `DataGrid.svelte` (no grid library), an ARIA grid with one tab stop.
  `grid.ts`, without DOM and unit tested, holds the selection, the tab-separated text, what each kind of cell accepts
  (numbers with `.` and the limits of `schema.json`, choices, booleans, pads of one net, a current or `scenario=amps`
  pairs), sort and filter. `GridCell.svelte` writes to the same draft as the forms; a refused text is kept in
  `settings.cellErrors` (shown in the cell, until it is fixed, undone or the settings are read again) and the draft keeps
  its value, so a save writes that value. Rows move only when the filter, the sort or the list of rows changes. In a cell,
  Enter or F2 edits, Space reaches its buttons, Delete empties the selection and Ctrl+Enter confirms it. Loads are added
  and removed in the Power tree.
- Power tree (default tab, `PowerTreeTab.svelte`, Svelte Flow bundled into `app.js` and `app.css`): four columns, Sources,
  Regulators, Series links, Loads. `treeLayout.ts` places the blocks (children in the order of their parents, no dragging);
  `tree.ts` says which blocks there are (those of `POST /api/tree`, the declared entries it lacks and the inferred regulators
  that are not in the tree, dashed), what is missing and what each field shows. The draft holds the four tables; a save sends
  a table only when it differs from the loaded one (`{}` when its last entry was removed). The preview is asked 300 ms after
  the draft's tree changes, without the incomplete entries, and older answers are dropped. The fields of the selected block
  are in the inspector (`TreeInspector.svelte`, every key of its `Toml*` schema); its pads are ringed on the board and picked
  there. Removing a link found in the schematic writes `enabled = false`.
- Run and Review (`src/review/`, `src/components/review/`): `logic.ts` (groups, their label, numbering, filters, the estimate,
  the default map, the board state) and `tables.ts` (the tables of a group) have no DOM and are unit tested;
  `store.svelte.ts` holds the plan, the latest results, the run in progress (its events through `EventSource`; a run already
  going is taken up when the page opens), run on save (polled every second) and the selection shared by the list, the board
  and the inspector. `RunBar` and `CheckPicker` are in the top bar, on every step; the estimate adds the `last_elapsed_s` of
  the selected checks of the mode. In Review, `ReviewList` is left of the board (under it below 900 px), `MapBar` over it,
  `MapLegend` under it and `FindingInspector` replaces the inspector while a finding is selected. A finding has a numbered
  marker at its position, or else on its first part (square error, triangle warning, circle note), as big at any zoom
  (`BoardDrawing.setMarkers`); one that only names a net has none. Keys, outside text fields: J / K, Enter, A, S, 1-8, Esc.
  Accepting writes `[[accept]]`; the reason shows at once, the status changes with the next run.
- Compare (`src/compare/`, `src/components/compare/`): `GET /api/compare?before=&after=` (by default the previous and the
  latest run) is `compare.py` on the two stored runs: findings matched by stable id as `history.changes` does (errors and
  warnings, accepted ones left out, only of checks that ran in both, the others named in `not_compared`), and the key values
  the runs store (`voltage.drop`, `thermal.map`, `switching.hotloop`, `voltage.clearance`). `Session.compare` (MCP) matches
  with the same function. Fixed findings are drawn from the older run, and everything on the board as it is read now: runs
  keep no board. Markers carry their state as colour and word, fixed ones a check mark.
- Colour scales (`src/scales/`, `MapLegend.svelte`): per map id the person may set `min`, `max`, log, a palette and hiding
  of what is out of range. `logic.ts` (no DOM) turns that into the legend and into the query of the map's picture; the server
  does the same (`results.drawn_scale`, `checks/maps.colorize`) from the stored values, so only maps with `values: true` in
  the run can be changed (the others show why). The palettes are written in both languages and a test compares them. A log
  scale whose automatic minimum is not above zero starts three decades under the maximum; a map with nothing above zero (a
  potential below its reference) stays linear. "Hide" lets a value pass within 1/4000 of an end, as stored values keep 13
  bits. In a split view two maps of one quantity share what was chosen for the first. Choices are kept in `localStorage` per
  project and sent to the report (`/api/report?scales={map id: {min, max, scale, palette, outside}}`), which is then built
  for that request and not kept; the colour bar label says log, palette and hidden.
- Current arrows: a density overlay carries `arrows: {step, points: [[x, y, jx, jy]]}` (mm and A/mm), made by
  `checks/maps.arrows`: the mean current of blocks of k x k solved cells, each on a live cell of its block, at most 500 per
  map and at least 0.6 mm apart, without those under 1 % of the strongest. It stays in `summary.json`. `board/arrows.ts`
  draws one SVG path, the length following |J| up to its 95th percentile; the "Arrows" button of `MapBar` is disabled,
  with the reason, on other maps and on runs that kept none.
- Via table: `current.vias` keeps `data.rows`, one per via or plated hole of the cases (its worst case: `kind, label, x, y,
  net, layers, drill_mm, amps, allowed_amps, ratio, case`), largest current first. The Current group of Review shows the
  first 100; a click shows the hole on the board.
- Probe (`src/probe/`, `src/components/probe/`): `GET /api/results/{run}/probe?x=&y=&layer=` gives the net of the board's
  copper there (of the board as read now) and, for every map of that layer, the stored value of the pixel at the point
  (`results.value_at`; null outside the copper, holes included; `stored: false` for a run that kept the picture only).
  Current density is the stored quantity, the ratio to the allowed current. The layer is that of the map looked at, else of
  the copper clicked, else the side in front. The pins (`BoardDrawing.setPins`) are read again for each new run;
  `ProbeInspector` shows one table per kind of map, all pins from the same case or scenario (that of the map on the board
  when the kind has it). A drawing says in a `tool` event that another tool took its clicks, so Probe and Resistance turn
  each other off.
- Split view (`board/split.ts`, `SecondBoard.svelte`): a second `SvgBoard` (`#viewer2`) linked to the first. A drawing says
  its view (centre, scale, side, what is shown) in a `view` event; `setView` takes one and says nothing, so nothing loops.
  Maps of the same unit and colours share the wider range: the server colours them again from the values the run stored
  (`maps/{map}?min=&max=`). A run holds only the maps of the worse of nominal and worst case (`corners.combine`), so there
  is no nominal / worst case pair to offer: in Review any two maps can be put side by side. Stacked below 1200 px.

`tests/test_visual.py` compares screens of the interface and of the report with `tests/visual/*.png` (a channel further than 24
in more than 0.02 % of the pixels fails). It runs only in the docker test image (`CUPRUM_TEST_IMAGE`); CONTRIBUTING says how
the pictures are written again.

## Stackup and what-if (#94, #44)

`ingest/kicad_files/stackup.py` also keeps every layer of the stackup as written (`layers`). `config.cross_section` turns it
into rows with a provenance per value; what no file gives is `missing` (conductivities never are given: the row says what
the solver assumes). Without a stackup in the board file the gaps are those the solver assumes, 1.6 mm split evenly.
`merged()["board_stack"]` is the board thickness and dielectrics the solvers use; it is part of the cache key
`settings.stackup`.

`[what_if]` (`copper_um` by layer, `dielectric_mm` by name) does nothing by itself and does not change the schema version:
an older reader ignores the table and writes it back as it was. `config.what_if_run(declared)` is the copy a what-if run
works with: copper overrides `environment.copper_um` (so the worst case still applies its tolerance on top), dielectrics
replace those of the board, and the copper values have the source `what-if`. Only copper and dielectric thickness can be
tried: nothing computes from εr or the materials.

The run's results hold `what_if` (the values and the changes in words). Such a run is read by id only: `latest` (report,
CLI, MCP), `history.changes`, the default of Compare and the pruning of real runs all leave it out, and
its findings cannot be accepted or put in KiCad's markers. Pruning keeps `keep` real runs and, apart, `keep` what-if ones.

## Configuration (cuprum.toml, next to the .kicad_pro)

`cuprum.toml` stores **only declared values**. Everything else is recomputed by `infer.py` on every
load, so the file never goes stale. Each project has its own file (`config.toml_path` / `results_dir`): `cuprum.toml` and
`cuprum-results/` when the folder holds one project (distinct `.kicad_pro` stems, or `.kicad_pcb` ones when there is no
`.kicad_pro`); `<name>.cuprum.toml` and `cuprum-results/<name>/` when it holds several, and from then on once they exist.
A project without its `<name>.cuprum.toml` yet reads `cuprum.toml` and always writes its own file. Elsewhere in this
document `cuprum.toml` and `cuprum-results/` stand for these. The provenance of a value is therefore:

| Source | Meaning |
|---|---|
| `declared` | present in `cuprum.toml` |
| `proposed` | present in `cuprum.toml` and named in the `proposed` list of its table: used like a declared value, shown apart until confirmed |
| `field` | a symbol field `Cuprum_P`, `Cuprum_Vmax`, `Cuprum_I`, `Cuprum_Tmax`, `Cuprum_ThetaJB`, `Cuprum_ThetaJC`, `Cuprum_Heatsink`; wins over inferred, loses to declared |
| `inferred` | a rule in `infer.py`, with a `why` string in English |
| `default` | a generic assumption, with `why` |
| `missing` | no value (for example the power of a part nobody told us about) |

Precedence: declared (or proposed) > field > inferred > default. A new file starts with the comment
`# Cuprum settings for <project>. Only values you declared are stored; the rest is inferred on every run.`

```toml
schema = 1                # version of the file format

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
scenario = "main"         # cases of one scenario happen at the same time (written only when not "main")

[parts.R5]
power_w = 1.05
heatsink = false          # true: the part sheds its heat elsewhere, not into the board
theta_jb = 0              # °C/W junction to board (0 = report board temperature only)
t_max_c = 125

[parts.Q1]
heatsink = true
theta_jc = 0.5            # K/W junction to case
theta_cs = 0.5            # K/W case to heatsink (interface)
sink = "main"             # its heatsink; absent = one of its own, named after the ref
soa = [[1, 60], [10, 6]]  # optional: DC SOA points (V, A) from the datasheet, at a case of 25 °C

[heatsinks.main]
theta_sa = 0.4            # K/W heatsink to ambient, with the airflow the owner has

[run]                     # optional: the checks to run; absent = all
checks = ["integrity.drc", "current.density"]
```

**Power tree.** `[sources.NAME]`, `[regulators.REF]`, `[loads.NAME]` and `[links.REF]` say where the power comes in,
what converts it, what takes it and which parts it passes through; see "Power tree". A pad list holds pads of one net, and a current is split evenly among them.

```toml
[sources.input]
supply = ["J1.1"]         # the current enters the board here
ground = ["J1.2"]         # and goes back here
volts = 12
# accuracy_pct = 2        # of the voltage, ± %; 0 when absent

[regulators.U1]           # optional: a regulator found in the schematic is in the tree without a table
type = "switching"        # linear | switching | isolated
input = ["U1.2"]
output = ["L1.2"]         # switching: the inductor pads on the output net
ground = ["U1.4", "U1.9"]
# output_ground = [...]   # isolated only: the ground of the output side
volts = 5                 # output
efficiency = 0.9          # switching and isolated
# quiescent_a = 0.005     # linear
accuracy_pct = 1          # of the output voltage, ± %; 0 when absent
# sense = ["J2.1"]        # remote sense: the supply pads where the voltage is held, instead of the output pads
# sense_ground = ["J2.2"] # and the ground pads it is measured from, instead of the ground pads

[loads.logic]
supply = ["J2.1"]
ground = ["J2.2"]
amps = 0.5                # or { idle = 0.1, full = 1.5 }: one current per scenario
tolerance_pct = 5         # voltage budget: how far from nominal it may be, ± %
# v_min = 4.6             # and/or the lowest voltage it works with, V

[links.FB1]               # optional for resistors up to 0.1 ohm, fuses and ferrites: they are found in the schematic
ohms = 0.05               # DC resistance

[links.Q3]                # a load switch, an inductor, a diode... is a link only when declared
a = ["Q3.3"]              # a and b may be left out for a part with two terminals; a 4 terminal shunt needs them
b = ["Q3.2"]

[links.R7]
enabled = false           # not a link, whatever the schematic says
```

The web form does not send these four tables (there is no editor yet): a save from it keeps them as they are.

**Schema.** `model/settings.py` is the only place that says which keys exist, their type, unit, meaning and limits: a
dataclass per table with annotated fields. `problem()` validates one value with pydantic, `json_schema()` describes a whole
file (descriptions included, unknown keys not allowed). Reading a file stays lenient: unknown keys are ignored, and so are
values of `[corners]` and `[run]` that make no sense. Saving from a client is strict (`config_validate.py`): unknown fields
are rejected, and only what needs the board or several values is checked in code (nets, pads, layers, points on copper,
`v_min` <= `v_max`, `moves_with`, case names, currents adding up to 0).

**Writing.** A save edits the file that is there (`model/settings_file.py`): the values that changed are replaced, removed
entries go away (a removed table with the comment right above it) and new ones are added; comments, order, layout and keys
Cuprum does not know stay. `[[currents]]` are matched by name and `[[accept]]` by their content. The result is read back before
it is written: a layout that cannot be edited safely gives an error and the file is not touched.

**Versions.** `schema = N` at the top; a file without it is schema 0. An older file is migrated when it is opened
(`MIGRATIONS`, one function per step; 0 to 1 only adds the key), after copying the original to `<file name>.v<N>.bak` once
(never overwritten). Where nothing can be written, the file is read as if migrated. A file of a newer schema is refused with
a message and never rewritten. The `toml_revision` a client gets is that of the migrated file.

**Proposed values.** `[environment]`, `[corners]`, each `[nets.X]`, `[parts.X]` and `[heatsinks.X]` may name keys in
`proposed = ["v_max", ...]`; a `[[currents]]` entry may name `injections` and `fault_amps`. The marks are kept by every save
until the value is changed or confirmed.

**Check selection.** `[run] checks` is not part of the form: it is written by `PUT /api/run-selection` (the boxes of the
Review), Save keeps it as it is, and the command line only reads it. The section is not written when everything is
selected. History is never listed (it always runs); ids that no check has are ignored. A stored list does not include
checks added to Cuprum later.

**Scenarios.** All cases of one scenario happen at the same time: their copper losses add up in one thermal
solve and the currents of a part are the sum of its injections over the scenario's cases (`part_power`,
`through_current`). Thermal runs once per scenario; a project without declared cases has one empty scenario
`main`. Cases of different scenarios never add up. Parts checks evaluate every scenario and report the worst.

A pad is written `REF.NUMBER`. A free point (when current enters through a wire soldered to a
plane) is `{ x = 30.0, y = 10.0, layer = "B.Cu", amps = … }`.

Validation on save (`PUT /api/config`, errors in English as `{errors: [{path, message}]}`):
a case has at least 2 injections, at least one entering (> 0) and one leaving (< 0) ("A case needs at least one entry and one exit point"); injections sum to 0 within 1e-6 A; every pad exists on the board and is on the case's net; a free
point lies inside copper of that net on that layer; kinds come from the enum; numbers are finite
and ≥ 0 where it makes sense; `sink` is a non-empty name; a heatsink holds only `theta_sa`.

**Heatsinks.** `merged()` gives every part `theta_jc` and `theta_cs` (declared or missing) and `sink` (declared, else the ref
as a `default`), lists every heatsinked part (also those that are no heat candidates), and adds `heatsinks`:
`[{name, theta_sa, parts}]`, the heatsinks in use plus any other declared one.

## Power tree (model/circuit.py, power_tree.py)

`power_tree.build` completes the tables with the schematic, `model/circuit.py` solves them (pure functions), and the
result is `merged()["tree"]`: `cases`, `power`, `nodes`, `problems`, `errors`, `scenarios`. It is empty without a source,
load or regulator table (`[links]` alone make no tree).

- **What is inferred** for a regulator: its type, input pins (VIN/IN/VI), output (the inductor pads on the output net of
  a switching one, else the OUT pins), ground pins, output voltage (as in "Inference", else the voltage in the net name).
  Defaults, said in the `why`: efficiency 0.85, quiescent current 0. Isolated regulators are declared, with their two
  grounds. A regulator of the schematic that shares no net with the tree is left out.
- **Links** join two nets. Found without a table, among the parts that touch a net of the tree (or one reached from it
  through other links): resistors of 0.1 ohm or less, 0 ohm included (the `Cuprum_R` field, else the value), fuses
  (`F*`) and ferrites (`FB*`), with a resistance only from `Cuprum_R`: their value is a rating or an impedance at high
  frequency, not a DC resistance. Parts marked DNP in the netlist are not links. A part on more than two nets (a 4
  terminal shunt) is named as needing `a` and `b`. Load switches, inductors, diodes and the rest are links only when
  declared; a declared link across the switching inductor of a regulator is left out, the regulator carries it.
- **Solve**, per scenario, from the loads up: linear Iin = Iout + Iq; switching and isolated
  Iin = Vout·Iout / (efficiency·Vin). The ground of a regulator takes Iin − Iout (positive enters the net); an isolated
  one +Iin on the input side and −Iout on the output side. Every net adds up to 0.
- **Groups**: nets joined by links are solved together, supplies and grounds alike. A group of supply nets has one
  feeder. The current of each link comes from nodal analysis of the links alone: the resistance of the copper is
  neglected, and so is the voltage a link drops (a regulator behind one sees the voltage of the feeder; behind a diode
  that is optimistic by its forward voltage). A link on no loop carries what its far side takes and needs no resistance.
  On parallel paths the current splits by resistance, so every link of a loop needs one, or the nets of the group get no
  case and the missing value is named; 0 ohm links in parallel share equally. A group with both a supply and a ground net
  is an error.
- **Cases**: one per net and scenario, named `tree <net>` (`tree <net> (<scenario>)` outside `main`), with source
  `inferred`, or `proposed` when a proposed value takes part, and a `why`. The switch node of a buck gets its own: in at
  the SW pin, out at the inductor, the output current (DC average). Every check reads them like `[[currents]]`; those
  take no part in the tree and both add up in a scenario. A load whose table does not name a scenario draws 0 A in it
  (said in the run). `[corners] current_factor` multiplies the loads and the tree is solved again.
- **Dissipation** of a regulator is Vin·Iin − Vout·Iout: its power for the thermal checks when neither `power_w` nor a
  `Cuprum_P` field give one. Of a link it is I²R, used the same way (and before the I²R the currents alone would say);
  with an unknown resistance the loss is unknown, said in the tree, and not guessed.
- **Not computed, never guessed**: nets with consumers that nothing feeds (the part in between is not a link), an
  unknown current and everything above it, the ground nets such a current returns through, and ground nets whose currents
  do not add up to 0 (two grounds joined by a part that is not a link). A loop, two supplies on one group of nets or a
  wrong table are errors; after a wrong table nothing is computed. Only positive rails are meant.
- The check `current.tree` reports all this and carries the blocks source → links → regulators → loads, and apart the
  links of the ground return, that Review and the report draw (`treeSections` in `review/tables.ts`), read only.

### Voltage budget (checks/budget.py)

`voltage.budget` gives, per load and scenario, the voltage between its supply and ground pads:

```
effective = nominal x (1 - accuracy) - copper on the supply - copper on the return - links
```

- **Nominal** and accuracy are those of the source or regulator that feeds the group of the load's supply net (declared or
  inferred voltage; accuracy 0 by `default`). The voltage is held between its output and ground pads (`output_ground` when
  isolated). Upstream of a regulator nothing counts; its dropout is not checked.
- **Copper** drops are potential differences between pads of one net in the DC solutions: the case of the tree, plus any
  `[[currents]]` of the same net and scenario (linear, so they add). **Links** drop I x R with the signed currents of the tree.
- **Worst**: with several pads, from the highest supply pad of the feeder to the lowest of the load, and from the highest
  return pad of the load to the lowest of the feeder; with parallel paths through links, the path that loses most.
- **Remote sense** (`sense`, `sense_ground`, pads on any net of the same group): what drops from the feeder to the sense
  pads is taken off, along the path that shares the most links with the one of the load. A sense point beyond a load can
  leave it above nominal (negative drop).
- **Verdict**: fail below the higher of `nominal x (1 - tolerance_pct)` and `v_min`, or when `nominal x (1 + accuracy)`
  (plus what sense adds) is above `nominal x (1 + tolerance_pct)`; info with the numbers without either limit.
- **Not evaluated** (a warning, never a pass): a net on the way that was not computed or whose case has a pad not joined by
  copper, a link without resistance that carries current, a link named `D*` (its forward voltage is not modelled), a return
  that does not reach the feeder's ground, an unknown voltage or ground, or an error in the tree. A scenario where the load
  draws nothing and no current flows on its way has no row; a load with no other scenario is not evaluated.
- The rows (`data.rows`) make the "Voltage budget" table of the Voltage view and of the report (`budgetLines` in `review/tables.ts`).
  With `[corners]` the check also runs with the thinnest copper, the highest currents and resistivity; link resistances and
  accuracies stay as declared.

## Import of a KiPI setup (kipi.py)

`import-kipi` reads `<board>.kipi-setup.yml` (`format_version` 2 or lower, written against KiPI 1.0.3, the format
its `AGENTS.md` and `PISetup.from_dict` define) with `yaml.safe_load`; no KiPI code is used. A pin reference with an empty
`pins` list is every pad of the part on that net.

| KiPI | cuprum.toml |
|---|---|
| `vrms`, `kind: source` (or none) | `[sources.NAME]`: `supply` = `output`, `ground`, `volts`, `accuracy_pct` |
| `vrms`, `kind: ldo` / `smps` / `isolated` | `[regulators.REF]`: `type` linear / switching / isolated, `input`, `output`, `ground` (isolated: `output_ground`, and `input_ground` is `ground`), `volts` |
| `efficiency` (switching, isolated), `quiescent_a` (linear) | the same keys |
| `acc_min`, `acc_max` | `accuracy_pct`, when the same above and below |
| `sense`, `ground_sense` | `sense`, `sense_ground` |
| `phases` | their pads merged, when each side stays on one net |
| `loads` | `[loads.NAME]`: `supply`, `ground`, `amps` = `current`; each of its `groups` is a load `NAME GROUP` |
| `tol_min`, `tol_max` | `tolerance_pct` when the same above and below, else `v_min` from the lower end |
| `links` with two sides on one part | `[links.REF]`: `a`, `b`, `ohms` = `resistance` (none for a diode model) |
| the nets those use | `[nets."NAME"] kind` = `power` or `ground` |
| `thermal`, when `enabled` | `[environment]` `ambient_c`, `airflow`, `air_speed_ms` |

`REF` of a regulator is the part that `cuprum.toml` or the schematic already feeds the output net with, else the part of
its `input` pins (then `ground`, `output`). `NAME` is the name in KiPI.

Not translated, and named in the report: negative rails; loads that feed current into a rail; parts with more than two
sides; dropout, input range, current limit, load line, bandwidth, mesh sense; the upper end of an uneven tolerance, DC
and AC shares of one; series inductance and SPICE models; nets in scope that nothing uses, excluded nets; capacitors,
probes, packages, Coupled Noise; mesh, via, AC and report settings, stackup, temperature limits; unknown keys.

Every value written is added to the `proposed` list of its table and followed by `# from KiPI`. A value the file already
has is never changed (a different one is reported). A whole table is left alone when the file has one of that name on
other pads, a source or load of another name on some of the same supply pads, or a link with `enabled = false`. Running
it again writes nothing. The result is then checked as `validate` does; a value KiPI does not have (a load without
ground pins) stays missing and is reported there.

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
  An SMD pad under 2 mm on its narrow side (the finger of a data connector) does not count when the name says a data
  line (USB D+/D-, DP/DM, or a `_P`/`_N` or `_DP`/`_DM` pair with both ends on the board); the `why` says it was skipped.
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
  when a pad of the resistor is an injection (current = largest |sum of injections| at one of its pads, over
  the cases of one scenario), diode Vf·I (0.45 V for SS/SB/MBR/BAT/1N58/Schottky,
  else 0.8 V), linear regulator (Vin − Vout)·Iout with Iout the declared outgoing current on the
  output net. A fitted two-terminal resistor between a net of kind `power` with a known `v_max` and a `ground` net (0 V
  when none is stated) that no other source gives a power takes V²/R, `inferred`, its `why` naming the rail and the
  source of its voltage (`rail_power`); it heats the board and counts as a heat source. A current declared through it
  wins, so it is not counted twice. The form shows the highest power over the scenarios. Tmax 125 °C (MCU modules ESP32/WROOM/STM32: 85 °C); TO-220/247/264 transistors are
  inferred to have a heatsink.
- **Ratings for later checks**: rated volts from `Cuprum_Vmax`, a `Voltage`/`Vmax`/`V_rated` field, any field
  holding just `50V`, or the value (`10uF/50V`); rated watts from a `Power`/`Wattage` field, the value
  (`2.2k 3W`), the chip package (0201 1/20, 0402 1/16, 0603 1/10, 0805 1/8, 1206 1/4, 1210 1/2, 2010 3/4,
  2512 1 W) or a wattage in a THT footprint name (`…_2W_…`); otherwise unknown. `PartInfo.lib` holds the
  symbol library and name (`Device C`) for the capacitor type rules.

## Forms of Setup

Every value has a chip with its source (declared, schematic field, proposed, inferred, default, missing) and the why in a
tooltip; proposed and inferred ones have a "Confirm" button (values without a control of their own, such as `v_min`,
`moves_with`, `sense_ref` and `soa`, are listed under the net or part). Editing a value declares it. The footer has "Save"
(`PUT /api/config`, also Ctrl+S), "Confirm all visible" (declares the visible inferred and field values) and the unsaved
state; server errors are listed there and shown next to the field. No emojis; state is colour, rings and words.

1. **Environment**: ambient, airflow, air speed (enabled only when forced), copper rise, fab, the convection model in use and
   the h values of the last run, the worst case, and the copper of each layer (`copper_um`).
2. **Nets**: name / kind / V max, a filter box and "power and analog only" (on by default; also keeps switching nets).
   Choosing a row selects the net on the board.
3. **Currents**: list of cases, each with a ring that is green when its sum is 0, red when not and amber while every current
   is 0. "New case" asks a name and a net (searchable list: click or Enter chooses, double click also creates the case).
   "Pick pads": clicking a pad of that net adds an injection row (pad id, amps, in/out; the first is in, the rest out), a pad
   of another net shows a message. "Free point" stores the clicked point (x, y, topmost visible layer) when it lies on copper
   of the case net. The injections of the selected case are drawn on the board (green in, orange out) with the running sum.
   Fault current (default from the fuse). Esc leaves pick mode. The scenario is a text field plus a chip per existing one.
4. **Parts**: ref / value / P (W) / heatsink / θjb / Tmax / T °C of the heat candidates (plus any part with declared values
   or on a heatsink); choosing a row zooms to the footprint and outlines it. T °C is, from the latest results, the board
   temperature under the part, or "Tj" and the junction temperature of a heatsinked part ("Tj ?" with what was missing).
   Ticking the heatsink box adds a detail row at once (button "θ" by the box; open at first while data is missing, and when
   Save reports an error in it): θjc, θcs, the heatsink name (placeholder = ref, a chip per existing heatsink) and the θsa of
   that heatsink, "shared by Q1, Q2" when shared. θsa is one value per heatsink; changing the name moves the part to another
   one. Transistors have an SOA button that opens a points editor, stored as `soa` in the toml.

## Review

The check picker (top bar) lists the data still missing with a button to the tab that takes it, All / None with "N of M
checks, about X s" (the sum of the last times of the selected checks, "(some unknown)" when some never ran) and one box per
check and per group (History's is fixed); every change is saved at once, and when that fails the box goes back and the error
is shown. A group shows its summary in plain words (`groupSummary`: how many checks failed, warned, passed or did not run,
and the most urgent finding), a line per check with its ring and summary or why it did not run, the findings (failed checks
first; error, warning, note) and, under the board, the map selector (check · case · layer) with opacity and colour scale:
Thermal opens with the temperature map, Current the current density, Voltage the potential, Switching the hot loop, any
other group its first map, each on F.Cu when that scenario or case has it. Thermal also lists the part temperatures
(temperature, limit, margin and kind: "junction", "board only" without θjb, "heatsink junction"; by margin, a click outlines
the footprint) and the energy balance.

## Checks

Check modules register their checks with `register(Check(id, group, title, needs, run, run_without=None))`
(`checks/__init__.py`; `checks/context.py` has the `Context`; the user interface and all result text are English); `run(ctx)` returns
`Result(status, summary, findings, overlays, data)`. A check that can be filtered also gives a `scope` (below). `status` is `pass | warn | fail | info |
skipped | notrun`; a finding has `severity`, `message`, `where` (x, y, layer, net, refs), `provenance`.

**Temporary copy.** DRC, ERC, the fab rules and kicad-happy run on a copy of the project folder (`integrity._copy`). In the
copied `sym-lib-table` / `fp-lib-table`, `${KIPRJMOD}` entries that leave the folder (`${KIPRJMOD}/../Library/…`) are rewritten
to the original absolute paths, and so are hierarchical sheet files outside it; other entries stay. Paths of the copy that show
up in messages are written back from `${KIPRJMOD}`, so the history sees the same finding on every run. Other files outside the
folder (for example a drawing sheet) are not followed.

**Showing a finding.** A click (`viewer.showFinding`, app and report) clears the previous marks and selection, then zooms to
`where.x`/`y` and marks it, or without a position outlines and frames the footprints of `where.refs`; `where.net` selects the
net. A schematic finding with nothing of that carries the tag "schematic only".

**Selection.** `runner.run_all(..., selected=ids)` (None = the stored selection) does not execute the other checks: each
gets a row with status `notrun` ("Not selected", no findings or overlays). History always runs; a run with nothing else
selected is refused. A check gives the same result whether or not the others run: whatever checks share is computed on
first use and cached on the context (copper geometry, DC solutions, thermal solves, and the DRC report, which
Courtyard overlap runs itself when the DRC check is left out). The info findings about unsolvable current cases go to
the first Current check that runs. (`kicad-cli` itself may list DRC and ERC findings differently from run to run.)

| Group | Check | Method | Pass rule |
|---|---|---|---|
| Integrity | DRC + schematic parity | `kicad-cli pcb drc --schematic-parity --severity-all --refill-zones --format json` | no errors |
| Integrity | ERC | `kicad-cli sch erc --format json`; schematic coordinates are not board coordinates, so a finding carries `where.sheet`, `where.refs` (the symbols it names that have a footprint on the board; power symbols have none) and, for two names on one net, `where.net` (the first of them that is a board net) | no errors |
| Integrity | Fab rules | DRC against the bundled `.kicad_dru` of the chosen fab (min track, space, drill, hole to copper, silk text, silkscreen to pad; see "Manufacturing checks") plus the rules of `fab_rules.py`: annular ring of vias and of plated through-hole pads separately, and track width and spacing of each copper layer by its weight (stackup or declared `copper_um`) and the layer count; the limits applied are in the result data | no errors; info when the fab publishes no value for something |
| Integrity | Solder mask bridges | the mask left between openings of pads and untented vias of different nets (see "Manufacturing checks") | no web narrower than the fab minimum (warn) |
| Integrity | Copper slivers | the copper a disc of the minimum track width cannot reach (see "Manufacturing checks") | none (warn) |
| Integrity | Acid traps | sharp wedges of bare board where a track meets a pad, a via or a track (see "Manufacturing checks") | warn below about 45 degrees, else info |
| Current | Current density | DC solver per current case (cases that are not solvable, i.e. without an entry and an exit point, are skipped with an info finding), then the cross section through every live cell (`solvers/sections.py`): the signed current that crosses it vs the IPC-2221 current (k 0.048 outer, 0.024 inner) of its width for `copper_rise_c`; cells within 1 mm of an injection pad get no verdict (sections of other cells may cross those zones); a finding gives the width, the current, x, y and the nearest pad of the case net ("near J1.2 at (x, y)"), one per hot region and per section. Concentration peaks apart, as info (at most 10): a cell at least 2.5 times denser than the average of its own section and denser than IPC allows per mm of that section | max section ratio ≤ 1 (warn > 0.8); peaks never change it |
| Current | Power tree | what `power_tree.build` could and could not compute (see "Power tree") | fail on errors, warn on anything not computed |
| Current | Return under sensing | the DC currents known on each ground net, superposed per scenario: the voltage between the ground pads of the parts that read analog nets, and the current that passes under them (see "Return current under sensing") | offset ≤ the stricter of `return_offset_mv` and `return_offset_pct` of the smallest shunt signal (warn) |
| Current | Capacity without data | per power net, narrowest neck by erosion between its pads → amps it carries | info |
| Current | Vias | current through each via from the solver vs IPC via capacity (barrel 25 µm) | ≤ 1 |
| Current | Thermal reliefs | the spokes filled around every pad joined with thermal relief, any net, and the current of the pad against what they carry (see "Thermal reliefs") | at least the project's minimum of spokes (warn; fail with no spoke, track or via); current / IPC-2221 capacity ≤ 1 (warn > 0.8) |
| Current | Fusing | Onderdonk on the same sections: the current of each one, scaled to `fault_amps`, must not fuse its width x copper thickness in 1 s | survives |
| Voltage | DC drop | solver: drop between injections, loss in W | drop ≤ 2 % of v_max (warn) |
| Voltage | Voltage budget | per load of the power tree and scenario: the voltage between its supply and ground pads after accuracy, copper (supply and return) and series links, with remote sense (see "Voltage budget") | ≥ tolerance / v_min; warn when not evaluated, info without a limit |
| Voltage | Ground offset | potential of every analog part's ground pin during each case | ≤ 10 mV warn |
| Voltage | Kelvin sense | for every shunt (R ≤ 0.1 Ω) with a pad on a case net (not a ground net): V(sense pad) − V(shunt pad) for the resistor/IC pads on the same net that also touch an analog net, vs I·R | ≤ 1 % of shunt drop (warn 0.5 %) |
| Voltage | Creepage and clearance | per barrier of `[barriers]`, the paths on the outer layers against IEC 60664-1 (see "Creepage and clearance") | distance ≥ required; warn when something cannot be evaluated; info without a barrier |
| Voltage | Clearance by voltage | min copper distance between every pair of nets with known v_max and more than 15 V between them (STRtree `dwithin`), vs IPC-2221C Table 6-1: B1 on inner layers; on outer layers of a bare board B2 (uncoated) for the distance from copper exposed by a solder mask opening to the other net and B4 (solder mask, assumed to be a permanent coating) for the distance from copper under the mask to the other net; one finding per pair, the one with the lowest distance / requirement, saying table and why. Openings (`geometry.mask_openings`): pads on F.Mask/B.Mask with their mask expansion, vias not tented on that side, tracks with a mask opening, drawings, texts and zones on the mask layer. Above 500 V the per-volt term is added to the 301-500 V value. Without voltages: the tightest gap per layer and the voltage it holds (B2 when exposed copper is part of that gap, else B4) ; an assembled board (`[environment] assembly`) has its own columns, see "Assembled board" | meets table |
| Thermal | Coupled heat map | compares `[measurements]` (see "Calibration"). Per scenario: 2D network per copper layer on a grid of 0.5 mm, its cells cut in two within 4 mm of the pads of a heated part and in four within 1 mm (not below 0.125 mm, only in two on boards of more than 80 k cells; a budget of extra cells, the most watts per mm² of pad first; parts under 20 mW are left), the heat of a part spread by the area its pads cover of each cell; the maps are averaged back to 0.5 mm and the part temperatures read on the fine cells (#173), FR4 and via coupling, convection + radiation, copper I²R from the DC solver (two passes); needs a heat source (a part power or a case) | every part's board temperature ≤ t_max; copper self-heating (the rise caused by the copper's own I²R alone, from a second solve with only those sources and the final pass's conductances and per-cell h, by superposition) at the hottest cell carrying current (Js ≥ 1 mA/mm): error above 2 × copper_rise_c, warning above copper_rise_c + 5 K; part Tmax uses the total temperature. Heatsinked parts are not in the board heat: the summary says "N heatsinked parts not in the board map (see Junction)", and it is at least warn, naming them, when some cannot be computed. Overlays: total temperature and copper self-heating (K) per layer |
| Thermal | Junction | parts heating the board: board temperature under the part + P·θjb, or the junction of the two-resistor model when θjc is given too (see thermal.py); without θjb the board temperature alone, said so and counted in the summary. Heatsinked parts, per scenario and without the board solve: heatsink Ts = ambient + θsa·ΣP of the parts on it, case Tc = Ts + P·θcs, junction Tj = Tc + P·θjc (rows of kind `sink`); one part of unknown power leaves its whole heatsink uncomputed. Also runs without a heat source when there are heatsinked parts | error above t_max, warning within 10 K, and warning naming what is missing for a heatsinked part that cannot be computed |
| Thermal | Thermal vias | parts ≥ 0.5 W with an exposed pad (SMD footprint with 3+ pads: pad named EP/0/PAD, or its largest pad when ≥ 4 mm² or the footprint is QFN/DFN/SOIC-EP/TO-252/TO-263/SOT-223): vias inside the pad | ≥ ceil(P / 0.25 W) (warn) |
| Parts | Resistor power | P (declared, I²R of the scenario, else V²/R from a rail to ground) vs rating (`p_rated_w`, field, value, package, THT footprint name; unknown: info listing) derated: 100 % up to 70 °C, linear to 0 at 155 °C (thick film) at the board temperature under the part | error P > derated rating, warning P > 0.5 × it |
| Parts | Capacitor voltage | V across = \|v_max(A) − v_max(B)\| (ground 0) vs rated voltage (`v_rated`, value, `Voltage` field, `Cuprum_Vmax`); ceramic (C_0402…C_2220 or Device:C): error > rated, warning > 0.5 × rated (DC-bias capacitance loss); aluminium electrolytic: error > 0.8 × rated; tantalum: error > 0.5 × category voltage (rated up to 85 °C, linear to 2/3 of it at 125 °C; 105 °C for polymer, told by "polymer" or "KO-CAP" in the value, footprint or fields, else MnO2 is assumed; temperature: board under the part, else ambient); film/other: error > rated; no rating: info listing | ok |
| Parts | Semiconductor voltage | largest \|Δ v_max\| among the pins of diodes, transistors and regulators vs `v_rated` or a rating from a field (`Cuprum_Vmax`, `Vmax`, `Voltage`; never from the value); TVS: warning when the net exceeds its stand-off; no rating: info listing | error above, warning above 0.8 × |
| Parts | Semiconductor power | power of every other part with `p_rated_w` (declared or computed, per scenario) against it, not derated for the temperature | error above, warning above 0.5 ×; warn when the power is unknown |
| Parts | SOA | declared [V, A] points of the DC line at a case of 25 °C (log-log line; flat below the first point, nothing allowed above the last): V = largest \|Δ v_max\| among the pins, I = largest \|sum of injections\| at a pad over the scenario's cases; the allowed current is multiplied by (Tjmax − Tc) / (Tjmax − 25), at most 1 (TI SLUAAO2 eq. 1; Toshiba "Derating of the MOSFET Safe Operating Area" p. 4 derates the DC line the same way), Tjmax = `t_max_c`, Tc = case on the heatsink or board under the part (which the case is not colder than) from the thermal solve; without it only the ambient is derated for and inside the line is a warning; the factor is applied to the whole line, also where a datasheet limits by current or R_DS(on) (conservative); MOSFETs above 1 W without a SOA get an info | inside |
| Switching | Hot loop | for every switching regulator from `infer`: the input capacitor is the capacitor between the regulator VIN net and a ground net with the shortest copper path to the VIN pin. Loop = cap VIN pad → regulator VIN pin → regulator ground pin or exposed pad → cap ground pad, each leg the shortest path along that net's copper (Dijkstra on a 0.1 mm raster of a window around the regulator, all layers, vias count their barrel length, 8 neighbours); area = `Polygon(path points).buffer(0).area` of the projected path (legs on different layers still enclose the magnetic area). Overlay: the path as an SVG polygon + polyline. No input capacitor: info "no input capacitor found for U16" | warn > 50 mm², fail > 150 mm² |
| Switching | Switch node proximity | minimum distance from each switching net (any layer) to each analog net (any layer); finding at the closest points; info list of the closest otherwise; copper area of each switch node per layer | warn < 5 mm; warn above 100 mm² of switch node copper on a layer |
| EMC | Return path | tracks of the covered nets crossing a gap of their reference plane (see "Routing of fast nets"); info without a ground pour. Never fails (heuristic) | warn |
| EMC | Plane edge | tracks over their reference plane but closer than `plane_edge_mm` to its edge for 2 mm or more (see "Routing of fast nets") | warn |
| EMC | Reference plane changes | vias of the covered nets whose two sides have different reference planes, against the nearest stitching via or capacitor | warn beyond `stitch_mm` |
| EMC | Stubs | dead ends the DRC did not report, and branches to a test point, on the covered nets but switching nodes | warn above `stub_mm` |
| EMC | Differential pairs | length difference and uncoupled length of each pair | warn above `pair_mismatch_mm` / `pair_uncoupled_mm` |
| EMC | Decoupling distance | for each IC (role ic, a regulator, or a library name that looks like an MCU/regulator/op-amp) power pin (netlist pin type `power_in` on a `power` net with v_max > 0; a regulator's VOUT net is skipped, its output caps belong to the hot loop): the nearest capacitor pad on the same net measured along copper (Dijkstra, 15 mm radius) | warn > 3 mm; warn "no decoupling capacitor within 15 mm" |
| EMC | kicad-happy | when `~/.claude/plugins/cache/kicad-happy/kicad-happy/<newest>/skills` exists: `analyze_schematic.py`, `analyze_pcb.py --full`, `analyze_emc.py --stage layout` (like the old `verificar.sh`) on a temporary copy of the project, cwd = a work folder inside a temp dir (the analysers write `analysis/` next to it), timeout 120 s. Each finding becomes a warning (error/warning) or info, tag `kicad-happy (heuristic)`; at most 60 are listed. Skipped with the reason when not installed | warn if any warning, else info |
| Assembly | Fiducials | footprints matching `^FID` or `Fiducial` per side that has SMD parts | warn < 2 on a populated side (matters only for machine assembly, said in the message) |
| Assembly | Test points | every power and ground net needs a test point (`TP*`, `TestPoint*`), a through-hole pad or a connector pin | warn per net without |
| Assembly | Courtyard overlap | F.CrtYd/B.CrtYd polygons of the same side, intersection > 0.01 mm²; pairs already in the DRC report (`courtyards_overlap`, matched by refs or by position within 1 mm; computed here when the DRC check is not selected) are skipped | error per pair |
| Assembly | Polarity marks | diodes, LEDs, ICs, electrolytic and tantalum capacitors whose footprint has no graphic on a silkscreen layer | warn per part |
| Circuit | SPICE operating point | needs the schematic, `kicad-cli` and `ngspice`. `kicad-cli sch export netlist --format spice`; runs only when ≥ 90 % of the parts that are not connectors/mechanical have `Sim.*` fields or are R/C/L/V/I primitives (otherwise skipped with "N parts have no SPICE model (first 10)"); the lines of the parts without a model are commented out, `.op` is appended, ngspice 60 s. Reports node voltages, source currents and the power V²/R of each resistor; warns when a resistor exceeds its derated rating (the `parts` ratings) or a power net's voltage exceeds its v_max | warn |
| Circuit | User simulations | every `*.py` (Cuprum's python) and `*.cir` (`ngspice -b`) in `<project>/cuprum/sims/`, cwd = that folder, 300 s each; skipped when the folder is absent | exit code 0 and no line starting `FAIL`/`FALLA`/`ERROR` (or `Error:`); last 40 lines kept in `data.sims`, shown in a collapsible block |
| History | Changes | compares each check that ran with the newest earlier run in which that same check ran (status not `notrun`), walking back over them; checks not run now, and checks that never ran before, count as neither new, unchanged nor fixed; the summary adds "N checks not run", and says "since each check last ran" when the baselines come from different runs. Per check the status change (better / worse / same) and the error and warning findings new, unchanged and fixed (by their id, see "Results"; one accepted since then counts as none of them). Summary "3 new problems, 2 fixed, 5 unchanged since <timestamp>". New findings carry `new: true` (a "new" tag in the UI); fixed ones are in `data.fixed` ("Fixed since last run" collapsible) | info |

### Filters (checks/filters.py, #48)

`[filters."check.id"]` of the toml has `include` and `exclude`, lists of `selector:glob` patterns (and `proposed`). A net is
matched by `net:`, `kind:` (of the net settings) and `class:` (the net classes of the `.kicad_pro`: assignments and patterns,
read by `ingest/kicad_files` into `BoardModel.net_classes`; a net with none is `Default`). A part is matched by `ref:`,
`value:` and `field:NAME` (a symbol field that is not empty, "no", "false" or "0") or `field:NAME=glob`. An object is judged
when it matches any include pattern, or there is none, and no exclude pattern; something between two objects (a clearance
pair, a differential pair, two courtyards) is included by either and excluded by either.

A check that can be filtered has a `Scope`: what its objects are (`nets`, `parts`, or `pins`, which take both kinds of
pattern) and `universe(ctx)`, all of them. In `run` it asks the context before it reports something (`ctx.judges_net`,
`judges_part`, `judges_pin`, `judged_cases`). **A filter never changes the physics**: artifacts and what checks share are
worked out without it (`ctx.unnoted`), so filtered and unfiltered runs solve the same things and reuse them.

| Objects | Checks |
|---|---|
| nets | `integrity.angles`, `slivers`, `acid_traps`; `current.density`, `capacity`, `vias`, `fusing`, `return`; `voltage.drop`, `budget` (the supply net of the load), `clearance`; `assembly.testpoints`; `emc.returnpath`, `planeedge`, `layerchange`, `stubs`, `pairs`; `switching.proximity` |
| parts | `thermal.junction`, `vias`; `parts.resistors`, `capacitors`, `semis`, `soa`; `assembly.courtyards`, `polarity`; `switching.hotloop` (the regulator) |
| pins | `integrity.mask_bridges`, `current.reliefs`, `voltage.ground`, `voltage.kelvin` (the shunt, on the sensed net), `emc.decoupling` |

The others cannot be filtered: DRC, ERC and fab rules (KiCad's reports), stackup, power tree, thermal map, fiducials (the
board as a whole), creepage (its barriers say what it judges), kicad-happy (accept its findings), SPICE, the user's
simulations and History. A filter on one of them, on an unknown id, or a pattern about something the check does not judge is
a validation error (in a file edited by hand, a run warns and does not use it).

A filtered result says it: the summary ends with "filter: N of M nets (K left out)", `data.filter` has the counts and what was
left out, and a pattern that matches none of the objects is a warning. When the filter leaves nothing, the check does not
run and is `skipped`. History does not count as fixed a finding about something now left out. The key of a filtered result
also takes its patterns and what they choose; the key of the others does not change. `GET /api/checks` gives each check its
`objects` and `coverage` (`{covered, total, unmatched}`).

### User rules (checks/user.py, trust.py, rules.py, rules_child.py, #46)

`checks.checks_of(project)` is `all_checks()` plus one Check `user.<file>` of group Rules for each `cuprum_rules/*.py` whose
name starts with a letter (the others are helpers). `trust.read` takes the bytes of the folder once; the digest of them is
compared with `trusted_rules.json` in the data folder of the user (D24). Not trusted: the Check has `blocked`, and its row is
`notrun` with `data.untrusted`; it is never imported, nor parsed. Trusted: `API`, `TITLE`, `OBJECTS`, `QUICK` and `TIMEOUT_S`
are read with `ast`; running it pickles the sources and a `rules.Board` to a temporary folder and starts `rules_child` with
`Context.run_process` (cancel and time limit kill the process group). It answers in JSON. Findings get the rule file, and the
kind and `v_max` of their net, as provenance. The digest is part of the cache key (`Check.version`); `Check.local` keeps a
rule out of the worker pool, which gets its tasks first. A rule is `slow` (not in the quick run) unless it says `QUICK`.

Trusting: `Session.rules`, `trust_rules(digest)`, `untrust_rules`; `GET /api/rules`, `POST`/`DELETE /api/rules/trust`;
`cuprum trust`; the Rules dialog of the top bar. The MCP server only says which rules did not run.

## Return current under sensing (checks/returncurrent.py)

The currents are those of every DC case on a ground net: the ones of the power tree, which know from where to where each
load returns, and the ones written by hand, which add to them as everywhere. So the result does not depend on the pads a
hand written ground case picked for the sensing parts. Per ground net and scenario:

- **Sensing parts**: those with a pad on a net of kind `analog` (inferred by name, such as ADC, REF or SENSE, or by being an
  input of an analog part; or set in `[nets]`, which is also how one is taken out). Connectors, transistors, inductors and
  shunts (R ≤ 0.1 Ω) are not. The first finding lists nets, why each one is analog, and parts.
- **Sensing area**: the copper of those nets and the pads of those parts, on every layer, seen from above, with
  `sense_area_mm` around.
- **Offset**: the voltage between the two ground pads of sensing parts farthest apart, from the DC solutions of the cases.
  What each load of the tree of 0.1 A or more returns is the tree with that load alone, less the tree without loads; each
  of them and each hand case is said to put so many mV between those same two pads, all from one solution with 1 A from one
  pad to the other (reciprocity); smaller loads and the quiescent currents of the regulators are "the rest".
- **Current under the area**: the largest net current that crosses, inside the area, one equipotential. It never exceeds the
  current there is and an area with all the copper gets all of it (tested). Measured on a grid solution, whose network
  conserves current exactly (a mesh does not from cell to cell), of 0.4 mm: the figure is good to some 10 %.
- **Limit**: `return_offset_mv` (10 mV, as Ground offset) or `return_offset_pct` (1 %, where Kelvin sense fails) of the
  smallest signal I·R on a shunt with 0.1 A or more, whichever is less. Both defaults and the 2 mm margin are Cuprum's own.
- **Map**: the return current density of the ground copper, faded outside the sensing area.

DC only: above some kHz the return current follows its trace, and the check says nothing about it. The offset is taken
between any two sensing parts of a ground net, whether or not one reads a signal of the other.

## Routing of fast nets (checks/signals.py, refplane.py, routing.py)

**Covered nets**: kind `switching` or `highspeed`; `signal` nets named like a bus or a clock (SDA, SCL, SCK, MOSI, MISO, CLK,
USB, SPI, XTAL); and both nets of a differential pair. A kind declared in `cuprum.toml` decides: any other than `highspeed` or
`switching` leaves the net out. Each result names the nets and why (`data.nets`). **Pairs**: names that differ in `_P`/`_N`,
`_DP`/`_DM` or `+`/`-` only, unless one is ground, power or analog (listed as left out: a sense pair carries no timing), and
the pairs declared with `[nets."A"] pair = "B"`.

The limits are keys of `[environment]`, edited in Setup with the environment. No standard gives them; the defaults are
Cuprum's own choice:

| Key | Default | |
|---|---|---|
| `plane_edge_mm` | 0.5 | from the edge of the track to the edge of the plane; 0 skips it |
| `stitch_mm` | 3 | from a via that changes plane to the return via or capacitor |
| `stub_mm` | 3 | longest stub |
| `pair_mismatch_mm` | 1 | interfaces that need less say so in their layout guides |
| `pair_uncoupled_mm` | 5 | leaves room for the fan out at both ends |

**Reference plane**: filled zones of ground and power nets. The reference of a net on a layer is the nearest layer of the
stackup with plane under at least half of those tracks, else under the most of them. Holes of a plane under 3 mm both ways are
antipads and fill artifacts, and planes are closed over slits under 0.1 mm. Around the net's own vias and through-hole pads
(their copper plus 1 mm) nothing is reported. A gap is 0.5 mm of track or more without plane under it, measured on the
geometry. When the reference covers under half of the tracks, the finding says there is no reference plane instead of a gap. Edge stretches next to a gap are the gap's, not the edge's.

**Layer changes**: a via with tracks of its net on two layers whose references differ. Both planes of one net: the distance to
the nearest via or plated pad of that net spanning both. Different nets: to the farther pad of the nearest capacitor (`C*`)
between them. A side with no plane at the via is left to Return path.

**Stubs**: a graph of each net's tracks, split where a track or via meets their middle. A dead end is a track end on no pad,
pour or via that leads anywhere; its length runs to the next junction. The DRC reports dangling tracks and vias, so those it
reported are not repeated (with a snapshot or without `kicad-cli` they are all reported). A branch to a test point (`TP*` or
a TestPoint footprint) is measured from the junction. Branches to other pads are destinations, not stubs.

**Pairs**: the length of a net is the longest of the shortest paths along its tracks between two of its pads, so stubs do not
count, plus the pad-to-die length that the board gives those two pads (`Pad.die_mm`; an older snapshot does not have it). Spacing: every 0.25 mm of each net, the gap to the other on the same layer; the pair's usual gap is the median of those
under 1 mm, and what is wider by 0.2 mm, or has no partner on its layer, is uncoupled; the worse of the two nets is given.

Against KiCad 10 (its DRC constraints `length`, `skew` and `diff_pair_uncoupled`), by choice:

- **Uncoupled length.** KiCad takes all the track of the longer net minus the stretches where a segment of one net runs
  parallel to one of the other with nothing between them, at any distance unless a `diff_pair_gap` rule bounds it; diagonal
  fan out that is not parallel counts as uncoupled even when it is at the gap. Cuprum measures the gap along both nets and
  compares it with the usual gap of the pair, so it needs no rule and does not call two tracks far apart coupled. The two
  figures can differ by several millimetres, either way: compare them with the limit of the same tool.
- **Branched nets.** KiCad's net length is all the copper of the net (and the pad-to-die of every pad on it), branches
  included, unless a `fromTo()` rule picks two pads. Cuprum takes the path between pads, which is what delays the signal; a
  branch is the stub check's to report.
- **Vias.** KiCad adds the height of each via from the stackup to the net length; Cuprum does not. A pair whose two nets
  change layers alike has the same mismatch either way, but the lengths read shorter than KiCad's.

One finding per net and layer (plane) or per net or pair, with the places in `data.at`.

## Manufacturing checks (checks/dfm.py, fab rules)

Figures of the manufacturers' capability pages, https://jlcpcb.com/capabilities/pcb-capabilities and
https://www.pcbway.com/capabilities.html, read 2026-12-24 (mm). "generic" takes the stricter published figure.

| | jlcpcb | pcbway | generic |
|---|---|---|---|
| Mask web, outer copper under 2 oz, green / black | 0.10 / 0.13 | 0.1016 / 0.1143 | 0.1016 / 0.13 |
| Mask web, 2 oz or more | 0.20 | 0.127 | 0.20 |
| Silkscreen to pad | 0.15 | not published | 0.15 |
| Hole to copper | to tracks: via 0.2, plated pad 0.28, unplated 0.2; inner layers: via 0.2, plated pad 0.3 | inner layers only, by layer count: 0.178 (3-4), 0.203 (5-6), 0.229 (7-8), 0.254 (10+) | 0.3 |
| Sliver | minimum track width | minimum track width | minimum track width |

**Silkscreen and holes are KiCad's DRC**, as `silk_clearance` and `hole_clearance` rules of the fab `.kicad_dru`: KiCad has
the exact outlines of the texts, so `BoardModel` keeps no silkscreen and these two need `kicad-cli` (a snapshot skips them).
The project's `silk_over_copper` and `hole_clearance` severities are set back in the temporary copy, so ignoring them in
the project does not hide the fab's limit. Silkscreen violations are grouped per footprint. KiCad reports a hole violation
only for a pair that has no copper clearance violation. What a fab publishes no value for is named in the summary and the
result is info, not pass (`fab_rules.unchecked`). jlcpcb speaks of tracks on the outer layers: pads and pours near holes
are not checked there.

The other three are geometry on `BoardModel`, and also run on snapshots:

- **Mask bridges**: distance between openings of pads and untented vias on one side, different nets. Openings that touch
  are left to the DRC (`solder_mask_bridge`), as is any place where the mask layer is drawn open. Narrower than the green
  figure is a warning; between green and black only, an info, since the mask colour is not read.
- **Slivers**: per layer, copper minus its morphological opening with a disc of the minimum track width. No fab publishes a
  sliver width; the narrowest copper it says it can etch is used. Left out: pieces under 2 widths long (tips of corners),
  under 0.01 mm thick (artifacts of fill and polygons) and tracks narrower than the minimum (DRC). KiCad's `copper_sliver`
  looks at zone angles with fixed tolerances and `connection_width` at necks between items; neither takes a fab width.
- **Acid traps**: per net and layer, vertices of the union of tracks, pads and vias where the two sides, measured 0.05 mm
  along the outline, close less than 80 degrees of bare board. Below about 45 degrees (44 in the code: a 45 degree entry is how boards
  are routed, and the outline rounds) the finding of that net and layer is a warning, else an info. Left out: wedges a pour of the net covers, and pairs of tracks
  that meet outside pads and vias, which Track angles judges (with its exception for chamfered tees). No fab publishes a
  figure; 80 and 45 are Cuprum's choices.

## Thermal reliefs (checks/reliefs.py)

A relief is one pad number of one part that a zone of its net joins with thermal relief on some layer (the zone's mode, the footprint's or
the pad's override). **Measuring**: in a band inside the gap (from 0.02 mm off the pad to 0.8 of the gap) each separate piece of copper of
the net that goes from the pad outwards is a bridge, and its width is its area over the depth of the band. Pour in it makes it a spoke;
otherwise it is a track or drawn copper (never wider than the track). A spoke that crosses the band at a slant measures wider: up to 1.45
times the set width it counts as set. Pour over more than 70 % of the band is a solid connection. Spokes of all layers add up.

**Starved** (any net): fewer spokes than `min_spokes` and no solid connection. A warning when a spoke, a track or a via in the pad still
connects it, an error otherwise. KiCad's `starved_thermal` says nothing about a pad with no spoke, so the two lists differ.

**Current**: a pad the cases name takes the sum of their injections in the worst scenario, compared with IPC-2221 (`copper_rise_c`, the
layer's thickness and k) of all its bridges plus the vias in the pad. A plated hole no case names takes what the DC solution passes through
it, compared layer by layer (the layers are in series). The resistance of the bridges across the gap and the drop are given, and above 0.8
a solid connection or wider spokes are suggested. IPC-2221 is for long conductors: on a spoke as short as the gap the capacity is
conservative, and the messages say so. Every other pad of a net with cases is taken to draw nothing, and a net of kind power, ground or
switching without any case has no pad current: one info finding per net says so and gives what its weakest relief carries.

Limits: a pad joined solid on one layer and with relief on another is not compared for a current the cases give it; the copper past the
spokes is not looked at (the current density check does that), so a spoke into a dead end still counts.

## Assembled board (checks/voltage_clear.py)

`[environment] assembly` is `bare` (default: B2 and B4 as above), `assembled` or `assembled_coated` (conformal coating). It
concerns the outer layers; inner ones stay B1. A **termination** is the exposed copper of a net inside the mask opening of
one of its footprint pads that gets a part soldered: the part is in the schematic and fitted (without a schematic every pad
counts, and the provenance says so). Vias, mask openings on tracks and drawings, pads of parts marked do not populate or
that are not in the schematic, and edge connector contacts are not terminations.

| Between (nets A and B, either order) | Uncoated | Conformal coating |
| --- | --- | --- |
| termination and termination | A7 | A6 |
| termination and any other copper of the other net | stricter of A7 and B2 | A6 |
| other exposed copper and the other net | B2 | B5 (edge contacts: B2) |
| copper under solder mask and the other net | B4 | B4 |

B4 applies wherever one of the two conductors is under the mask, on top of the row above; two exposed conductors are not
judged by it (at 101-150 V it asks 0.8 mm, more than the 0.64 mm of B2). The second row takes the stricter column because
the table names no column for a termination facing a conductor that is none: nothing that fails on the bare board passes
there for being assembled. Between two terminations A7 replaces B2, and from 31 to 100 V it asks for less (60 V: 0.5 mm
against 0.64 mm); at 30 V and below, for more (24 V: 0.25 mm against 0.1 mm).

Values (mm) up to each voltage (DC or AC peak) of IPC-2221C (December 2023); above 500 V, the last column is added per volt
over 500 to the 301-500 V value:

| | 15 | 30 | 50 | 100 | 150 | 170 | 250 | 300 | 500 | per V |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | 0.05 | 0.05 | 0.1 | 0.1 | 0.2 | 0.2 | 0.2 | 0.2 | 0.25 | 0.0025 |
| B2 | 0.1 | 0.1 | 0.64 | 0.64 | 0.64 | 1.25 | 1.25 | 1.25 | 2.5 | 0.005 |
| B3 | 0.1 | 0.1 | 0.64 | 1.5 | 3.2 | 3.2 | 6.4 | 12.5 | 12.5 | 0.025 |
| B4 | 0.075 | 0.075 | 0.3 | 0.3 | 0.8 | 0.8 | 0.8 | 0.8 | 1.6 | 0.00305 |
| B5 | 0.075 | 0.075 | 0.13 | 0.13 | 0.4 | 0.4 | 0.4 | 0.4 | 0.8 | 0.00305 |
| A6 | 0.13 | 0.13 | 0.13 | 0.13 | 0.4 | 0.4 | 0.4 | 0.4 | 0.8 | 0.00305 |
| A7 | 0.13 | 0.25 | 0.4 | 0.5 | 0.8 | 0.8 | 0.8 | 0.8 | 1.5 | 0.00305 |
| A8 | 0.13 | 0.25 | 0.8 | 1.0 | 1.6 | 1.6 | 1.6 | 1.6 | 3.0 | 0.0061 |

The sources are cited at the top of the module. Limits: pairs with 15 V or less between them are not judged (as on the bare
board). B2 and A7 hold up to 3050 m: with `[insulation] altitude_m` above it, B3 replaces B2 (also under the screws, see
"Mechanics") and A8 replaces A7; without an altitude, up to 3050 m is assumed and the provenance says so. The coating is
assumed to cover every termination; component bodies and lead shapes above the board are not modelled, only the copper.

## Creepage and clearance (checks/creepage.py, iec60664.py, surface_path.py)

Settings: `[insulation]` (pollution degree, material group, altitude, overvoltage category and mains voltage) and one
`[barriers.NAME]` per isolation barrier (nets `a` and `b`, functional / basic / reinforced, working voltage r.m.s. and peak,
optionally the transient voltage and `off_mains`). Nothing has a default but the working voltages, which come from the net voltages (taken as
DC, said in the provenance). A distance with something missing is not evaluated, says what is missing and is a warning.

**Sources of the tables.** IEC 60664-1 is paywalled. Every value was read from two public documents, which agree:
[IS 15382 (Part 1):2003](https://law.resource.org/pub/in/bis/S05/is.15382.1.2003.pdf), the identical adoption of IEC
60664-1:2002, and the [committee draft of edition 3](https://www.beama.org.uk/static/c1c7dfdf-7e2b-4d9d-9340e9962f25c83c/Insulation-coordination-for-equipment-within-low-voltage-supply-systems-Part-1-Principlesrequirements-and-tests-Proposed-horizontal-standard.pdf)
(109/166/CD). The edition in force (2020) was not read, so the 160 % of reinforced clearance for temporary overvoltage
rests on the draft alone. Table numbers are those of the draft, with those of 2002.

| What | Table or clause | Rule |
|---|---|---|
| Rated impulse voltage | F.1 (1) | from the mains voltage line to neutral and the category; `transient_v` of a barrier replaces it |
| Clearance, impulse | F.2 (2), case A | pollution degree column; linear between rows; the printed wiring relaxation of footnote 3 is not used |
| Clearance, peak voltage | F.8a (7a), case A | linear between rows |
| Clearance, temporary overvoltage | 5.2.5, 4.2.3, 5.4.3.2 (3.1, 3.3.3.2.2) | F.8a at the peak of Un + 1200 V r.m.s. (Un: `mains_v`), basic and reinforced, not functional; also with a declared `transient_v`, not with `off_mains`. The required clearance is the largest of the three and the finding says which governs |
| Reinforced clearance | 5.2.5 (3.1.5) | impulse: next preferred value, 160 % of one outside the series; peak and temporary overvoltage: 160 % (from the draft, more than 2002 asks; for solid insulation the temporary one is twice, which is not checked) |
| Altitude | A.2 | factor on the clearance; between rows, the upper one |
| Creepage | F.5 (4), general columns | r.m.s. voltage, pollution degree, material group; linear between rows; at least the clearance (5.3.2.5) |
| Rationalized mains voltage | F.3, F.4 (3a, 3b), column line to line | creepage only, basic and reinforced, not with `off_mains`: the r.m.s. voltage is the largest of the working voltage, its rationalized value and that of `mains_v` (230 V is read at 250 V) |
| Reinforced creepage | 5.3.5 (3.2.3) | twice basic |
| Grooves | 6.7 (4.2) | slots narrower than 0.25 / 1.0 / 1.5 mm (pollution degree 1 / 2 / 3), or a third of a clearance under 3 mm, are bridged |
| Material groups | 5.3.2.4 (2.7.1.3) | CTI: I ≥ 600, II ≥ 400, IIIa ≥ 175, IIIb ≥ 100; IIIb in pollution degree 3 above 630 V is a warning (footnote of F.5) |

**Paths** (`surface_path.py`). Faces are the two outer layers, their conductors the whole copper of each net. The clearance is
the shortest way through the air, the creepage the shortest way over the surface: a shortest path over the visibility graph
of the copper shapes and the convex corners of the air (cutouts, notches, non-plated holes). Copper of neither side of the
barrier is a floating conductive part that adds nothing (example 11 of the measurement rules), solder masked or not; put a net
on a side if that is not wanted. A path between faces goes over an edge of the board or the wall of a slot and adds the board
thickness; the points where it may do so are 0.25 mm apart. Solder mask is not counted as insulation. A distance is measured up
to twice the required one (at least 5 mm more); beyond that the finding says "more than". An error or note carries the path
(`data.path`, straight pieces with their layer) and its middle point as position.

When the lines of `Edge.Cuts` do not close, the reader takes the rectangle around them (`BoardModel.outline_closed`): slots
and cutouts may be lost and distances between faces may be overstated, so every barrier gets a warning.

**Not checked, and never passed as if it were:** solid insulation (copper of the two sides closer than required, seen from
above, on different or inner layers: a warning), working voltages above 1000 V, pollution degree 4, the printed wiring
columns, high frequencies, coatings, component bodies and packages, and IEC 62368-1.

## Mechanics (checks/mechanics.py, #85)

Settings: `[enclosure.NAME]` (face `front` or `back`, `max_height_mm`, optional `area` `[x1, y1, x2, y2]` in board mm, absent: the
whole face), `[mounting]` (`head_mm`, `chassis_v`), `[holes.REF]` (`head_mm`), `[parts.REF] height_mm` and, in
`[heatsinks.NAME]`, `side`, `area` and `clear_height_mm`. All edited in Setup, tab Mechanics.

**Heights** of a part, the first that says it: `height_mm` of the toml, the symbol field `Cuprum_Height` (mm), the 3D model of the
footprint. A field that is not a length is reported. The models are measured by `kicad-cli pcb export glb` on a temporary copy,
only for the parts that need it (`ingest/kicad_files/models.py` reads the bounds of each node named after a part, from the JSON of
the GLB): the highest point over the face of the board body for a front part, the lowest under it for a back one. A part whose
model kicad-cli could not add (even one of several), a snapshot, or a missing kicad-cli leave the height unknown: it is listed in
a warning, never passed, and the result is not kept (the libraries may be installed later). A model that is wrong or misplaced
is measured as it is; bounds of a tilted model are over the real ones.

**Zones.** A part is in a zone when it is on that face and its courtyard (without one, the box of its pads) overlaps the area.
DNP parts and footprints without pads or courtyard do not count; mounting holes and fiducials only when they have a
`height_mm`. Only the face a part is mounted on is judged: leads that come through to the other face are not. The heatsink check
is the same over `area`, leaving out the parts mounted on that heatsink; without `clear_height_mm` it warns.

**Mounting holes** are the drilled footprints named `MountingHole` and those of `[holes]`; the widest drilled pad of each is the
hole. On the outer layers the copper of every other net is measured from a disc of `head_mm` around it (`head_mm` 0: from the
hole), on inner layers from the hole. The voltage between is that of the net (`v_min` to `v_max`) against the screw: the net of
the hole's pad when it has one, else `chassis_v` (0 V by default, said in the result and the provenance). Above 0 V the distance
is that of IPC-2221C Table 6-1, B2 (B3 above 3050 m; uncoated: the solder mask under a screw head is not taken as insulation) or B1 inside. A
hole without a declared head is checked at the barrel alone and warned; a net without a voltage closer than 0.6 mm is warned.
The hole is taken as round (a slot by its long side), and component bodies under a screw head are not looked at.

## Part data from datasheets (datasheets.py, #88)

`cuprum import-datasheets PROJECT [--dir DIR]` and `POST /api/import-datasheets` (Setup, tab Parts; only the folder of the
project) write to `cuprum.toml` what the kicad-happy `datasheets` skill left in `datasheets/extracted/<part number>.json`
(its schema 1.0). Nothing is fetched, no key is needed and no check reads those files: the checks see the toml.

- **Match**: the part number is the first of the fields `MPN`, `Manufacturer Part Number`, `Mfr/Mfg Part Number`, `Part Number`,
  `MFR PN` of the symbol, else its value; `source.mpn` of the file must be the same. DNP parts are left out. A file whose PDF
  (`datasheets/<name of source.local_path>`) no longer has `source.sha256` is left out; without the PDF it is used and the
  citation says it was not checked.
- **Values** (never `typ` for a rating, only `high` or `medium` confidence, the most conservative of the entries):
  `v_rated` from `vds_max`, `vceo_max` or `vr_max` (a TVS: only an entry that says VRWM; a zener: none) or `VIN_max` of a
  regulator; `p_rated_w` from `power_dissipation` or `PD`, leaving out the entries given for a case temperature or a heatsink;
  `t_max_c` from `tj_max`; `theta_jc` (heatsinked parts) or `theta_jb` (the others), the highest among the entries whose condition names the
  package of the footprint (SOT-223, TO-252 = DPAK, TO-263 = D2PAK, SOIC, …). When none does, the highest of all, and the
  citation and the report say to check it.
- **Writing**: values go to `[parts.REF]` as `proposed`, with `cite.<key>` (manufacturer, part number, revision, page,
  section, parameter, conditions, confidence, file). A key that `cuprum.toml` has, or that the symbol gives (a field, or a
  rating in its value), is kept and the difference reported. Changing a value drops its citation.
- **Not imported**: the SOA (the format has no field for the figure), capacitor ratings (the skill has no capacitor block) and
  anything of distributor APIs.

## Solvers

- **dc.py** (`solvers/width.py` holds the width, medial axis and IPC/Onderdonk formulas): the grid covers only the net's bbox + 1 mm; vias and plated holes join every adjacent copper pair they span, spread over the cells of the barrel; the reference nodes are eliminated (Dirichlet), direct solve up to 400 k unknowns, Jacobi-preconditioned CG above; grid of `step` mm (default 0.2, coarser automatically if the grid exceeds 3 M
  cells); one node per copper cell per layer; sheet conductance `t/ρ` between neighbours;
  vias and plated holes join their layers with barrel conductance; injections spread over the
  pad's cells; reference = first injection; solve only the component connected to it
  (`connected_components`), report pads that are not connected. Output: potential per cell,
  current density per cell (A/mm, from the potential gradient × sheet conductance; magnitude and signed x and y
  components), current per via.
- **dc_mesh.py**, **mesh.py**: the same on triangles, the default (`[run] mesh`; `dc.solve(triangles=)`). The points are the outline of the copper, split until
  every piece of it is the side of a triangle, a lattice whose step goes from 0.3 mm at the edges to 1.2 mm inside, the outline of the pads where current
  enters and 8 points around each hole. scipy joins them (Delaunay) and the triangles outside the copper are dropped. Linear elements: the matrix of
  a triangle is `gs·A·∇Ni·∇Nj`. The first injection is at 0 V all over its pad, the others enter evenly over theirs. The result is read at the cells of
  the grid, where maps, sections and the thermal solve work: V between the corners of the triangle, J from its mean around each point. Narrow copper
  that the grid widens or cuts is right here: 5 to 8 times fewer unknowns, but making the mesh takes longer than that saves (GND of `Load`: 2.4 s against 1.2).
- **sections.py**: for every live cell of a layer, the straight chord across the copper through it, perpendicular to the
  current (J averaged over 0.6 mm), tried up to 30 degrees to each side in 10 degree steps (line orientations are
  multiples of 10 degrees), extended both ways until it leaves live copper; the shortest one is the section of the cell
  and its length the width. A chord is a digital line (one cell per column, or per row beyond 45 degrees) and its
  current is the signed sum of the network currents of the grid edges that cross it, absolute value at the end: the
  integral of J·n along the chord, exact on the grid, so a cut from edge to edge carries the conserved current and no
  section of a case carries more than what enters it. All the cells of a digital line share their runs, so a layer
  costs one sort per orientation and every live cell is evaluated (no screening): about 1 s for both layers of the
  GND of a 2 layer board (250 k live cells), 4 s for a layer of 2.9 M.
  In copper under 10 cells wide (`exact_sections`, with the mesh) the chords are measured on the outline itself and the current is read in the
  triangles: the width of a 0.1 mm track is 0.1 mm at any angle.
- **width.py** `local_width`: local thickness, 2 × the radius of the largest inscribed disk containing the cell (disk
  radii quantized above 8 cells); right-angle corners stay narrower. The capacity check uses only the distance
  transform it returns with it.
- **thermal.py** (pure numpy; `thermal_board.py` builds the model from the board). Grid over the whole
  board, step 0.5 mm, coarsened (steps of 0.05 mm) until at most 400 k cells per layer; one node per cell per copper layer
  inside the outline.
  **Refinement around the heated parts** (#173): a part smaller than the grid read up to 20 % cool (up to 38 K on a small
  diode). The cells within 4 mm of its pads are cut in two and within 1 mm in four (not below 0.125 mm; only in two on
  boards of more than 80 k cells), for the parts of 20 mW or more, the most watts per mm² of pad first, until the extra
  cells of a layer reach 16 k or 15 % of the board. The model is drawn on pixels of the finest cut and each cell is one node;
  cells of different size are joined by their two half cells in series, which conserves heat exactly. The maps are the area
  average back on the 0.5 mm grid; the part temperatures are read on the pixels. In-plane conductance per node `k_Cu·t_cu·fill + k_FR4,xy·t_share`, `t_share` = board thickness /
  number of copper layers, `fill` = copper fraction of the cell (all nets rasterized at 2× resolution and averaged),
  harmonic mean between neighbours; k_Cu 385, k_FR4 0.8 W/m·K in-plane and 0.3 through the board (Azar and Graebner
  1996; Sarvar et al. 1990). A dielectric thicker than 0.5 mm is cut into
  equal slabs of at most that, with nodes of their own. A dielectric under a face where a part puts heat also gets a slab of
  0.1 mm against that face (#173): the heat of a pad spreads in three dimensions from the first tenths of a millimetre, and
  with thick slabs it spread too well (θJA of published boards up to 13 % low, the 2.5 mm pad against the 3D model 13 %
  low); with it they are within 4 % of slabs of 0.05 mm all through, at a sixth more nodes. Between adjacent levels `k_FR4,z·A/d` (d from the
  stackup) plus, in the cell of every via and plated hole, `k_Cu·π·drill·25 µm/d` for each pair of layers it spans.
  Outer faces, cell by cell (#34): natural convection `h_top = 1.32·(ΔT/L)^0.25`, bottom face half of it, `L` = area /
  perimeter of the outline, ΔT the rise of that cell (floor 0.5 K); forced `h = 3.9·√(v/L_flow)` on both faces with
  `L_flow` = board length along x (assumption: the air flows along x; forced with v = 0 is natural);
  radiation `q = 0.9·σ·(Ts⁴ − Ta⁴)`, the exact exchange of a small grey surface with surroundings at the ambient.
  The balance is solved by Newton's method (the loss is convex in ΔT) until no node moves more than 0.05 K, 3 to 5
  linear solves from a 10 K guess and fewer for the second pass, which starts from the first. Assumption, said in a
  finding: applying the plate correlation at the local ΔT is an approximation (the boundary layer belongs to the whole
  face, so air warmed by neighbouring cells is not modelled). A single-copper-layer board puts both faces on that layer.
  The copper self-heating is the linear solve with the final pass's coefficient of each cell held and only the copper's
  sources.
  **Two-resistor packages** (JEDEC JESD15-3, #53): a part on the board (not heatsinked) with θjb > 0 (junction to board,
  measured as in JESD51-8; also of a part with an exposed pad: the model is built of θJB and θJC(top), and θJC(bot), to
  the pad on a cold plate, is not its board resistance — TI SPRA953 §2.4 and §4, ROHM 62AN156E) and θjc (junction to the top of the case) is a node of its own with its power: θjb to the
  cells under its pads, shared by the area of each under them (so the board end is their mean), and θjc in series with the case's convection and
  radiation to the ambient. The case is the box of the footprint's fabrication layer drawings (`Footprint.fab_box`); its
  top loses heat by the same law and coefficients as a cell of that face, at its own temperature, and the board area
  under it no longer does (cell by cell, by the covered fraction). Without that box no heat leaves to the air (all
  through θjb, said in a warning). The part's data has `t_junction`, `t_case`, `to_board_w`, `to_air_w`; the balance
  has `out.part_cases`. Assumptions: a boxy package of emissivity like the board's (not right for a bare metal lid), no
  heat from the case sides or the leads of their own, and the two-resistor model itself, which JEDEC gives as an
  approximation whose error grows when the board or the air differ much from the test conditions. JESD51-8 reads the board
  1 mm from the package, Cuprum joins θjb to the cells under the pads, so some board conduction is likely counted twice
  and a junction over an exposed pad reads hot (not quantified). Heat: part `power_w` (any provenance but missing; heatsink parts are left out and listed)
  spread over the cells of their pads on the layers they touch by the area the pads cover of each, plus the lateral copper loss per cell of every case of
  the scenario from the DC solver, plus the loss of every via barrel segment (g·ΔV², `segment_loss_w` of the DC
  result), half to each of the two layers it joins in the via's cell. Two passes: the DC cases
  are re-solved with `rho(T) = rho20·(1 + 0.00393·(T − 20))` from the first temperature map (the DC grid is sampled
  from the thermal one; barrels at the mean of their two layers there), the loss change is reported, and the network is solved again. Direct solve
  (`splu`), multigrid-preconditioned CG (pyamg) above 100 k nodes (400 k in dc.py). The thermal matrices of one network differ only in
  the face losses, so the multigrid of the first serves the Newton steps and the self-heating solve, in single precision. Output per scenario: temperature per cell and layer, board
  temperature per part (maximum over its pad cells), hottest point, total heat in, and an energy balance of the final
  pass: `ThermalResult.balance()` (also `summary()["balance"]`), in watts. `in` = parts + copper (sheets) + via_barrels, the last two adding up to `loss2_w - lost_w` (or `loss1_w` without a
  second pass), `solver_in` = the heat the solver really put on the nodes and `unplaced` = `in_total - solver_in` (about 0: a part or copper
  cell that fell outside shows up here); `out` = top and bottom face heat (`Solution.q_top_w`, `q_bottom_w`) each split into convection and
  radiation by the ratio of their coefficients, `out_total` = `q_out`; `error` = |out - in| / in. `not_included`: copper loss outside the outline, parts without a pad inside the outline, and heatsinked parts left out.
  Thermal map finding per scenario "Energy balance: 2.41 W in (parts 2.05, copper 0.36), 2.41 W out (top 1.31, bottom 1.1), error 0.02 %":
  warning above 1 % error, info otherwise; another warning when outside outline + parts not applied exceed 5 % of the heat in,
  naming the largest. A 120 x 90 mm board (2 layers, 61 k nodes) takes about 13 s cold
  (including the DC solves) and 8 s when the DC results are cached. Test-only knobs of `run_scenario`:
  `copper_loss`, `radiation`, `h_fixed`, `vertical_scale` (1e9 lumps the layers).
  The temperature map overlay is shared by all layers of a scenario (ambient to hottest point, dark blue → red →
  yellow, in °C); the check result data holds `scenarios: {name: {parts, h, balance_error, loss_pass1_w, …}}`, which
  the form reads back.

## Calibration with measured temperatures (calibrate.py)

`[measurements.NAME]` (Setup, tab Environment) is one temperature read on the real board in steady state: `temp_c` at `x`, `y` on an
outer `layer`, or with `ref` on top of a part that is solved as two resistors (compared with its case temperature), with optionally
the `ambient_c` of that moment, the `scenario` that was running and the `source` (instrument, date). The thermal map compares
every one in the nominal run ("measured 61 °C, computed 58 °C"; rows in `data.scenarios.NAME.measurements`), as rises over the
ambient when the run's ambient is not that of the measurement; a point off the board, an unknown scenario or a part without a
case temperature is a warning. The worst case run has no measurements, and its result keeps the nominal comparisons.

`cuprum calibrate PROJECT [--emissivity] [--write]` fits `convection_factor` (multiplies both convection correlations, cells and
cases) and with `--emissivity` the emissivity: least squares on the computed minus measured temperatures, one thermal solve per
scenario and ambient for every trial, factor bounded to 0.2 - 5. It refuses to be written when the points hardly depend on a
parameter, when both move the points alike (cosine of the Jacobian columns above 0.99) or when a fit ends at its bound.
`--write` puts the values and `calibration_source` (date, points, rms before and after) in `[environment]` as proposed. The fit
puts every error of the model into these numbers: a wrong part power comes out as a convection factor. No thermal camera
image is read: a colour picture does not carry temperatures, and raw camera files need the vendor's format, the emissivity of
each surface and an alignment with the board; type the camera's spot readings as measurements instead. Tested only with
synthetic measurements (the solve itself with other coefficients, plus noise), not against a real board.

## Point to point resistance (resistance.py)

1 A between two ends of one net, without a current case: the same `dc.solve`, copper thickness, resistivity (20 °C, nominal values, no
worst case) and `[run] mesh` as the checks. An end is a pad `REF.NUM` (every pad with that number) or a point `x,y,layer`, a disk of
0.3 mm radius. The first end is held at 0 V over its copper and the current enters evenly over the second, so the resistance is the
mean voltage there; swapping them changes it a little when the two pads differ. It refuses an unknown pad or layer, a point off the
copper, ends on different nets or whose copper overlaps, and ends the copper does not join. Its maps (current density, ending at the 99th
percentile so that the corners of a pad do not hide the rest, and voltage) go to the page and nowhere else: nothing is written.

`cuprum resistance PROJECT END END` prints the value; in the web it is the "Resistance" button over the board (`ResistanceTool.svelte`): the two ends are
clicked (a pad, or a point of the copper) or typed, the map is drawn over the board in place of the one of the results, and Clear,
Close, or reading the board again remove it.

## Results

`results.py` is the only code that knows the folder: `cuprum-results/<id>/` with `summary.json` (the run and its rows), `findings.json`, `maps/`
(`.png`, at most 1500 px, and `.npz` with `values`, float32 with 4 figures and NaN outside the copper, and `bbox`) and `report.html`; `latest` holds the id
of the newest. A run is written in a folder aside and renamed, so it is there whole or not at all. The `[run] keep` newest are kept (20), plus those
History needs: the last one in which each check ran. The `<id>.json` files of version 0.1 are read and count like the others.

Each finding has an `id`: a hash of its check, rule (or message without numbers), nets, parts and position rounded to 1 mm, so it is the same from
one run to the next; `-2`, `-3` tell apart those that share everything. `[[accept]]` with an `id` and a `reason` turns the finding into a note
(`data.accepted`) and the status of the row is worked out again from the ones left, unless it says something its findings do not.

`results.read` (and `/api/results/<id>`) gives a run in one dict, with the maps inline as base64.
Overlays: `{id, title, kind: "image", layer, case, png_base64, bbox, colorbar: {min, max, unit, label, stops}}`
(`case` is the scenario for temperature maps). Vector overlays (the hot loop) are `{id, title, kind: "svg", layer: "", case: <regulator>, svg: "<polygon…/><polyline…/>", points: [[x, y], …], bbox}`
and have no colour bar; the viewer mounts the string with `setOverlay`.
`runner.run_all` keeps the finished rows in `ctx.cache["rows"]` for the history check.
Which checks run: the stored selection; `--only a,b` replaces it and `--skip a,b` removes from it (or from `--only`), where
each token is a group name (any case) or a check id. An unknown token (the error lists the valid ones) or nothing left to run is
an error. `run` never writes the toml.
Fab rules: `cuprum/fab/{generic,jlcpcb,pcbway}.kicad_dru` (rule names start with `fab:`) followed by the rules `cuprum/fab_rules.py` builds for the board, written over the project's own `.kicad_dru` in a temporary copy of the project.
Review lists the findings of each group by severity; clicking one calls `showFinding`. Maps (current density,
potential, temperature) are overlay images with a colour bar, one selector per case and layer.

## Report

A finding with `x` and `y` has a thumbnail: an inline SVG of 12 x 9 mm of board around it, in the finding's layer (else the
first one), with its coordinates. `report/thumbs.ts` draws each layer once from the board JSON and the thumbnails `<use>` it,
each when it first comes on screen (all of them before printing).

`cuprum/report.py` builds the `report.html` of every run (also `cuprum run`) and serves it on `GET /api/report`. It fills the
template `web/dist/report.html` (a second Vite build, `vite-plugin-singlefile`, from `frontend/src/report.html`: the board,
finding and legend components of Review, read only) with the title, four JSON blocks (`board`, `results`, `config` = the
merged inputs, `meta`; `<` escaped) and the third-party licences. One file, no external requests (its CSP allows none).
Everything below the header is collapsible (`<details>`):

- Header: project, run time, Cuprum git short hash, counts by status and inputs by provenance. The fail, warn, pass and info
  counts are filter toggles (all on at first; a group with nothing left is hidden). A toolbar has "Expand all" and "Collapse all".
- "Checks that ran": one block per group (open; its line counts the checks by status; under it the summary of the whole
  group, as in Review, and under Thermal the table of part temperatures, where a click shows the part on the board, and `#energy-balance` (`balanceBlocks` in `review/tables.ts`): per scenario the rows In (parts,
  copper, total), Out (top and bottom, convection and radiation, total), Error and what is not included;
  opening or closing a group loads no map), one block per check (closed; status
  ring, title, status, number of findings and summary). Opened: the map selector with its colour bar, simulation output, the
  "Fixed since last run" block and the findings (errors first; past 20, a "Show all" button; click: shown on the board as in
  the app, `viewer.showFinding`).
  Opening a check by click or keyboard shows its first map and puts `#check-<id>` in the address; closing it clears the map.
  Only one map is shown at a time.
- "Not run" (closed, left out when empty): the `notrun` and `skipped` checks, each with its reason.
- "Inputs" (closed): one block per input group, listing every value with its source and why.

A `#check-<id>` address (on load or when it changes) opens that check, turns its filter back on and scrolls to it. The board
is the same `SvgBoard` class as in the app, so it zooms and pans. Printing opens every block (`beforeprint`/`afterprint`, plus
CSS for the closed ones), shows every finding whatever the filters, uses a white background, hides the board and shows each
map as a static picture drawn by `report_static.py` (PIL: outline, the layer's copper, pads, overlay) embedded as a PNG.
`GET /api/report` also rebuilds the cached file when it is older than `report.py`, `report_static.py`, the template
or the licences, so an old run gets the current layout.
The top bar has "Report" (new tab on `/api/report`) and "Download report" (`/api/report?download=1`); `cuprum report --pdf`
prints the file with Playwright.
