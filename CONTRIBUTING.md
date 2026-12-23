# Working on Cuprum

## Where things are

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): where the code is going.
- [docs/ROADMAP.md](docs/ROADMAP.md): phases, issues in working order, dependencies.
- [docs/DECISIONS.md](docs/DECISIONS.md): why each choice was made.
- [docs/UI.md](docs/UI.md): how the new interface looks and behaves.
- [docs/DESIGN.md](docs/DESIGN.md): how the code works today.

## Picking an issue

Take the first open issue of the current phase in [ROADMAP.md](docs/ROADMAP.md) whose dependencies are
closed. Issues carry the milestone of their phase (`F0 · Estabilizar` …, named in Spanish like the issues) and an area label
(`área: núcleo`, `área: solver`, `área: chequeos`, `área: web`, `área: api`, `área: kicad`,
`área: tests`, `área: docs`). Issues are written in Spanish; code, docs and interface in English.

## One issue, one branch

```
git switch main && git pull
git switch -c feat/<number>-<short-name>      # or fix/<number>-<short-name>
```

## Definition of done

1. A bug first gets a test board or case that reproduces it (`tests/boards/<name>/`, see
   `tests/boards/README.md`), then the fix.
2. New behaviour has tests; solver changes also check a property (conservation, symmetry, energy
   balance) or a value computed by hand.
3. The full suite passes:
   ```
   .venv/bin/python -m pytest -q -n 6 --dist loadfile     # 4 min with 12 threads and 14 GB; fewer workers with less memory
   ```
   only the quick ones, under a minute: `-m "not slow"`;
   and inside the image as well (`docker compose run --rm test -q`; the real docker tests: `CUPRUM_DOCKER_TESTS=1 .venv/bin/python -m pytest tests/test_docker.py`).
4. Nothing in `cuprum/` imports `pcbnew`, and only `cuprum/ingest/` knows the KiCad board format. `tests/pcbnew_reference.py` reads
   a board with `pcbnew` to check the reader; those tests are skipped where KiCad has no Python library.
5. `DESIGN.md` describes the code as merged; `ROADMAP.md` and `ARCHITECTURE.md` are updated when the
   plan changes; a changed decision adds an entry to `DECISIONS.md`.
6. Commit messages say what changed and why, in English, and name the issue (`(#60)`).
7. The pull request closes its issue (`Closes #60`).

## Frontend

The interface is in `frontend/` (Svelte 5, TypeScript, Vite; Node as in `frontend/.nvmrc`). Its build is
committed in `cuprum/web/dist/`, so running Cuprum needs no Node. In `frontend/`:

```
npm ci
npm run dev        # with Cuprum on port 8765; open http://localhost:5173/?token=<its token> once, then http://localhost:5173/static/dist/
npm run check      # types
npm test           # Vitest
npm run build      # then commit cuprum/web/dist with the change; CI fails when it is out of date
```

After a change to the API: `CUPRUM_UPDATE_OPENAPI=1 .venv/bin/python -m pytest tests/test_frontend.py`, then `npm run gen:api`, and
commit both. The browser tests of the interface are in Python (`tests/test_ui_new*.py`, shared helpers in
`tests/ui_new_common.py`).

## Pictures of the screens

`tests/test_visual.py` compares the screens of the interface and the report with the pictures in `tests/visual/`. They hold
only in the docker test image (its fonts and browser draw them), so elsewhere the module is skipped. After a change that is
meant to be seen, write them again, look at each one and commit them:

```
docker compose run --rm --build -e CUPRUM_UPDATE_VISUAL=1 -v "$PWD/tests/visual:/opt/cuprum/tests/visual" test tests/test_visual.py
```

(`mkdir -p tests/visual` first; the image writes as user 1000.) On a failure, the picture of now and one with the differences
in red are left in `visual-diff/`; CI uploads them as the `visual-diff` artifact. To see them from a local run, add
`-v "$PWD/visual-diff:/opt/cuprum/visual-diff"`.

## License

Cuprum is GPL-3.0; contributions are accepted under the same license.

## Rules that do not change

- Every input value carries its provenance; nothing is guessed silently.
- Millimetres, KiCad orientation, `.` as decimal separator.
- The server binds to 127.0.0.1 only, and nothing but the files of the page is served without the session token.
- No personal data, local paths or private board names in the repository, tests or screenshots.
