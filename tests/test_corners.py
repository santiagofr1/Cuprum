"""The worst case of [corners]: what changes in it, what runs again and how both results are shown."""
import json

import pytest

from boards_common import save_settings, copy_into, load_env
from cuprum import corners
from cuprum.checks import Check, Finding, Result, all_checks
from cuprum.config import load_toml, toml_text
from cuprum.corners import NOMINAL, WORST, combine
from cuprum.engine.graph import plan
from cuprum.engine.store import Store
from cuprum.runner import make_context, run_all, worst_context
from test_phase3 import TOML

CORNERS = "\n[corners]\ncopper_tolerance_pct = 10\nambient_max_c = 60\ncurrent_factor = 1.5\nresistivity_factor = 1.1\n"


@pytest.fixture(scope="module")
def load(tmp_path_factory):
    folder = copy_into(tmp_path_factory.mktemp("corners"), "Load", TOML + CORNERS)
    return (folder, *load_env(folder))


def contexts(project, inp, store=None):
    ctx = make_context(project, inp, store=store)
    return ctx, worst_context(ctx, inp)


def test_drop_in_the_worst_case_by_hand(load):
    """The resistance goes with rho / thickness and the voltage with the current: every drop grows by 1.5 * 1.1 / 0.9 (the barrels by less)."""
    _folder, project, inp, _ = load
    ctx, worst = contexts(project, inp)
    assert worst.env("ambient_c") == 60 and worst.stack.copper_um == {n: pytest.approx(0.9 * t) for n, t in ctx.stack.copper_um.items()}
    case, hot = ctx.cases()[0], worst.cases()[0]
    assert hot.amps == pytest.approx(1.5 * case.amps)
    for a, b in zip(ctx.dc(case).drops, worst.dc(hot).drops):
        assert b["mv"] == pytest.approx(a["mv"] * 1.5 * 1.1 / 0.9, rel=0.03)
    assert make_context(project, inp).raw.declared.currents == ctx.raw.declared.currents               # the nominal values stay


def test_only_what_changes_runs_twice(tmp_path):
    def twice(text):
        project, inp, _ = load_env(copy_into(tmp_path / str(len(text)), "Load", TOML + text))
        ctx, worst = contexts(project, inp, Store(tmp_path / "c"))
        tasks, _kept = plan({NOMINAL: ctx, **({WORST: worst} if worst else {})}, all_checks())
        return {t.id[1] for t in tasks if t.corner == WORST}
    assert twice("") == set() == twice("\n[corners]\ncurrent_factor = 1\nambient_max_c = 10\n")       # no worse than the nominal values
    hot = twice("\n[corners]\nambient_max_c = 60\n")
    assert {"thermal.map", "thermal.junction", "current.fusing", "thermal"} <= hot and not hot & {"dc", "voltage.drop"}
    everything = twice(CORNERS)
    assert {"dc", "voltage.drop", "current.density"} <= everything
    assert not everything & {"integrity.stackup", "integrity.fab", "voltage.clearance", "assembly.testpoints"}


def test_a_run_shows_both(load):
    _folder, project, inp, _ = load
    ids = ["voltage.drop", "current.density", "assembly.testpoints"]
    rows = {r["id"]: r for r in run_all(project, inp, selected=ids)["checks"]}
    drop = rows["voltage.drop"]
    both = drop["data"]["corners"]
    assert set(both) == {"nominal", "worst"} and both["nominal"]["summary"] != both["worst"]["summary"]
    assert drop["summary"] == f"{both['worst']['summary']} [worst case; nominal: {both['nominal']['status']}, {both['nominal']['summary']}]"
    assert all({"what": "worst case", "source": "declared"} in f["provenance"] for f in drop["findings"])
    assert "corners" not in rows["assembly.testpoints"]["data"]
    again = {r["id"]: r for r in run_all(project, inp, selected=ids)["checks"]}
    assert all(again[i]["kept"] and again[i]["summary"] == rows[i]["summary"] for i in ids)


def test_the_worse_one_is_the_result():
    res = lambda status, text: Result(status, text, [Finding("info", text)], [{"id": text}], {"x": text})
    got = combine(res("pass", "a"), res("fail", "b"))
    assert (got.status, got.summary, got.overlays, got.data["x"]) == ("fail", "b [worst case; nominal: pass, a]", [{"id": "b"}], "b")
    got = combine(res("warn", "a"), res("info", "b"))
    assert (got.status, got.summary) == ("warn", "a [nominal; worst case: info, b]")


def test_workers_do_both(load, tmp_path, monkeypatch):
    monkeypatch.delenv("CUPRUM_JOBS")
    project, inp, _ = load_env(copy_into(tmp_path, "Load", TOML + CORNERS))
    ids = ["voltage.drop", "current.density"]
    strip = lambda res: [(r["status"], r["summary"], [f["id"] for f in r["findings"]]) for r in res["checks"] if r["id"] in ids]
    assert strip(run_all(project, inp, selected=ids, jobs=3)) == strip(run_all(load[1], load[2], selected=ids, jobs=1))


def test_toml_and_form(load, tmp_path):
    from cuprum.project import find_project
    from cuprum.session import Session
    path = tmp_path / "x.toml"
    path.write_text(CORNERS)
    d = load_toml(path)
    path.write_text(toml_text(d))
    assert load_toml(path).corners == d.corners == {"copper_tolerance_pct": 10, "ambient_max_c": 60, "current_factor": 1.5, "resistivity_factor": 1.1}
    path.write_text('[corners]\ncurrent_factor = 0.5\ncopper_tolerance_pct = "x"\nother = 1\n')
    assert load_toml(path).corners == {}
    store = Session.open(find_project(copy_into(tmp_path, "Load", TOML)))
    merged = store.settings().to_dict()
    assert merged["corners"]["current_factor"] == {"value": 1, "source": "default", "why": "no worst case declared"}
    assert merged["corners"]["ambient_max_c"]["value"] == merged["environment"]["ambient_c"]["value"]
    declared = json.loads(json.dumps(merged["declared"]))
    out, errors = save_settings(store, dict(declared, corners={"current_factor": 1.2}))
    assert not errors and out["corners"]["current_factor"] == {"value": 1.2, "source": "declared", "why": "declared in cuprum.toml"}
    for bad in ({"current_factor": 0.9}, {"copper_tolerance_pct": 60}, {"resistivity_factor": "1"}, {"other": 1}):
        _out, errors = save_settings(store, dict(declared, corners=bad))
        assert [e["path"] for e in errors] == [f"corners.{next(iter(bad))}"]
    assert set(corners.FIELDS) == set(merged["corners"])


def test_checks_marked_for_the_worst_case():
    marked = {c.id for c in all_checks() if c.corners}
    uses = {"dc", "thermal"}
    assert {c.id for c in all_checks() if c.inputs and uses & set(c.inputs)} <= marked
    assert isinstance(all_checks()[0], Check)
