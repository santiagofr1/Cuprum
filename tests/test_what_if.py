"""The stackup of a board and runs with a what-if of it (#94, #44)."""
import json

import pytest

from boards_common import copy_into, load_env
from mini_board import write_mini
from phase5_common import TOML5, copy_load

from cuprum import config, results
from cuprum.model import settings, settings_file
from cuprum.session import Invalid, Session

CHECKS = ["voltage.drop", "thermal.map", "integrity.stackup"]
THIN = '\n[what_if]\ncopper_um = { "F.Cu" = 35, "B.Cu" = 35 }\n'


def rows(run, check):
    return next(r for r in run["checks"] if r["id"] == check)


def drops(run):
    return {r["net"]: r["max_drop_mv"] for r in rows(run, "voltage.drop")["data"]["rows"]}


def hottest(run):
    return max(p["t_board"] for s in rows(run, "thermal.map")["data"]["scenarios"].values()
               for p in s["parts"].values() if p.get("t_board") is not None)


def test_what_if_is_kept_apart_in_the_file(tmp_path):
    text = settings_file.new_text(settings.declared_from_dict({"environment": {"ambient_c": 30}}))
    declared = settings.declared_from_dict(settings_file.parse(text))
    declared.what_if = {"copper_um": {"F.Cu": 70}, "dielectric_mm": {"dielectric 1": 0.8}}
    saved = settings_file.edit(text, declared)
    assert "[what_if]" in saved and saved.startswith(text.split("[environment]")[0])
    read = settings.declared_from_dict(settings_file.parse(saved))
    assert read.what_if == declared.what_if and not read.environment.copper_um and not read.what_if_run
    read.what_if = {}
    assert settings_file.edit(saved, read) == text
    # nonsense is as if it was not there, and so is the table for a reader that does not know it
    bad = settings.declared_from_dict({"what_if": {"copper_um": {"F.Cu": -1, "B.Cu": "thick"}, "dielectric_mm": 3}})
    assert bad.what_if == {}
    assert settings.SCHEMA == 1


def test_saving_the_form_validates_and_keeps_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    write_mini(tmp_path / "Mini")
    session = Session.open(tmp_path / "Mini")
    with pytest.raises(Invalid) as refused:
        session.update_settings({"what_if": {"copper_um": {"In9.Cu": 35, "F.Cu": 9000}, "dielectric_mm": {"nope": 1}, "x": 1}})
    assert {e["path"] for e in refused.value.errors} == {
        "what_if.copper_um.In9.Cu", "what_if.copper_um.F.Cu", "what_if.dielectric_mm.nope", "what_if.x"}
    with pytest.raises(ValueError, match="what-if"):
        session.run(what_if=True)
    session.update_settings({"what_if": {"copper_um": {"F.Cu": 70}}})
    view = session.update_settings({"environment": {"ambient_c": 30}})          # a client that does not know the table
    assert view.values["declared"]["what_if"] == {"copper_um": {"F.Cu": 70}}
    assert next(s for s in view.values["stackup"] if s["layer"] == "F.Cu")["copper_um"]["source"] != "what-if"
    assert "what_if" not in session.update_settings({"what_if": {}}).values["declared"]


def test_cross_section_says_where_each_value_comes_from(tmp_path):
    ctx = load_env(copy_into(tmp_path, "stackup_ok"))[2]
    layers = ctx.merged["cross_section"]
    assert [x["type"] for x in layers][:3] == ["Top Silk Screen", "Top Solder Paste", "Top Solder Mask"]
    silk, mask = layers[0], layers[2]
    assert silk["thickness"]["source"] == "missing" and silk["thickness"]["value"] is None
    assert mask["thickness"] == {"value": 10, "source": "inferred", "why": "from the board stackup"} and mask["unit"] == "µm"
    copper = [x for x in layers if x["type"] == "copper"]
    assert [x["editable"] for x in copper] == ["copper_um"] * len(copper)
    core = next(x for x in layers if x["editable"] == "dielectric_mm")
    assert core["unit"] == "mm" and core["thickness"]["source"] == "inferred"
    assert all(x["thermal_w_mk"]["value"] is None and x["conductivity_s_m"]["source"] == "missing" for x in layers)


def test_cross_section_without_a_stackup_assumes_nothing_it_does_not_say(tmp_path):
    ctx = load_env(copy_into(tmp_path, "Load", TOML5))[2]
    layers = ctx.merged["cross_section"]
    assert [x["type"] for x in layers] == ["copper", "dielectric", "copper"]
    assert layers[0]["thickness"]["source"] == "declared" and layers[1]["thickness"]["source"] == "default"
    assert layers[1]["material"]["source"] == layers[1]["epsilon_r"]["source"] == "missing"


def test_dielectrics_of_the_what_if_change_the_board_thickness(tmp_path):
    ctx = load_env(copy_into(tmp_path, "Load", TOML5))[2]
    declared = settings.declared_from_dict({"what_if": {"dielectric_mm": {"dielectric 1": 0.8}}})
    real = config.merged(ctx.raw.project, ctx.raw.facts, ctx.raw.netlist, ctx.raw.inferred, declared)
    tried = config.merged(ctx.raw.project, ctx.raw.facts, ctx.raw.netlist, ctx.raw.inferred, config.what_if_run(declared))
    assert real["board_stack"]["board_thickness_mm"] == 1.6 and not real["board_stack"]["dielectrics"]
    assert tried["board_stack"]["board_thickness_mm"] == pytest.approx(0.8)
    assert [d["thickness_mm"] for d in tried["board_stack"]["dielectrics"]] == [0.8]
    assert config.what_if_changes(ctx.raw.facts, real["stackup"], declared.what_if) == ["dielectric 1: 1.6 mm → 0.8 mm"]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    folder = home / "Load"
    copy_load(folder, TOML5 + THIN)
    session = Session.open(folder)
    real = session.run(selection=CHECKS).wait(900)
    report = session.report()
    what_if = session.run(selection=CHECKS, what_if=True).wait(900)
    again = session.run(selection=CHECKS).wait(900)
    yield session, real, what_if, again, report
    mp.undo()


def test_thinner_copper_drops_more_and_runs_hotter(runs):
    _session, real, what_if, _again, _report = runs
    for net, mv in drops(real).items():
        assert drops(what_if)[net] > 1.5 * mv, net
    assert hottest(what_if) > hottest(real)
    assert what_if["what_if"]["copper_um"] == {"F.Cu": 35, "B.Cu": 35}
    assert what_if["what_if"]["changes"] == ["F.Cu copper: 70 µm → 35 µm", "B.Cu copper: 70 µm → 35 µm"]
    assert "what_if" not in real
    # differing from the board file is the point of it, not a finding
    assert not any("is declared as" in f["message"] for f in rows(what_if, "integrity.stackup")["findings"])


def test_the_real_results_are_left_alone(runs):
    session, real, what_if, again, report = runs
    assert drops(again) == drops(real) and hottest(again) == hottest(real)
    assert [r["id"] for r in session.history()] == [again["id"], what_if["id"], real["id"]]
    assert [bool(r.get("what_if")) for r in session.history()] == [False, True, False]
    assert session.results().id == again["id"] and json.loads(session.latest_json())["id"] == again["id"]
    assert (results.results_dir(session.project) / "latest").read_text().strip() == again["id"]
    compared = session.comparison()
    assert (compared["before"]["id"], compared["after"]["id"]) == (real["id"], again["id"])
    history = rows(again, "history.changes")["data"]
    assert history["previous"] == real["id"] and history["new"] == 0
    against = session.comparison(real["id"], what_if["id"])
    assert against["after"]["what_if"] and next(v for v in against["values"] if v["kind"] == "drop")["after"] > 0


def test_the_report_of_a_what_if_run_says_so(runs):
    session, _real, what_if, _again, report = runs
    text = session.report(run=what_if["id"])
    assert '"changes":["F.Cu copper: 70' in text
    assert '"source":"what-if"' in text
    for real_report in (report, session.report()):                  # they only say what [what_if] declares
        assert '"changes":[' not in real_report and '"source":"what-if"' not in real_report
    (session.results(what_if["id"]).report_path).unlink()           # built again later: still of the what-if
    assert '"source":"what-if"' in session.report(run=what_if["id"])


def test_a_what_if_run_cannot_be_accepted_or_marked_in_kicad(runs):
    session, _real, what_if, _again, _report = runs
    with pytest.raises(Invalid, match="what-if"):
        session.accept("anything", "because", run=what_if["id"])
    with pytest.raises(Invalid, match="what-if"):
        session.mark_in_kicad(what_if["id"])


def test_what_ifs_never_push_real_runs_out(runs):
    session, real, what_if, again, _report = runs
    results.prune(session.project, 2, [])
    assert results.runs(session.project) == [again["id"], what_if["id"], real["id"]]
    results.prune(session.project, 1, [])
    assert results.runs(session.project) == [again["id"], what_if["id"]]
