"""The results folder: what a run leaves, what can be asked about it, accepted findings and how many runs are kept."""
import io
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
import pytest

from boards_common import copy_into, load_env, put_run
from cuprum import results
from cuprum.checks.history import compare
from cuprum.checks.maps import MAX_SIDE, npz
from cuprum.project import find_project
from cuprum.runner import run_all
from mini_board import write_mini
from test_phase3 import TOML

CHECKS = ["current.density", "thermal.map", "voltage.clearance", "assembly.testpoints", "switching.hotloop"]


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    project, inp, ctx = load_env(copy_into(tmp_path_factory.mktemp("results"), "Load", TOML))
    return project, run_all(project, inp, selected=CHECKS), ctx


def finding(message, severity="warning", **where):
    return {"severity": severity, "message": message, "where": where, "provenance": [], "data": {}}


def row(check="a.b", status="warn", findings=(), **kw):
    return {"id": check, "group": "A", "title": "T", "needs": [], "status": status, "summary": "s", "elapsed_s": 1.0, "took_s": 1.0,
            "findings": list(findings), "overlays": [], "data": {}} | kw


def run_of(*rows):
    return {"project": "Mini", "started": "2026-01-01T00:00:00", "elapsed_s": 1.0, "counts": {}, "checks": list(rows)}


# ---------------------------------------------------------------- what a run leaves
def test_a_run_is_a_folder_and_reads_back_whole(ran):
    project, res, ctx = ran
    home = results.results_dir(project)
    folder = home / res["id"]
    assert (home / "latest").read_text().strip() == res["id"] and results.runs(project) == [res["id"]]
    assert {p.name for p in folder.iterdir()} == {"summary.json", "findings.json", "maps", "report.html"}
    assert results.read(project) == res == results.read(project, res["id"]) and json.loads(results.latest(project)) == res
    summary = results.summary(project)
    by_id = {r["id"]: r for r in summary["checks"]}
    assert all("findings" not in r for r in summary["checks"]) and (folder / "summary.json").stat().st_size < 400_000
    for r in res["checks"]:
        assert sum(by_id[r["id"]]["n_findings"].values()) == len(r["findings"])
    # the values behind a map, at the size of its picture
    o = next(o for o in by_id["current.density"]["overlays"])
    from PIL import Image
    with np.load(folder / "maps" / f"{o['file']}.npz") as z, Image.open(folder / "maps" / f"{o['file']}.png") as png:
        assert z["values"].shape == png.size[::-1] and z["values"].dtype == np.float32
        assert (np.isfinite(z["values"]) == (np.asarray(png)[..., 3] > 0)).all() and z["bbox"].tolist() == o["bbox"]


def test_values_keep_four_figures_and_shrink_like_the_picture():
    rng = np.random.default_rng(1)
    v = rng.uniform(1e-6, 1e6, (40, MAX_SIDE * 2))
    with np.load(io.BytesIO(npz(v, v > 5e5, [0, 0, 1, 1]))) as z:
        got = z["values"]
    assert got.shape == (20, MAX_SIDE) and np.isnan(got).any()
    ok = np.isfinite(got)
    assert min(np.abs(v / x - 1).min() for x in got[ok][:50]) < 2e-4


def test_queries(ran):
    project, res, _ctx = ran
    every = [f for r in res["checks"] for f in r["findings"]]
    assert results.findings(project)["total"] == len(every)
    page = results.findings(project, offset=1, limit=2)
    assert page["total"] == len(every) and [f["id"] for f in page["findings"]] == [f["id"] for f in every[1:3]]
    some = results.findings(project, check="voltage.clearance", severity="info")
    assert some["total"] and all(f["check"] == "voltage.clearance" and f["severity"] == "info" for f in some["findings"])
    net = results.findings(project, net="/SP1")["findings"]
    assert net and all(f["where"].get("net") == "/SP1" or "/SP1" in f["data"].get("nets", []) for f in net)
    with pytest.raises(results.NoResults):
        results.read(project, "20200101-000000-000")
    for bad in ("../x", "..", "", "/etc"):
        with pytest.raises(results.NoResults):
            results.summary(project, bad)


def test_api(ran):
    from cuprum.api.http import make_server
    from cuprum.session import Session
    project, res, _ctx = ran
    store = Session.open(project)
    srv = make_server(store, 8930)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    get = lambda path: urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/results{path}")
    try:
        runs = json.load(get(""))
        assert [r["id"] for r in runs] == [res["id"]] and "checks" not in runs[0]
        assert json.load(get("/latest")) == json.load(get("/" + res["id"])) == res
        assert json.load(get("/latest/summary")) == results.summary(project)
        assert json.load(get("/latest/findings?severity=info&limit=1")) == results.findings(project, limit=1, severity="info")
        o = next(r for r in res["checks"] if r["id"] == "current.density")["overlays"][0]
        png = get("/latest/maps/" + urllib.parse.quote(o["id"], safe=""))
        assert png.headers["Content-Type"] == "image/png" and png.read().startswith(b"\x89PNG")
        for path, status in (("/20200101-000000-000", 404), ("/latest/maps/none", 404), ("/..%2f..%2fx/summary", 404), ("/latest/findings?limit=x", 400)):
            with pytest.raises(urllib.error.HTTPError) as e:
                get(path)
            assert e.value.code == status, path
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_write_that_fails_leaves_nothing(tmp_path, monkeypatch):
    project = find_project(write_mini(tmp_path / "Mini"))
    put_run(project, run_of(row()))
    real = results.write_atomic

    def full(path, data):
        if path.name == "summary.json":
            raise OSError("no space left")
        real(path, data)
    monkeypatch.setattr(results, "write_atomic", full)
    with pytest.raises(OSError):
        put_run(project, run_of(row()), "20260102-000000-000")
    assert sorted(p.name for p in results.results_dir(project).iterdir()) == ["20260101-000000-000", "latest"]


# ---------------------------------------------------------------- ids
def test_ids_say_the_same_in_every_run():
    ids = lambda *fs: [f["id"] for f in results.with_ids("a.b", list(fs))]
    first = ids(finding("R1 is 1.5 mm away", x=10.4, y=2, refs=["R1"]), finding("R2 is 1.5 mm away", x=10.4, y=2, refs=["R2"]))
    again = ids(finding("R2 is 1.7 mm away", x=10.1, y=2.2, refs=["R2"]), finding("R1 is 1 mm away", x=10.4, y=2, refs=["R1"]))
    assert first == again[::-1] and len(set(first)) == 2                              # neither the numbers nor the order count
    assert ids(finding("x"), finding("x"), finding("x")) == [ids(finding("x"))[0] + s for s in ("", "-2", "-3")]
    assert ids(finding("x")) != [f["id"] for f in results.with_ids("a.c", [finding("x")])]


# ---------------------------------------------------------------- accepted findings
def test_accepting_by_id():
    def make(status, *fs):
        r = row(status=status, findings=results.with_ids("a.b", list(fs)))
        return r, [f["id"] for f in r["findings"]]
    r, (bad, low) = make("fail", finding("bad", "error"), finding("low"))
    results.accept(r, [{"id": bad, "reason": "seen on the bench"}])
    assert r["status"] == "warn" and r["summary"] == "s (1 accepted)"
    assert r["findings"][0]["severity"] == "info" and r["findings"][0]["message"] == "accepted (seen on the bench): bad" and r["findings"][0]["id"] == bad
    results.accept(r, [{"id": low, "reason": "fine"}])
    assert r["status"] == "pass"
    r, (bad, _info) = make("fail", finding("bad", "error"), finding("... and 3 more", "info"))
    results.accept(r, [{"id": bad, "reason": "x"}])
    assert r["status"] == "fail"                                                     # there are errors that are not in the list
    r, (low,) = make("fail", finding("low"))
    results.accept(r, [{"id": low, "reason": "x"}])
    assert r["status"] == "fail"                                                     # it fails for something its findings do not say
    r, (bad,) = make("fail", finding("bad", "error"))
    results.accept(r, [{"id": bad}, {"rule": "GP-001", "reason": "x"}])
    assert r["status"] == "fail" and r["findings"][0]["severity"] == "error"         # no reason, not accepted


def test_accepted_in_a_run(ran, tmp_path):
    project, res, _ctx = ran
    r = next(r for r in res["checks"] if r["status"] == "warn" and r["id"] in CHECKS)
    ids = [f["id"] for f in r["findings"] if f["severity"] == "warning"]
    folder = copy_into(tmp_path, "Load", TOML + "".join(f'\n[[accept]]\nid = "{i}"\nreason = "known"\n' for i in ids))
    other, inp, _ = load_env(folder)
    first = run_all(other, inp, selected=[r["id"]])
    got = next(x for x in first["checks"] if x["id"] == r["id"])
    assert got["status"] == "pass" and got["summary"].endswith(f"({len(ids)} accepted)") and [f["id"] for f in got["findings"]] == [f["id"] for f in r["findings"]]


def test_an_accepted_finding_is_not_a_fixed_one():
    before = row(findings=[finding("a"), finding("b")])
    after = row(findings=results.with_ids("a.b", [finding("a"), finding("c")]))
    results.accept(after, [{"id": after["findings"][0]["id"], "reason": "ok"}])
    new, still, fixed = compare([after], [before])
    assert [f["message"] for _r, f in new] == ["c"] and not still and [f["message"] for _r, f in fixed] == ["b"]


# ---------------------------------------------------------------- retention and the files of 0.1
def test_retention_keeps_what_history_needs(tmp_path):
    project = find_project(write_mini(tmp_path / "Mini"))
    home = results.results_dir(project)
    ids = [f"202601{d:02d}-000000-000" for d in range(1, 9)]
    put_run(project, run_of(row("a.b"), row("c.d")), ids[0])
    (home / f"{ids[1]}.json").write_text(json.dumps(dict(run_of(row("a.b", "pass")), id=ids[1])))
    for i in ids[2:]:
        put_run(project, run_of(row("a.b"), row("c.d", "notrun")), i)
    (home / ".writing-old").mkdir()
    import os
    os.utime(home / ".writing-old", (1, 1))
    (home / ".writing-now").mkdir()
    results.prune(project, 3, ["a.b", "c.d"])
    assert results.runs(project) == [*ids[:-4:-1], ids[0]]                           # the oldest is the last one with c.d
    assert {p.name for p in home.iterdir()} == {*ids[-3:], ids[0], "latest", ".writing-now"}


def test_files_of_version_0_1(tmp_path):
    project = find_project(write_mini(tmp_path / "Mini"))
    home = results.results_dir(project)
    home.mkdir()
    o = {"id": "m:0", "title": "M", "kind": "image", "layer": "F.Cu", "case": "", "png_base64": "iVBORw==", "bbox": [0, 0, 1, 1], "colorbar": None}
    old = dict(run_of(row(findings=[finding("x", net="N"), finding("y", "info")], overlays=[o])), id="20251101-101010-001")
    for name in (old["id"], "latest"):
        (home / f"{name}.json").write_text(json.dumps(old))
    (home / "report.html").write_text("old")
    assert results.runs(project) == [old["id"]] and results.read(project) == old
    assert results.summary(project)["checks"][0]["n_findings"] == {"warning": 1, "info": 1}
    assert results.findings(project, net="N")["total"] == 1 and results.map_png(project, "latest", "m:0") == b"\x89PNG"
    put_run(project, run_of(row()))
    assert {p.name for p in home.iterdir()} == {f"{old['id']}.json", "20260101-000000-000", "latest"}
