"""The zip to attach to a bug report: the logs, the versions, the system, cuprum.toml and, only when asked, the board.

Everything but the board is redacted (log.redact)."""
import io
import platform
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from importlib import metadata
from pathlib import Path

from . import log
from .config import read_path
from .files import write_atomic
from .project import SNAPSHOT
from .version import version_line

LOG_SESSIONS = 5
ISSUES = "https://github.com/santiagofr1/Cuprum/issues"
BOARD_WARNING = "board.cuprum holds your design: the whole board and its netlist. Attach it only if you can publish it."
REVIEW = "Look through the files before you attach them: names of nets, parts and files of the project can appear in them."


def file_name():
    return time.strftime("cuprum-bug-report-%Y%m%d-%H%M%S.zip")


def _program(name, argument, find):
    """The line of `name argument` that tells the version."""
    if not shutil.which(name):
        return "not found"
    try:
        p = subprocess.run([name, argument], capture_output=True, text=True, timeout=30, errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return f"did not answer ({type(e).__name__})"
    return next((line.strip(" *") for line in p.stdout.splitlines() if re.search(find, line)), "unknown")


def versions():
    packages = {d.metadata["Name"]: d.version for d in metadata.distributions() if d.metadata["Name"]}
    return "\n".join([version_line(), f"Python {platform.python_version()}",
                      f"KiCad (kicad-cli): {_program('kicad-cli', 'version', r'^[0-9]')}",
                      f"ngspice: {_program('ngspice', '--version', r'ngspice-')}", "", "Python packages:",
                      *(f"  {name} {packages[name]}" for name in sorted(packages, key=str.lower))]) + "\n"


def system():
    """Without the name of the computer."""
    lines = [f"{platform.system()} {platform.release()} {platform.machine()}"]
    try:
        lines.append(platform.freedesktop_os_release().get("PRETTY_NAME", ""))
    except OSError:
        pass
    return "\n".join(x for x in lines if x) + "\n"


def write(path, project=None, snapshot=None):
    """Write the zip to `path` and return the names of what is in it. `snapshot(file)` saves the board: only then is the
    design included."""
    entries = {"versions.txt": log.redact(versions()), "system.txt": log.redact(system())}
    for files in log.sessions()[-LOG_SESSIONS:]:
        for f in files:
            try:
                entries[f"logs/{f.name}"] = log.redact(f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    if project is not None:
        log.private(project.dir)
        toml = read_path(project)
        if toml.is_file():
            entries["cuprum.toml"] = log.redact(toml.read_text(encoding="utf-8", errors="replace"))
    if snapshot:
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / f"board{SNAPSHOT}"
            snapshot(file)
            entries[file.name] = file.read_bytes()
    about = ["Cuprum bug report.", "", *entries, ""] + ([BOARD_WARNING] if snapshot else ["The board is not included."])
    entries = {"README.txt": "\n".join(about + [REVIEW, f"Attach it to an issue: {ISSUES}", ""]), **entries}
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in entries.items():
            z.writestr(name, content)
    write_atomic(path, data.getvalue())
    return list(entries)
