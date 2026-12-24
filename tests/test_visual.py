"""Screens of the interface and of the report compared with the committed pictures in tests/visual.

The pictures hold only in the docker test image (its fonts and browser draw them), so the module is skipped elsewhere.
To write them again after a change that is meant to be seen (see CONTRIBUTING.md):

    docker compose run --rm --build -e CUPRUM_UPDATE_VISUAL=1 -v "$PWD/tests/visual:/opt/cuprum/tests/visual" test tests/test_visual.py

On failure the picture of now and one with the differences in red are left in visual-diff/ (CUPRUM_VISUAL_DIFF).
"""
import copy
import json
import os
import shutil
import threading
from pathlib import Path

import pytest

if os.environ.get("CUPRUM_TEST_IMAGE") != "1":
    pytest.skip("the reference pictures hold only in the docker test image", allow_module_level=True)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from playwright import sync_api  # noqa: E402

from boards_common import put_run  # noqa: E402
from phase5_common import TOML5, copy_load  # noqa: E402
from cuprum import report  # noqa: E402
from cuprum.api.http import make_server  # noqa: E402
from cuprum.config import merged  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.runner import run_all  # noqa: E402
from cuprum.session import Session  # noqa: E402
from server_common import login  # noqa: E402
from ui_new_common import group, ready, step, tab  # noqa: E402

REFERENCES = Path(__file__).parent / "visual"
DIFFS = Path(os.environ.get("CUPRUM_VISUAL_DIFF", "visual-diff")).resolve()
UPDATE = os.environ.get("CUPRUM_UPDATE_VISUAL") == "1"
CHANNEL = 24          # a pixel differs when a channel is further than this from the reference
FRACTION = 0.0002     # of the pixels that may differ (270 of a 1500 x 900 screen)
HOME = Path("/tmp/cuprum-visual-home")        # fixed: the picker shows it
CHECKS = ["current.density", "voltage.drop", "voltage.clearance", "assembly.fiducials", "assembly.testpoints"]
WIDE, NARROW = {"width": 1500, "height": 900}, {"width": 420, "height": 900}


def _fixed(results, started):
    """The results of a run without what changes from one run to the next."""
    out = copy.deepcopy(results)
    out.update(started=started, elapsed_s=5)
    for row in out["checks"]:
        row["elapsed_s"] = 1.0
        row.pop("took_s", None)
    return out


@pytest.fixture(scope="module")
def app():
    """Load with two stored runs, the older one with a finding the newer one no longer has and the other way round."""
    shutil.rmtree(HOME, ignore_errors=True)
    folder = HOME / "Load"
    copy_load(folder, TOML5)
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(HOME))
    project = find_project(folder)
    store = Session.open(project)
    results = run_all(project, store.state.run_input(), selected=CHECKS)
    shutil.rmtree(folder / "cuprum-results")
    before, after = _fixed(results, "2026-01-01T12:00:00"), _fixed(results, "2026-01-02T12:00:00")
    with_findings = [i for i, row in enumerate(results["checks"]) if len(row["findings"]) > 1]
    before["checks"][with_findings[0]]["findings"].pop(0)
    after["checks"][with_findings[0]]["findings"].pop()
    put_run(project, before, "20260101-120000-000")
    put_run(project, after, "20260102-120000-000")
    store = Session.open(project)
    servers = [make_server(store, 8994), make_server(Session(), 8995)]
    for srv in servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield [f"http://127.0.0.1:{srv.server_address[1]}" for srv in servers], store, after
    for srv in servers:
        srv.shutdown()
        srv.server_close()
    mp.undo()
    shutil.rmtree(HOME, ignore_errors=True)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport=WIDE, reduced_motion="reduce", color_scheme="dark", timezone_id="UTC",
                                  locale="en-US", device_scale_factor=1)
    pg = context.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    yield pg
    context.close()
    assert not pg.errors, pg.errors


def open_app(page, base):
    page.goto(login(base))
    ready(page)


def check(page, name, mask=("#version",)):
    """The screen as it is now against tests/visual/<name>.png."""
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready.then(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))")
    page.mouse.move(0, 0)
    page.wait_for_timeout(400)
    DIFFS.mkdir(parents=True, exist_ok=True)
    actual = DIFFS / f"{name}.actual.png"
    page.screenshot(path=str(actual), animations="disabled", caret="hide", mask=[page.locator(s) for s in mask])
    reference = REFERENCES / f"{name}.png"
    if UPDATE:
        REFERENCES.mkdir(exist_ok=True)
        shutil.move(actual, reference)
        return
    assert reference.exists(), f"no reference picture {reference.name}: see the top of {Path(__file__).name}"
    with Image.open(reference) as a, Image.open(actual) as b:
        want, got = np.asarray(a.convert("RGB"), dtype=np.int16), np.asarray(b.convert("RGB"), dtype=np.int16)
    assert want.shape == got.shape, f"{name}: {got.shape[1]}x{got.shape[0]}, the reference is {want.shape[1]}x{want.shape[0]}"
    differs = np.abs(want - got).max(axis=2) > CHANNEL
    if differs.mean() <= FRACTION:
        actual.unlink()
        return
    marked = (got // 3).astype(np.uint8)
    marked[differs] = (255, 0, 0)
    Image.fromarray(marked).save(DIFFS / f"{name}.diff.png")
    pytest.fail(f"{name}: {int(differs.sum())} pixels differ from tests/visual/{name}.png; see {DIFFS}")


def test_picker(page, app):
    page.goto(login(app[0][1]))
    page.wait_for_selector("#pk-browse .row")
    check(page, "picker")


def test_setup_power_tree(page, app):
    open_app(page, app[0][0])
    page.wait_for_selector("#add-source")
    check(page, "setup_tree")


def test_setup_parts(page, app):
    open_app(page, app[0][0])
    tab(page, "Parts")
    page.wait_for_function("[...document.querySelectorAll('td.temp')].length > 0")
    check(page, "setup_parts")


def test_review(page, app):
    open_app(page, app[0][0])
    group(page, "Current")
    page.wait_for_selector("#viewer [data-overlay='results'] image")
    check(page, "review")
    page.locator(".review-list .finding").first.evaluate("""e => {      // only the list scrolls, not the page
        let box = e.parentElement;
        while (box.scrollHeight <= box.clientHeight || getComputedStyle(box).overflowY === "visible") box = box.parentElement;
        box.scrollTop += e.getBoundingClientRect().top - box.getBoundingClientRect().top;
    }""")
    check(page, "review_findings")


def test_split_view(page, app):
    open_app(page, app[0][0])
    group(page, "Current")
    page.click("#split-btn")
    page.wait_for_function("document.querySelectorAll(\"[data-overlay='results'] image\").length === 2")
    check(page, "split")


def test_compare(page, app):
    open_app(page, app[0][0])
    step(page, "Compare")
    page.wait_for_selector(".compare-list")
    check(page, "compare")


def test_narrow(page, app):
    page.set_viewport_size(NARROW)
    open_app(page, app[0][0])
    group(page, "Current")
    page.wait_for_selector("#viewer [data-overlay='results'] image")
    page.evaluate("window.scrollTo(0, 0); document.querySelector('.body').scrollTop = 0")
    check(page, "narrow")


def test_report(page, app, tmp_path):
    _bases, store, results = app
    path = tmp_path / "report.html"
    st = store.state
    config = merged(st.project, st.facts, st.netlist, st.inferred)
    path.write_text(report.build("Load", results, json.loads(st.json_bytes), config, commit="visual"), encoding="utf-8")
    page.goto(path.as_uri())
    page.wait_for_selector("#report .check-block")
    check(page, "report", mask=(".meta",))


def test_rules(page, tmp_path):
    """The rule files of a project, before they are trusted."""
    folder = tmp_path / "Load"
    copy_load(folder, TOML5)
    (folder / "cuprum_rules").mkdir()
    (folder / "cuprum_rules" / "power_width.py").write_text(
        '"""Power tracks are wide enough."""\nfrom cuprum import rules\n\nAPI = 1\nTITLE = "Power track width"\n\n\n'
        'def check(board):\n    return [rules.warning(f"{t.net}: {t.width:g} mm", net=t.net)\n'
        '            for t in board.tracks() if t.width < 0.5]\n')
    srv = make_server(Session.open(folder), 8996)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        open_app(page, f"http://127.0.0.1:{srv.server_address[1]}")
        page.click("#rules-btn")
        page.wait_for_selector("#rules-trust")
        check(page, "rules")
    finally:
        srv.shutdown()
        srv.server_close()
