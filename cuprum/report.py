"""Self-contained HTML report: the viewer drawing code, the board and the results inline, no external requests."""
import json
import re
from datetime import datetime
from pathlib import Path

from . import __version__
from .config import results_dir
from .engine import keys
from .engine.store import MISS
from .files import write_atomic
from .report_static import static_maps
from .version import git_commit

WEB = Path(__file__).parent / "web"
REPORT_NAME = "report.html"
SOURCES = [Path(__file__), Path(__file__).parent / "report_static.py",       # what the page is built from
           *(WEB / n for n in ("report.js", "report.css", "app.css", "viewer.js", "viewer_panel.js", "groups.js"))]


def viewer_script():
    """viewer.js, viewer_panel.js and groups.js as plain script: imports removed, each file in its own function scope."""
    groups = re.sub(r"^export ", "", (WEB / "groups.js").read_text(), flags=re.M)
    panel = re.sub(r"^export ", "", (WEB / "viewer_panel.js").read_text(), flags=re.M)
    viewer = re.sub(r"^import .*\n", "", (WEB / "viewer.js").read_text(), flags=re.M)
    viewer = re.sub(r"^export ", "", viewer, flags=re.M)
    viewer = viewer.replace('"http://www.w3.org/2000/svg"', '"http:" + "//www.w3.org/2000/svg"')  # SVG namespace, not a request
    return (f"const {{ buildPanel }} = (() => {{\n{panel}\nreturn {{ buildPanel }};\n}})();\n"
            f"const {{ Viewer }} = (() => {{\n{viewer}\nreturn {{ Viewer, layerColor }};\n}})();\n"
            f"const {{ balanceTable, groupSummary, thermalTable }} = (() => {{\n{groups}\nreturn {{ balanceTable, groupSummary, thermalTable }};\n}})();\n")


def _json(obj):
    return json.dumps(obj, separators=(",", ":"), default=str).replace("</", "<\\/").replace("://", ":\\/\\/")


def stale(path, results_path):
    """True when the report at `path` is missing or older than its results or the code it is built from."""
    if not path.exists():
        return True
    return path.stat().st_mtime < max(p.stat().st_mtime for p in [results_path, *SOURCES])


def _static(board, results, store):
    """static_maps, kept while the board and the maps stay the same."""
    if store is None:
        return static_maps(board, results)
    key = keys.fingerprint("static maps", keys.code_version(), board, [r["overlays"] for r in results["checks"]])
    found = store.get(key)
    if found is MISS:
        found = static_maps(board, results)
        store.put(key, found)
    return found


def build(project_name, results, board, config, commit=None, store=None):
    """The report as one HTML string. `board` is the board JSON dict, `results` the results dict, `config` the merged config."""
    meta = {"project": project_name, "generated": datetime.now().strftime("%Y-%m-%d %H:%M"), "commit": commit or git_commit(), "version": __version__,
            "static": _static(board, results, store)}
    css = (WEB / "app.css").read_text() + "\n" + (WEB / "report.css").read_text()
    data = "".join(f'<script type="application/json" id="{i}-data">{_json(o)}</script>\n'
                   for i, o in (("board", board), ("results", results), ("config", config), ("meta", meta)))
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Cuprum report · {project_name}</title>\n<style>\n{css}\n</style></head>\n"
            f'<body class="report"><div id="report"></div>\n{data}'
            f"<script>\n{viewer_script()}\n{(WEB / 'report.js').read_text()}\n</script></body></html>\n")


def write(project, results, board, config, store=None):
    """Write report.html in the results folder and return its path."""
    path = results_dir(project) / REPORT_NAME
    text = build(project.name, results, board, config, store=store)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, text)
    return path
