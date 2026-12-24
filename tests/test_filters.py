"""[filters."check.id"]: which nets and parts a check judges (checks/filters.py)."""
import json
import shutil

import pytest

from boards_common import BOARDS, copy_board, copy_into, load_env
from cuprum.checks import all_checks, filters
from cuprum.config import load_declared
from cuprum.config_validate import Ctx, validate
from cuprum.engine.store import Store
from cuprum.engine.executor import run_check
from cuprum.engine.registry import artifacts_of, check_key
from cuprum.ingest.kicad_files import net_classes
from cuprum.model.encode import pack, unpack
from cuprum.runner import check_plan, make_context, run_all
from cuprum.session import Invalid, Session
from cuprum.settings_patch import merge
from test_phase3 import TOML

CHECKS = {c.id: c for c in all_checks()}
NOT_FILTERABLE = {"integrity.drc", "integrity.erc", "integrity.fab", "integrity.stackup", "current.tree", "thermal.map",
                  "assembly.fiducials", "voltage.creepage", "emc.kicad_happy", "circuit.spice", "circuit.sims", "history.changes"}
EVERYTHING = {"nets": ["net:*"], "parts": ["ref:*"], "pins": ["ref:*"]}


def table(check_id, **rules):
    return f'\n[filters."{check_id}"]\n' + "".join(f"{k} = {json.dumps(v)}\n" for k, v in rules.items())


@pytest.fixture(scope="module")
def load(tmp_path_factory):
    folder = copy_into(tmp_path_factory.mktemp("filters"), "Load", TOML)
    store = Store(folder.parent / ".cache")
    return folder, store, *load_env(folder)[:2]


def context(load, extra=""):
    folder, store, project, inp = load
    (folder / "cuprum.toml").write_text(TOML + extra)
    return make_context(project, inp, store=store)


def said(res):
    return [res.status, res.summary, [(f.severity, f.message) for f in res.findings]]


def test_which_checks_can_be_filtered():
    assert {i for i, c in CHECKS.items() if c.scope is None} == NOT_FILTERABLE


def test_patterns():
    s = filters.Selection("pins", [], [], [], {"+12V": ("power", ("Default",)), "/a[0]": ("signal", ("usb", "hs"))},
                          {"U1": ("LM317", {"Cuprum_Decouple": "100n"}), "R1": ("10k", {"Cuprum_Decouple": "no"})})
    yes = lambda pattern, net=None, ref=None: s.matches(pattern, (net, ref))
    assert yes("net:+12*", "+12V") and not yes("net:+12*", "/a[0]") and yes("net:/a[0]", "/a[0]")
    assert yes("kind:power", "+12V") and yes("class:hs", "/a[0]") and not yes("class:hs", "+12V")
    assert yes("ref:U*", ref="U1") and yes("value:LM3*", ref="U1") and not yes("value:LM3*", ref="R1")
    assert yes("field:Cuprum_Decouple", ref="U1") and not yes("field:Cuprum_Decouple", ref="R1")     # "no" is not set
    assert yes("field:Cuprum_Decouple=1*", ref="U1") and not yes("field:Cuprum_Decouple=2*", ref="U1")
    assert not yes("ref:U1", "+12V") and not yes("net:+12V", ref="U1")
    s.include, s.exclude = ["ref:U1", "net:+12V"], ["kind:signal"]
    assert s.covers(("+12V", "R1")) and s.covers((None, "U1")) and not s.covers(("/a[0]", "U1"))
    assert not s.covers(("+12V", None), ("/a[0]", None))        # a pair is left out by either


def test_net_classes(tmp_path):
    (tmp_path / "a.kicad_pro").write_text(json.dumps({"net_settings": {
        "netclass_assignments": {"A": ["hs"], "B": "power"},
        "netclass_patterns": [{"pattern": "USB*", "netclass": "usb"}, {"pattern": "/d[0-9]", "netclass": "bus"}]}}))
    found = net_classes(tmp_path / "a.kicad_pcb", ["A", "B", "USB_P", "/d3", "other"])
    assert found == {"A": ("hs",), "B": ("power",), "USB_P": ("usb",), "/d3": ("bus",)}
    assert net_classes(tmp_path / "none.kicad_pcb", ["A"]) == {}


def test_net_classes_go_with_the_board(load):
    board = load[3].board
    import dataclasses
    with_classes = dataclasses.replace(board, net_classes={"GND": ("a", "b")})
    assert unpack(*pack(with_classes)).net_classes == {"GND": ("a", "b")}


@pytest.mark.parametrize("check_id", sorted(set(CHECKS) - NOT_FILTERABLE))
def test_everything_and_nothing(load, check_id):
    """A filter that keeps everything changes no finding; one that keeps nothing is not a pass."""
    check = CHECKS[check_id]
    ctx = context(load)
    plain = run_check(check, ctx)
    objects = check.scope.objects
    all_of_them = context(load, table(check_id, include=EVERYTHING[objects]))
    kept = run_check(check, all_of_them)
    found = filters.selection(check, all_of_them)
    if found is None:                                   # it lacks its data: skipped either way
        assert said(kept) == said(plain)
        return
    assert kept.data["filter"]["covered"] == found.total
    warned = [f for f in kept.findings if f.message.startswith("filter of ")]
    assert not warned or not found.total
    assert [(f.severity, f.message) for f in kept.findings if f not in warned] == said(plain)[2]
    nothing = context(load, table(check_id, exclude=EVERYTHING[objects]))
    none = run_check(check, nothing)
    if found.total:
        assert none.status != "pass" and none.status != "info"
        assert none.summary.startswith("the filter leaves nothing to check") and not artifacts_of(check, nothing)
        assert none.data["filter"]["covered"] == 0 and none.data["filter"]["total"] == found.total


def test_a_filter_leaves_objects_out_and_says_it(load):
    check = CHECKS["current.density"]
    every = run_check(check, context(load))
    ctx = context(load, table("current.density", exclude=["kind:ground"]))
    some = run_check(check, ctx)
    counts = some.data["filter"]
    assert 0 < counts["covered"] < counts["total"] and counts["excluded"]
    assert f"filter: {counts['covered']} of {counts['total']} nets" in some.summary
    nets = [f.where.get("net") for f in some.findings]
    assert not set(nets) & set(counts["excluded"]) and len(some.findings) <= len(every.findings)


def test_a_pattern_that_matches_nothing_is_warned(load):
    res = run_check(CHECKS["voltage.clearance"], context(load, table("voltage.clearance", exclude=["net:NOPE"])))
    assert res.status in ("warn", "fail")
    assert any("'net:NOPE' matches none" in f.message for f in res.findings)


def test_shared_work_and_keys(load):
    check = CHECKS["current.density"]
    plain, filtered = context(load), context(load, table("current.density", include=["kind:ground"]))
    other = context(load, table("current.vias", include=["kind:ground"]))
    wanted = artifacts_of(check, plain)
    assert wanted and wanted == artifacts_of(check, filtered)               # physics is solved once for both
    assert [plain.artifact_key(*a) for a in wanted] == [filtered.artifact_key(*a) for a in wanted]
    assert check_key(check, plain) == check_key(check, other)               # another check's filter is nothing to it
    assert check_key(check, plain) != check_key(check, filtered)
    assert check_key(check, filtered) == check_key(check, context(load, table("current.density", include=["kind:ground"])))
    with filtered.unnoted():
        assert filtered.selection is None
    case = plain.cases()[0]
    run_check(check, filtered)
    assert filtered.selection is None
    assert (filtered.dc(case).vias == plain.dc(case).vias)


def test_coverage_of_the_plan(load):
    _folder, _store, project, inp = load
    context(load, table("emc.decoupling", include=["ref:NOPE"]))
    rows = {c["id"]: c for c in check_plan(project, inp)}
    assert rows["integrity.drc"]["objects"] is None and rows["integrity.drc"]["coverage"] is None
    density = rows["current.density"]["coverage"]
    assert density["covered"] == density["total"] > 0 and density["unmatched"] == []
    assert rows["emc.decoupling"]["coverage"]["covered"] == 0
    assert rows["emc.decoupling"]["coverage"]["unmatched"] == ["ref:NOPE"]


def test_validation():
    ctx = Ctx({"GND"}, [], {}, lambda *a: True, {"U1"}, [])
    bad = {"filters": {"integrity.drc": {"include": ["net:*"]}, "nope": {"include": ["net:*"]},
                       "current.density": {"include": ["ref:U1", "kind:fast", "net:"], "exclude": []},
                       "parts.capacitors": {"include": ["net:GND"]}}}
    said_of = {e["path"]: e["message"] for e in validate(bad, ctx)[1]}
    assert "cannot be filtered" in said_of['filters."integrity.drc"']
    assert "Unknown check" in said_of['filters."nope"']
    assert 'filters."current.density".include' in said_of and 'filters."current.density".exclude' in said_of
    assert "judges parts" in said_of['filters."parts.capacitors".include']
    ok, errors = validate({"filters": {"emc.decoupling": {"include": ["field:Cuprum_Decouple", "kind:power"]}}}, ctx)
    assert not errors and ok.filters["emc.decoupling"].include == ["field:Cuprum_Decouple", "kind:power"]


def test_patch_and_save(tmp_path):
    folder = copy_board(tmp_path, "split", (BOARDS / "split" / "cuprum.toml").read_text())
    session = Session.open(folder)
    session.patch_settings({"filters": {"emc.returnpath": {"include": ["kind:highspeed"]}}}, proposed=True)
    kept = load_declared(session.project).filters["emc.returnpath"]
    assert kept.include == ["kind:highspeed"] and kept.proposed
    with pytest.raises(Invalid):
        session.patch_settings({"filters": {"integrity.drc": {"include": ["net:*"]}}})
    body = {k: v for k, v in session.settings().to_dict()["declared"].items() if k in ("environment", "nets", "parts")}
    session.update_settings(body)                       # a form that has no filters keeps those there are
    assert load_declared(session.project).filters["emc.returnpath"].include == ["kind:highspeed"]
    session.update_settings(dict(body, filters={}))
    assert load_declared(session.project).filters == {}
    assert merge({}, {"filters": {"a": None}}, False, {}) is not None


def test_run_says_what_was_left_out(tmp_path):
    """The run, its report data and the history: excluded findings are not "fixed"."""
    from cuprum.checks.history import compare
    folder = copy_board(tmp_path, "split")
    toml = (folder / "cuprum.toml").read_text()
    project, inp, _ctx = load_env(folder)

    def run(extra):
        (folder / "cuprum.toml").write_text(toml + extra)
        ids = ["emc.returnpath"]
        return run_all(project, inp, selected=ids)["checks"]
    before = run("")
    row = next(r for r in before if r["id"] == "emc.returnpath")
    nets = sorted({f["where"]["net"] for f in row["findings"] if f["where"].get("net")})
    assert nets
    after = run(table("emc.returnpath", exclude=[f"net:{n}" for n in nets]))
    assert not compare(after, before)[2]
    assert next(r for r in after if r["id"] == "emc.returnpath")["data"]["filter"]["covered"] == 0
    unknown = run(table("emc.nothing", include=["net:*"]))
    history = next(r for r in unknown if r["id"] == "history.changes")
    assert any("emc.nothing" in f["message"] for f in history["findings"])
