"""#15: the temporary copy kicad-cli runs on, stable messages, and ERC findings shown on the board (headless browser, real clicks)."""
import collections
import json
import shutil
import subprocess
import threading
import time

import pytest

from phase5_common import BOARDS, SHOTS, need_boards

from cuprum.checks import all_checks, integrity
from cuprum.project import Project, find_project

SKIP = shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "*.kicad_prl", "cuprum.toml", "cuprum-results")
need_cli = pytest.mark.skipif(not shutil.which("kicad-cli"), reason="kicad-cli not found")


def test_copy_repoints_what_leaves_the_project(tmp_path):
    folder = tmp_path / "my boards" / "Proj"
    (folder / "sub").mkdir(parents=True)
    table = "(sym_lib_table\n" + "".join(f'  (lib (name "{i}")(uri "{u}"))\n' for i, u in enumerate((
        "${KIPRJMOD}/../Libreria/A.kicad_sym", "$(KIPRJMOD)/sub/../../B.kicad_sym", "${KIPRJMOD}/lib/C.kicad_sym",
        "${KIPRJMOD}/sub/../D.kicad_sym", "${KICAD10_SYMBOL_DIR}/Device.kicad_sym", "/abs/E.kicad_sym", "../F.kicad_sym"))) + ")\n"
    (folder / "sym-lib-table").write_text(table)
    (folder / "fp-lib-table").write_text('(fp_lib_table (lib (name "x")(uri "${KIPRJMOD}/../Libreria/X.pretty")))\n')
    sheet = '(property "Sheetfile" "{}")\n'
    (folder / "Proj.kicad_sch").write_text(sheet.format("../Shared/top.kicad_sch") + sheet.format("sub/in.kicad_sch"))
    (folder / "sub" / "in.kicad_sch").write_text(sheet.format("../sibling.kicad_sch") + sheet.format("../../out.kicad_sch"))
    project = Project(folder, "Proj", None, folder / "Proj.kicad_pcb", folder / "Proj.kicad_sch")
    dst = integrity._copy(project, tmp_path / "tmp")
    up = folder.parent
    text = (dst / "sym-lib-table").read_text()
    assert f'(uri "{up}/Libreria/A.kicad_sym")' in text and f'(uri "{up}/B.kicad_sym")' in text
    for kept in ("${KIPRJMOD}/lib/C.kicad_sym", "${KIPRJMOD}/sub/../D.kicad_sym", "${KICAD10_SYMBOL_DIR}/Device.kicad_sym",
                 "/abs/E.kicad_sym", "../F.kicad_sym"):
        assert f'(uri "{kept}")' in text
    assert f'(uri "{up}/Libreria/X.pretty")' in (dst / "fp-lib-table").read_text()
    assert (dst / "Proj.kicad_sch").read_text() == sheet.format(f"{up}/Shared/top.kicad_sch") + sheet.format("sub/in.kicad_sch")
    assert (dst / "sub" / "in.kicad_sch").read_text() == sheet.format("../sibling.kicad_sch") + sheet.format(f"{up}/out.kicad_sch")
    assert (folder / "sym-lib-table").read_text() == table                                   # the original is not touched
    assert integrity.project_relative({"a": [f"at '{dst}/../Libreria/A' in {dst.parent}/B", 3]}, dst) == \
        {"a": ["at '${KIPRJMOD}/../Libreria/A' in ${KIPRJMOD}/../B", 3]}


def potencia(root):
    """Potencia with the library folder beside it, as in its repository."""
    shutil.copytree(BOARDS / "Potencia", root / "Potencia", ignore=SKIP)
    shutil.copytree(BOARDS / "Libreria", root / "Libreria")
    return root / "Potencia"


def load(folder):
    from cuprum.server import BoardStore
    store = BoardStore(find_project(folder))
    store.load()
    return store


def context(store):
    from cuprum.runner import make_context
    return make_context(store.project, store.state.run_input())


def run(ctx, cid):
    return next(c for c in all_checks() if c.id == cid).run(ctx)


def direct(folder, tmp, kind):
    """{type: count} of kicad-cli run by hand on a copy of the project and its neighbours."""
    shutil.copytree(folder.parent, tmp)
    out = tmp / "report.json"
    cmd = ["kicad-cli", "sch", "erc", "--severity-all", "--format", "json", "-o", str(out), str(tmp / folder.name / "Potencia.kicad_sch")] \
        if kind == "erc" else ["kicad-cli", "pcb", "drc", "--severity-all", "--refill-zones", "--schematic-parity", "--format", "json",
                               "-o", str(out), str(tmp / folder.name / "Potencia.kicad_pcb")]
    subprocess.run(cmd, check=True, capture_output=True, timeout=600)
    report = json.loads(out.read_text())
    found = [v for s in report.get("sheets", []) for v in s["violations"]] + \
        [v for k in ("violations", "unconnected_items", "schematic_parity") for v in report.get(k, [])]
    return collections.Counter(v["type"] for v in found if v["severity"] in ("error", "warning"))


@pytest.fixture(scope="module")
def pot(tmp_path_factory):
    folder = potencia(tmp_path_factory.mktemp("erc"))
    return folder, load(folder)


def by_type(res):
    """Violations per type behind the findings of a check: a repeated message is one finding that says how many times."""
    out = collections.Counter()
    for f in res.findings:
        out[f.data["type"]] += f.data.get("times", 1)
    return out


@need_boards
@need_cli
@pytest.mark.parametrize("kind", ["erc", "drc"])
def test_same_findings_as_kicad_cli(pot, tmp_path, kind):
    folder, store = pot
    before = {p: p.read_bytes() for p in folder.parent.rglob("*") if p.is_file()}
    res = run(context(store), f"integrity.{kind}")
    mine = by_type(res)
    print(f"\n{kind}: {res.summary}")
    assert mine == direct(folder, tmp_path / "direct", kind)
    assert not mine["footprint_link_issues"] and not mine["lib_symbol_issues"] and not mine["lib_footprint_issues"]
    assert all(p.read_bytes() == data for p, data in before.items())
    if kind == "erc":
        wheres = {f.message: f.where for f in res.findings}
        assert any(w.get("refs") == ["U7"] and "x" not in w for w in wheres.values())
        names = next(w for m, w in wheres.items() if m.startswith("Both GND and SN1"))
        assert names["net"] == "GND" and "refs" not in names                     # the power symbol has no footprint


@need_boards
@need_cli
def test_sheet_outside_the_project_folder(tmp_path):
    folder = potencia(tmp_path / "boards")
    (folder.parent / "Shared").mkdir()
    shutil.move(folder / "Cable.kicad_sch", folder.parent / "Shared" / "Cable.kicad_sch")
    root = folder / "Potencia.kicad_sch"
    root.write_text(root.read_text().replace('"Sheetfile" "Cable.kicad_sch"', '"Sheetfile" "../Shared/Cable.kicad_sch"'))
    res = run(context(load(folder)), "integrity.erc")
    assert by_type(res) == direct(folder, tmp_path / "direct", "erc")


@need_boards
@need_cli
def test_two_runs_keep_the_same_messages(tmp_path):
    from cuprum.runner import run_all
    folder = potencia(tmp_path)
    table = folder / "sym-lib-table"
    table.write_text(table.read_text().replace("${KIPRJMOD}/../Libreria/", "${KIPRJMOD}/nolib/"))     # missing, inside the project
    store = load(folder)
    first = run_all(store.project, store.state.run_input(), selected=["integrity.erc"])
    time.sleep(1.1)                                                              # runs are named by the second
    second = run_all(store.project, store.state.run_input(), selected=["integrity.erc"])
    messages = [f["message"] for f in next(r for r in second["checks"] if r["id"] == "integrity.erc")["findings"]]
    assert any("'${KIPRJMOD}/nolib/CargaElectronica.kicad_sym'" in m for m in messages) and not any("/tmp/tmp" in m for m in messages)
    assert first["id"] != second["id"]
    hist = next(r for r in second["checks"] if r["id"] == "history.changes")
    assert (hist["data"]["new"], hist["data"]["fixed_count"]) == (0, 0) and hist["data"]["still"] == len(messages)


# ---------------------------------------------------------------- the findings on the board (headless browser)
sync_api = pytest.importorskip("playwright.sync_api")

MADE = [{"severity": "warning", "message": "made up: only on the schematic", "where": {"sheet": "/"}, "provenance": []},
        {"severity": "warning", "message": "made up: two parts", "where": {"refs": ["Q1", "Q2", "NOPE"]}, "provenance": []},
        {"severity": "info", "message": "made up: nowhere", "where": {}, "provenance": []}]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from cuprum import report
    from cuprum.runner import latest, run_all
    from cuprum.server import make_server
    folder = potencia(tmp_path_factory.mktemp("erc_ui"))
    store = load(folder)
    results = run_all(store.project, store.state.run_input(), selected=["integrity.erc"])
    next(r for r in results["checks"] if r["id"] == "integrity.erc")["findings"] += MADE
    text = json.dumps(results, default=float)
    (folder / "cuprum-results" / "latest.json").write_text(text)
    store.state.results = latest(store.project)
    page = folder.parent / "report.html"
    page.write_text(report.build("Potencia", json.loads(text), json.loads(store.json_bytes), context(store).merged), encoding="utf-8")
    srv = make_server(store, 8910)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", page.as_uri()
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = pw.chromium.launch(headless=True)
        yield b
        b.close()


def open_page(browser, url):
    pg = browser.new_page(viewport={"width": 1500, "height": 900})
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    pg.goto(url)
    return pg


def shown(page):
    """(outlined refs, selected net, number of marks, are all outlines inside the view?)"""
    return page.evaluate("""() => {
      const svg = document.querySelector('#viewer svg'), box = svg.getBoundingClientRect();
      const rects = [...svg.querySelectorAll('.fp-hl-rect')];
      const inside = rects.every((r) => { const b = r.getBoundingClientRect();
        return b.left >= box.left && b.right <= box.right && b.top >= box.top && b.bottom <= box.bottom; });
      const hl = svg.querySelectorAll('.hl path').length;
      return { refs: rects.map((r) => r.dataset.ref).sort(), net: svg.classList.contains('sel-active') && hl > 0,
               marks: svg.querySelectorAll('[data-mark]').length, inside };
    }""")


def clear_by_clicking_away(page):
    page.locator("#viewer .view-tools button").click()                       # Fit, then the corner below the board
    box = page.locator("#viewer svg").bounding_box()
    page.mouse.click(box["x"] + 4, box["y"] + box["height"] - 4)


def exercise(page, rows, shot):
    """Real clicks on the findings of `rows` (a locator of them), in the app or in the report."""
    row = lambda text: rows.filter(has_text=text).first
    row("Symbol U7 [LM393]").click()
    assert shown(page) == {"refs": ["U7"], "net": False, "marks": 0, "inside": True}
    page.screenshot(path=str(SHOTS / shot))
    row("Both GND and SN1").click()
    assert shown(page) == {"refs": [], "net": True, "marks": 0, "inside": True}
    row("made up: two parts").click()
    assert shown(page) == {"refs": ["Q1", "Q2"], "net": False, "marks": 0, "inside": True}
    page.keyboard.press("Escape")
    assert shown(page)["refs"] == []
    row("Symbol D6").click()
    assert shown(page)["refs"] == ["D6"]
    clear_by_clicking_away(page)
    assert shown(page)["refs"] == []
    only = row("made up: only on the schematic")
    assert only.locator(".tag.sch-only").inner_text() == "schematic only"
    assert rows.locator(".tag.sch-only").count() == 1                            # not on findings that can be shown, nor off the schematic
    for before in ("Symbol U7 [LM393]", "Both GND and SN1"):
        row(before).click()
        only.click()
        assert shown(page) == {"refs": [], "net": False, "marks": 0, "inside": True}
    assert not page.errors, page.errors


@need_boards
@need_cli
def test_erc_findings_in_the_app(browser, app):
    page = open_page(browser, app[0])
    page.wait_for_function("window.cuprum && window.cuprum.viewer.board && window.cuprum.form.config", timeout=90000)
    page.locator("#tabs button", has_text="Run").click()
    page.click("#view-nav button[data-view='Integrity']")
    page.wait_for_selector("#findings .finding")
    exercise(page, page.locator("#findings .finding"), "cuprum_erc_finding.png")
    page.close()


@need_boards
@need_cli
def test_erc_findings_in_the_report(browser, app):
    page = open_page(browser, app[1])
    page.locator("[id='check-integrity.erc'] > summary").click()
    exercise(page, page.locator("[id='check-integrity.erc'] .finding"), "cuprum_erc_finding_report.png")
    page.close()
