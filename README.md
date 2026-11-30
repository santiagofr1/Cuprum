# Cuprum

Cuprum checks a KiCad project the way a bench test would, before the board is made. Many
problems in a PCB (a trace too thin for its current, a hot spot, a gap too small for the
voltage across it) only show up once the board is built. Cuprum opens the real copper of
every layer in a browser, asks for the electrical data it cannot infer, and draws the
results on the board.

## Requirements

- KiCad 10 (`kicad-cli` and the `pcbnew` Python module of the system Python)
- Python 3.10+

## Usage

```
./cuprum.sh                       # opens the browser on a project picker
./cuprum.sh <project folder>      # or a .kicad_pro / .kicad_pcb: opens that project directly
./cuprum.sh <project> --run       # headless: run every check, exit code 1 on errors
```

The first run creates a `.venv` and installs `requirements.txt`. The page opens at
`http://127.0.0.1:8765`. Options: `--port`, `--no-browser`, `--run` (needs a project).
The picker searches for projects, lists the recent ones (`~/.config/cuprum/recent.json`) and
browses folders; the "Open project" button in the header brings it back at any time.

## Status

Viewer, settings form, checks and results tabs, project picker. See `docs/DESIGN.md` for the full design.
