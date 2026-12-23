"""The self-contained HTML report of a run (#10): the built page of frontend/src/report.html (script, styles and fonts
inside) with the data of the run in it. It works from file:// and loads nothing."""
import html
import json
from datetime import datetime
from pathlib import Path

from . import __version__
from .engine import keys
from .engine.store import MISS
from .report_static import static_maps
from .version import git_commit

DIST = Path(__file__).parent / "web" / "dist"
TEMPLATE = DIST / "report.html"
LICENSES = DIST / "THIRD-PARTY-LICENSES.txt"  # of the libraries and fonts the page carries: their terms ask for it
# a report older than one of these was made by an older Cuprum
SOURCES = [Path(__file__), Path(__file__).parent / "report_static.py", TEMPLATE, LICENSES]
MARKER = "<!--cuprum-data-->"


def _json(obj):
    """JSON that is safe inside a <script> block: no "<", so no closing tag and no comment can start in it."""
    return json.dumps(obj, separators=(",", ":"), default=str).replace("<", "\\u003c")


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
    """HTML text of the report: `results` as written to results.json, `board` = geometry.board_to_json(), `config` the merged inputs."""
    meta = {"project": project_name, "generated": datetime.now().strftime("%Y-%m-%d %H:%M"), "commit": commit or git_commit(),
            "version": __version__, "static": _static(board, results, store)}
    data = "\n".join(f'<script type="application/json" id="{name}-data">{_json(obj)}</script>'
                     for name, obj in (("board", board), ("results", results), ("config", config), ("meta", meta)))
    notices = LICENSES.read_text(encoding="utf-8").replace("</", "<\\/")
    page = TEMPLATE.read_text(encoding="utf-8")
    page = page.replace("<title>Cuprum report</title>", f"<title>Cuprum report · {html.escape(project_name)}</title>", 1)
    # the marker is after the script of the page, which holds no copy of it
    return page.replace(MARKER, f'{data}\n<script type="text/plain" id="licenses">\n{notices}</script>', 1)


class NoBrowser(RuntimeError):
    """A PDF needs Playwright and a browser."""


def write_pdf(text, path):
    """Print the report `text` to the PDF `path` with headless Chrome or Playwright's Chromium."""
    how = "pip install playwright && playwright install chromium, or open the report and print it from a browser"
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise NoBrowser(f"a PDF needs Playwright: {how}") from None
    with sync_playwright() as pw:
        try:
            try:
                browser = pw.chromium.launch(channel="chrome")
            except Error:
                browser = pw.chromium.launch()
        except Error as e:
            raise NoBrowser(f"Playwright could not start a browser ({str(e).splitlines()[0]}): {how}") from None
        try:
            page = browser.new_page()
            page.set_content(text, wait_until="load")
            page.wait_for_selector("#r-main")
            page.pdf(path=str(path), format="A4", print_background=True,
                     margin={"top": "10mm", "bottom": "10mm", "left": "10mm", "right": "10mm"})
        finally:
            browser.close()
