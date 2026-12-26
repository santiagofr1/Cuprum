# Cuprum — decisions

Short records of the choices behind [ARCHITECTURE.md](ARCHITECTURE.md). A decision is changed by
adding a new entry that supersedes it, not by editing the old one.

## D1 · Python stays the language of the core (2026-12-17)

**Context.** The solvers, checks and inference are written and tested in Python on numpy, scipy and
shapely.
**Decision.** Keep Python. Rust (PyO3 + maturin) only for loops that profiling proves hot.
**Why.** The numeric ecosystem (sparse solvers, multigrid, FEM, geometry) has no equal; a rewrite
would cost months and gain little where scipy already runs native code.

## D2 · Leave pcbnew before KiCad 11 (2026-12-17)

**Context.** The SWIG `pcbnew` bindings are deprecated since KiCad 9 and removed in KiCad 11. Cuprum
calls them about 220 times, mostly in `geometry.py`, `board_json.py` and `board.py`. pcbnew is not
thread safe, which forces a global lock during runs.
**Decision.** A plain-data `BoardModel` that only the ingest layer fills.
**Why.** Survives KiCad 11, removes the lock, makes snapshots and parallel workers possible.

## D3 · Own .kicad_pcb reader plus kicad-cli (2026-12-17)

**Context.** The IPC API needs a running KiCad; Cuprum must also run headless (CI, MCP).
**Decision.** Read the s-expression files directly; refill zones with
`kicad-cli pcb drc --refill-zones --save-board` on a temporary copy (available in KiCad 10.0.9).
**Why.** Works without a KiCad window, in containers and after KiCad 11. Risk: pad shapes and mask
expansion must be reproduced exactly; the parity test against pcbnew covers it while both exist.

## D4 · KiCad plugin over the IPC API, only to launch and cross-probe (2026-12-17)

**Decision.** A `kicad-python` plugin with a "Check with Cuprum" button and "Show in KiCad".
**Why.** The supported plugin interface; computation stays in the engine so the plugin is small.

## D5 · FastAPI for HTTP (2026-12-17)

**Context.** Today's server is `http.server` with hand-written routing, no Host or Origin checks.
**Decision.** FastAPI / Starlette on uvicorn, bound to 127.0.0.1, trusted hosts, Origin check, session
token.
**Why.** Validation and OpenAPI from the same pydantic models, SSE support, security middleware.

## D6 · Svelte 5 + TypeScript for the interface (2026-12-17)

**Context.** About 2 000 lines of framework-free JavaScript, a duplicated viewer for the report, and
coming screens (power tree editor, inspector) that need components and state.
**Decision.** Svelte 5, TypeScript, Vite; built files committed in `cuprum/web/dist/`; the report is a
single-file build of the same components.
**Why.** Small runtime, compiled components, one code base for the app and the report, typed API
client generated from OpenAPI. Node is needed only to develop the frontend.

## D7 · pydantic + tomlkit for settings, with schema versions (2026-12-17)

**Decision.** One pydantic schema; tomlkit to write; `schema = N` with migrations.
**Why.** One source for validation, forms, MCP tools and docs; comments written by hand survive a
save; older files keep opening.

## D8 · Engine with declared inputs, cache and worker processes (2026-12-17)

**Decision.** Checks declare inputs, outputs and cost; shared results are artifacts cached by input
hash; checks run in processes that load the board from a snapshot.
**Why.** Re-running without changes is instant, watch mode becomes cheap, cancelling is reliable and
the web never waits for a lock.

## D9 · Stable finding ids (2026-12-17)

**Decision.** A finding's id is a hash of check, rule, refs, nets and rounded location.
**Why.** History, accepting a finding and comparing runs need to recognize the same problem across
runs.

## D10 · The power tree is the main electrical input (2026-12-17)

**Decision.** Sources, regulators, loads and series links describe the circuit; current cases are
derived from them, hand-made cases stay for what the tree cannot express.
**Why.** Fewer numbers typed by hand, regulator input currents computed, and a voltage budget per
load becomes possible.

## D11 · `proposed` provenance for values not written by the person (2026-12-17)

**Decision.** Values written by an agent or taken from a datasheet lookup are `proposed` until the
person confirms them.
**Why.** An assumed value must never look like the person's own data.

## D12 · Incremental migration (2026-12-17)

**Decision.** No rewrite: phase by phase, the suite green after every merge, the old interface alive
until the new one covers it.
**Why.** The current code works and finds real problems on real boards; it is the reference the new
parts are checked against.

## D13 · Docker from the start (2026-12-17)

**Context.** Cuprum needs KiCad 10 (kicad-cli, and pcbnew until F1 ends), ngspice and a given Python;
the suite only ran on one machine.
**Decision.** A Docker image on `kicad/kicad:10.0` is the official way to run and test Cuprum from
F0, and CI uses the same image. Native runs stay supported; the KiCad plugin stays native.
**Why.** One environment for development, tests, CI and users; pinned versions; a memory limit.
Costs: only mounted folders are visible, the image is several GB, and the server must be published
on 127.0.0.1 only.

## D14 · License GPL-3.0 (2026-12-17)

**Decision.** Cuprum is licensed under the GNU General Public License v3.0 (`LICENSE`).
**Why.** The same family as KiCad; improvements stay open; code from GPL-compatible tools can be reused.

## D15 · Platforms through Docker; KiCad 10 now (2026-12-17)

**Decision.** Linux, Windows and macOS are supported through the Docker image; native runs are
developed and tested on Linux; the KiCad plugin is native on each system. KiCad 10 only for now; when
KiCad 11 comes out CI runs both while both are supported.
**Why.** One image instead of three native installs of KiCad, ngspice and Python.

## D16 · Accuracy measured against other tools (2026-12-17)

**Decision.** The solvers are compared automatically, in CI, with padne, KiPI, kicad-irdrop, Elmer FEM
and closed-form cases on the same generated test boards; each check has a tolerance and the accuracy
table is published with every release.
**Why.** Numbers a designer can trust need a measured error, not only tests that the code runs.

## D17 · Session token as a cookie, response models that only document (2026-12-22)

**Context.** D5 with a web interface that is plain JavaScript and uses `fetch`, `EventSource`, links and `window.open`, and answers
as large as a whole board, serialised once.
**Decision.** The token of the printed address becomes an `HttpOnly`, `SameSite=Strict` cookie named after the port; other clients
send `Authorization: token`. One middleware checks everything before any route, and only `/` and `/static` are public. The
pydantic models are declared for the OpenAPI and are not used to build the answers: a test validates real answers against them.
**Why.** A cookie travels with every kind of request the page makes, without the page handling the token. Passing the board and
the results through models would parse and serialise them again, and could change their shape without anyone asking.
**Left as it is.** The token is in the arguments of the browser while it starts (Jupyter avoids this with a redirect file, which
sandboxed browsers may not read).

## D18 · Subcommands on Typer, the old forms translated apart (2026-12-22)

**Context.** One argparse command with ten exclusive options, used by the guide for agents, the launcher, Docker and people.
**Decision.** Typer subcommands in `cli.py`. A first word that is not a command goes to the old parser (`legacy.py`), which calls
the same actions and keeps its exit codes (1 for any problem); the subcommands separate 1 (problems found) from 2 (could not
be done). No `report --pdf`.
**Why.** Scripts keep working; CI needs to tell a board that fails from a run that did not happen. A PDF would need a browser
engine or a heavy library for something any browser already does with the HTML.

## D19 · MCP: short answers, proposed writes, the SDK guards stdout (2026-12-23)

**Context.** An agent reads everything a tool returns, a run holds hundreds of findings, and whatever reaches stdout next to the
protocol breaks the connection.
**Decision.** The `mcp` SDK 2.x over stdio; tools only call `Session`; JSON text cut into pages, maps only as pictures. Every write
is proposed: it does not override a value of the person, in `cuprum.toml` or in a `Cuprum_*` symbol field. `[[accept]]` has no
`proposed` list, so no MCP tool accepts a finding: it would turn a fail into a pass without the person.
**Why.** One behaviour for every client, and what an agent assumed never looks like what the person said.

## D20 · KiCad over the IPC API: the server cross-probes, the plugin only launches (2026-12-23)

**Context.** What KiCad 10.0.9 with kicad-python 0.9 offers, tried against a real editor: saving the board, reading
footprints, tracks, vias and pads with their ids, selecting them (`AddToSelection`), running an editor action
(`common.Control.zoomFitSelection`, through `RunAction`, which KiCad documents as unstable) and adding DRC markers
(`InjectDrcError`). There is no command to move the view to a coordinate, none to bring the window to the front, nothing for
the schematic editor, and markers cannot be listed back.
**Decision.** The plugin (python runtime: KiCad makes its environment and installs kicad-python on first load) saves and runs
`cuprum open --reuse`, with the Python `cuprum plugin install` wrote down. The server talks to KiCad itself, over the local
socket, only to the editor whose open board is the project's: no secret passes between the two. To reuse a server, each
writes `run/<pid>-<port>.json` (mode 0600) in the data folder with its token and a key; whoever listens on the port must
prove it holds the key (`/api/hello`, an HMAC of a nonce) before the token is sent.
**Why.** "Show in KiCad" also works when Cuprum was opened from a terminal. A file of a dead server must not hand the token to
whoever took its port.
**Left as it is.** A server started by the button stays until the session ends or it is killed. The browser gets the token in
its arguments, as with `cuprum open` (D17).

## D21 · Findings inside KiCad are DRC markers put through the API (2026-12-23)

**Context.** Looked at in KiCad 10.0.9: the DRC dialog saves reports and cannot load one; there is no "go to coordinate";
a script that writes markers into the board would change the file (markers are not stored in it). `InjectDrcError` of the
IPC API puts markers that the dialog lists and jumps to.
**Decision.** "Mark in KiCad" puts the errors and warnings of the last run as markers. No report file, no copy of
coordinates (there is nowhere in KiCad to type them; the CSV export has them for those who want them).
**Why.** It is the only one of the options of the issue that KiCad 10 can open.
**What KiCad does not do.** Markers have two severities (no notes), cannot be listed back, do not refresh an open dialog, are
gone on the next "Run DRC" or restart, and need the API and a native Cuprum.

## D22 · The new interface lives at /new until it covers everything (2026-12-23; done in F5)

**Context.** The Svelte interface (D6) arrives screen by screen; the current one does everything.
**Decision.** It is served at `/new`, with a link from `/` and back; `/` keeps the current interface until the new one covers it.
Its build is committed, and CI fails when it is out of date. Browser tests stay in Python Playwright, with the fixtures of the
other tests; Vitest covers only geometry, the API client and the drawing.
**Why.** Nothing is lost in between, running from git needs no Node, and one test runner drives the real server.
**Outcome.** It covers it: it is served at `/`, `/new` redirects there and the old `web/*.js`, `*.css` and `index.html` are
gone.

## D23 · Creepage and clearance by IEC 60664-1 only, with the general columns (2026-12-24)

**Context.** IEC 60664-1 and 62368-1 are paywalled. The 60664-1 tables can be read in two public documents (the Indian
adoption of 2002 and a committee draft of edition 3) that agree; no source that can be cited was found for the tables of
62368-1. A wrong value here passes a product that can hurt someone.
**Decision.** Only IEC 60664-1, only values read in those documents, and the general creepage columns, not the smaller ones for
printed wiring material. What is not covered is said in the result and gives no pass.
**Why.** The printed wiring columns ask for protection against pollution that a board file cannot show; erring large costs
board space, erring small costs safety.

## D24 · User rules run only when their exact bytes are trusted on this computer (2026-12-24)

**Context.** Rules are Python next to the project (#46). Projects are downloaded and shared, so a file that runs because a
project was opened, listed or checked is remote code execution.
**Decision.**
- Nothing of `cuprum_rules/` runs until the user trusts it: `cuprum trust` (shows the files, asks; `--yes` for a script) or
  the web page (shows the files; the request names the hash of what was shown). No MCP tool grants it.
- Trust is the SHA-256 of the names and contents of every `.py` of the folder, for that project folder, kept in the data folder
  of the user. A trust file inside the project is ignored; `cuprum.toml` has no key for it.
- The server and the command line never import a rule. The files are read once (no symbolic links, UTF-8, at most 256 KiB),
  hashed, and those bytes go to a process started for the rule, which compiles them from memory: no `__pycache__`, no import
  from the project folder, nothing read again between the check and the run.
- One file is one check, `user.<file>`, so listing needs no code and no id collides with a built-in one. Title, objects and time
  limit are read from the syntax tree, only once trusted.
- The public API is `cuprum.rules` (version 1); a file declares the version it was written for.
**Why.** A process per rule costs a start-up, but it is what makes a hang or a crash an error of one row and cancelling work,
and it keeps rule code out of the server, which holds the session token and every project the page opens. The kept result
makes unchanged runs free of it.
**What this does not do.** It is no sandbox: a trusted rule can do whatever the user can, and can read or import files that
are not part of the hash. Whoever can run commands as the user (an agent with a shell included) can trust rules or write the
trust file. Look-alike characters can deceive a reader; control and direction characters are shown written out.

## D25 · Clearance by voltage follows IPC-2221C (2026-12-26)

**Context.** Revision C (December 2023) replaces B, renames the columns of the assembled board and changes values, most of
all under solder mask (B4: 0.13 to 0.3 mm at 31-100 V, 0.8 to 1.6 mm at 301-500 V). The standard is paid; its page with
Table 6-1 is published with the permission of IPC and agrees in every cell with a table typed by another author (#165).
**Decision.** Only revision C. B4 judges the distance from copper under the mask; between two exposed conductors their own
column applies, as B4 now asks for more than B2 in some rows.
**Why.** B is superseded and looser where most copper is, under the mask. Offering both would double what a user has to
choose without a reason to pick the old one.
