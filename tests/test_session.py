"""The Session API (cuprum/session.py), without a server."""
import json
import threading
import tomllib

import pytest

from boards_common import copy_into
from cuprum.checks import Check, Finding, Result, all_checks
from cuprum.project import ProjectError
from cuprum.results import NoResults
from cuprum.session import Busy, Conflict, Invalid, NoProject, Refused, Session

TOML = """schema = 1
# written by hand
[environment]
ambient_c = 30          # the lab

[nets."/STRIP"]
v_max = 12

[[currents]]
name = "strip"
net = "/STRIP"
injections = [ { pad = "J1.1", amps = 10 }, { pad = "J2.1", amps = -10 } ]
"""


@pytest.fixture
def folder(tmp_path):
    return copy_into(tmp_path, "strip", TOML)


@pytest.fixture
def session(folder):
    return Session.open(folder)


@pytest.fixture
def fake(monkeypatch):
    """One check whose findings and duration the test sets."""
    state = type("", (), {"findings": [("error", "bad")], "hold": None, "started": threading.Event()})()

    def run(ctx):
        state.started.set()
        while state.hold and not state.hold.wait(0.05):
            ctx.progress("waiting")
        status = "fail" if any(s == "error" for s, _m in state.findings) else "pass"
        return Result(status, "done", [Finding(s, m, {"net": "/STRIP"}) for s, m in state.findings])
    checks = [Check("assembly.fake", "Assembly", "Fake", [], run)]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.session"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: checks)
    return state


def toml(folder):
    return tomllib.loads((folder / "cuprum.toml").read_text())


def test_empty_session(folder):
    s = Session()
    assert s.project is None and s.project_info() is None
    for call in (s.settings, s.run, s.plan, s.results, s.info):
        with pytest.raises(NoProject):
            call()
    with pytest.raises(ProjectError):
        s.open_project(folder / "nothing")
    s.open_project(folder)
    assert s.project_info()["name"] == "strip"


def test_open_without_loading(folder):
    s = Session.open(folder, load=False)
    assert s.state is None and s.project.name == "strip"
    assert s.select(only=["assembly"]) and s.state is None
    assert s.list_board()["project"] == "strip" and s.validate()["errors"] == [] and s.state is None
    assert s.info()["board"]["layers"] == ["F.Cu", "B.Cu"] and s.state is not None


def test_info_and_plan(session):
    info = session.info()
    assert info["board"]["nets"] >= 1 and info["board"]["width_mm"] > 0
    plan = session.plan()
    assert {c["id"] for c in plan.checks} == {c.id for c in all_checks()}
    assert plan.estimated_s == 0 and "assembly.fiducials" in plan.untimed
    quick = session.plan(["assembly.fiducials", "integrity.drc"], "quick")
    assert [c["id"] for c in quick.checks if c["selected"] and c["selectable"]] == ["assembly.fiducials"]
    with pytest.raises(ValueError):
        session.plan(mode="slow")


def test_snapshot_opens_like_the_project(session, folder, tmp_path):
    session.snapshot(tmp_path / "strip.cuprum")
    assert Session.open(tmp_path / "strip.cuprum").info()["board"] == session.info()["board"]
    with pytest.raises(ValueError):
        session.snapshot(tmp_path / "strip.zip")


def test_update_settings_and_conflict(session, folder):
    view = session.settings()
    assert view.values["environment"]["ambient_c"]["source"] == "declared"
    body = view.values["declared"]
    body["environment"]["ambient_c"] = 40
    new = session.update_settings(body, view.revision)
    assert new.revision != view.revision and "# the lab" in (folder / "cuprum.toml").read_text()
    with pytest.raises(Conflict):
        session.update_settings(body, view.revision)
    with pytest.raises(Invalid) as e:
        session.update_settings({"environment": {"ambient_c": "hot"}})
    assert e.value.errors[0]["path"] == "environment.ambient_c"


def test_patch_changes_only_what_it_names(session, folder):
    before = session.settings()
    session.patch_settings({"environment": {"airflow": "forced"}, "nets": {"/STRIP": {"kind": "power"}}}, before.revision)
    after = toml(folder)
    assert after["environment"] == {"ambient_c": 30, "airflow": "forced"} and after["nets"]["/STRIP"] == {"v_max": 12, "kind": "power"}
    assert after["currents"] == toml(folder)["currents"] and "# written by hand" in (folder / "cuprum.toml").read_text()
    session.patch_settings({"nets": {"/STRIP": {"kind": None}}})
    assert toml(folder)["nets"]["/STRIP"] == {"v_max": 12}
    with pytest.raises(Conflict):
        session.patch_settings({"environment": {"ambient_c": 1}}, before.revision)


def test_proposed_patch_is_marked_and_never_overwrites_a_person(session, folder):
    view = session.patch_settings({"environment": {"copper_rise_c": 15, "ambient_c": 30}, "nets": {"/STRIP": {"kind": "power"}},
                                   "currents": [{"name": "stall", "net": "/STRIP", "scenario": "stall", "injections":
                                                 [{"pad": "J1.1", "amps": 20}, {"pad": "J2.1", "amps": -20}]}]}, proposed=True)
    data = toml(folder)
    assert data["environment"]["proposed"] == ["copper_rise_c"]          # ambient_c said the same: stays declared
    assert data["nets"]["/STRIP"]["proposed"] == ["kind"] and data["currents"][1]["proposed"] == ["injections"]
    assert view.values["environment"]["copper_rise_c"]["source"] == "proposed"
    before = (folder / "cuprum.toml").read_text()
    for patch, path in (({"environment": {"ambient_c": 50}}, "environment.ambient_c"),
                        ({"environment": {"ambient_c": None}}, "environment.ambient_c"),
                        ({"nets": {"/STRIP": None}}, 'nets."/STRIP".v_max'),
                        ({"currents": [{"name": "strip", "scenario": "other"}]}, 'currents."strip".scenario'),
                        ({"currents": [{"name": "strip", "remove": True}]}, 'currents."strip".injections')):
        with pytest.raises(Refused) as e:
            session.patch_settings(dict(patch, corners={"current_factor": 1.1}), proposed=True)
        assert path in e.value.paths and (folder / "cuprum.toml").read_text() == before
    # what the agent wrote it may change and remove
    session.patch_settings({"environment": {"copper_rise_c": 20}, "currents": [{"name": "stall", "scenario": "s2"}]}, proposed=True)
    session.patch_settings({"currents": [{"name": "stall", "remove": True}]}, proposed=True)
    assert toml(folder)["environment"]["copper_rise_c"] == 20 and len(toml(folder)["currents"]) == 1
    session.patch_settings({"environment": {"copper_rise_c": 20}})       # a person confirms
    assert "proposed" not in toml(folder)["environment"]


def test_patch_is_validated(session, folder):
    before = (folder / "cuprum.toml").read_text()
    for patch, path in (({"nets": {"/NOPE": {"v_max": 1}}}, 'nets."/NOPE"'), ({"accept": []}, "accept"),
                        ({"environment": {"ambient": 1}}, "environment.ambient"), ({"currents": [{}]}, "currents[0].name")):
        with pytest.raises(Invalid) as e:
            session.patch_settings(patch, proposed=True)
        assert any(x["path"].startswith(path) for x in e.value.errors), e.value.errors
    assert (folder / "cuprum.toml").read_text() == before


def test_selection(session, folder):
    saved = session.set_selection(["assembly.fiducials"])
    assert saved.checks == ["assembly.fiducials"] and saved.previous_revision != saved.revision
    assert toml(folder)["run"]["checks"] == ["assembly.fiducials"]
    with pytest.raises(ValueError, match="Unknown check ids"):
        session.set_selection(["nope"])
    with pytest.raises(ValueError):
        session.select(only=["nope"])


def test_run_events_results_accept_and_compare(session, folder, fake):
    with pytest.raises(NoResults):
        session.results()
    job = session.run()
    first = job.wait(60)
    assert job.finished and first["id"] == job.id and not job.cancel()
    events = list(job.events())                       # a late subscriber sees them all
    assert [k for k, _d in events][0] == "progress" and events[-1][0] == "done" and events == list(job.events())
    run = session.results()
    assert run.id == job.id and run.summary()["counts"]["fail"] == 1 and run.report_path.is_file()
    [bad] = run.findings({"severity": "error"})["findings"]
    assert json.loads(run.export("sarif"))["runs"][0]["results"][0]["partialFingerprints"]["cuprumFindingId/v1"] == bad["id"]
    assert "Fake" in session.report() and session.latest_json()
    assert session.plan().untimed == []

    for finding, reason in ((bad["id"], " "), ("nope", "why")):
        with pytest.raises(Invalid):
            session.accept(finding, reason)
    with pytest.raises(Conflict):
        session.accept(bad["id"], "measured", base_rev="old")
    before = (folder / "cuprum.toml").read_text()
    session.accept(bad["id"], "measured")
    session.accept(bad["id"], "measured twice")
    assert toml(folder)["accept"] == [{"id": bad["id"], "reason": "measured twice"}]
    assert (folder / "cuprum.toml").read_text().startswith(before.rstrip("\n"))

    fake.findings = [("error", "bad"), ("warning", "another")]
    second = session.run().wait(60)
    changes = session.compare(first["id"], second["id"])
    assert [f["message"] for f in changes["new"]] == ["another"] and changes["fixed"] == [] == changes["still"]   # "bad" is accepted
    fake.findings = []
    third = session.run().wait(60)
    changes = session.compare(second["id"], third["id"])
    assert [f["message"] for f in changes["fixed"]] == ["another"]
    assert [r["id"] for r in session.history()] == [third["id"], second["id"], first["id"]]


def test_one_run_at_a_time_and_cancel(session, folder, fake):
    fake.hold = threading.Event()
    job = session.run()
    assert fake.started.wait(30)
    for call in (session.run, lambda: session.set_selection(None), lambda: session.open_project(folder)):
        with pytest.raises(Busy):
            call()
    session.patch_settings({"environment": {"airflow": "forced"}})       # settings are saved while it runs
    assert session.settings().values["environment"]["airflow"]["value"] == "forced"
    with pytest.raises(TimeoutError):
        job.wait(0.1)
    kind, data = next(e for e in job.events(keepalive=0.01) if e[0] == "ping")
    assert data == {}
    assert session.cancel_run("other") is None and session.cancel_run(job.id) is True
    assert job.wait(30) is None and session.cancel_run(job.id) is False
    assert list(job.events())[-1] == ("done", {"id": job.id, "cancelled": True})


def test_nothing_selected(session):
    with pytest.raises(ValueError, match="No checks selected"):
        session.run([])


def test_resistance(session):
    found = session.resistance("J1.1", "J2.1", maps=False)
    assert found["net"] == "/STRIP" and found["ohms"] > 0 and found["maps"] == []
    with pytest.raises(ValueError):
        session.resistance("J1.1", "J9.9")
