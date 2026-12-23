"""The "Check with Cuprum" button of the PCB editor: save the board and open Cuprum on its project.

It only launches. `cuprum open --reuse` uses the Cuprum that already has the project open, or starts one, and opens the
browser; "Show in KiCad" in that page is what talks back to KiCad. KiCad shows what a plugin writes to stderr, so nothing
is written there unless something went wrong.

cuprum.json, written by `cuprum plugin install`, says which Python runs Cuprum.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WAIT_S = 8          # a Cuprum that cannot start says so sooner than this


def board_file(kicad):
    """Save the board in the editor and return its path."""
    board = kicad.get_board()
    document = board.document
    if not document.board_filename or not document.project.path:
        raise ValueError("save the board in a project first")
    board.save()
    return Path(document.project.path) / document.board_filename


def launch(pcb, config, wait_s=WAIT_S):
    """Start `cuprum open --reuse` on its own; returns an error message, or None."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "VIRTUAL_ENV", "KICAD_API_TOKEN")}
    env["PYTHONPATH"] = config["path"]
    command = [config["python"], "-P", "-m", "cuprum", "open", "--reuse", str(pcb)]
    detached = {"creationflags": 0x00000008 | 0x00000200} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                                   **detached)
        until = time.monotonic() + wait_s
        while time.monotonic() < until and process.poll() is None:
            time.sleep(0.1)
        if process.poll() in (None, 0):
            return None
        errors.seek(0)
        said = errors.read().decode("utf-8", "replace").strip()
    return said[-2000:] or f"Cuprum ended with code {process.returncode}"


def main(kicad=None):
    try:
        config = json.loads((HERE / "cuprum.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("Cuprum is not set up: run `cuprum plugin install`", file=sys.stderr)
        return 1
    try:
        if kicad is None:
            from kipy import KiCad
            kicad = KiCad(timeout_ms=15000)
        wrong = launch(board_file(kicad), config)
    except Exception as e:
        wrong = str(e)
    if wrong:
        print(f"Cuprum: {wrong}", file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
