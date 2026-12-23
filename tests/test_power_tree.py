"""The power tree (#39): the solve (model/circuit.py), its tables in cuprum.toml and what a run takes from it."""
import sys
import tomllib

import pytest
from boards_common import save_settings, BOARDS, copy_board, load_env, run_check

from cuprum import config, power_tree
from cuprum.model import circuit
from cuprum.model.circuit import Load, Regulator, Source, Terminal

sys.path.insert(0, str(BOARDS))
from boardgen.cases import tree_expected  # noqa: E402

T = lambda net, *pads: Terminal(net, pads)


def chain(amps=0.5):
    """12 V -> buck to 5 V (with its switch node) -> linear to 3.3 V; a load on 5 V and one on 3.3 V."""
    sources = [Source("in", T("12", "J1.1"), T("G", "J1.2"), 12.0)]
    u1 = Regulator("U1", "switching", T("12", "U1.1"), T("5", "L1.2"), T("G", "U1.4", "U1.9"), volts=5.0, efficiency=0.8,
                   switch=(T("SW", "U1.3"), T("SW", "L1.1")))
    u2 = Regulator("U2", "linear", T("5", "U2.3"), T("3", "U2.2"), T("G", "U2.1"), volts=3.3, quiescent_a=0.01)
    loads = [Load("five", T("5", "J2.1"), T("G", "J2.2"), amps), Load("three", T("3", "J3.1", "J3.2"), T("G", "J3.3"), 0.2)]
    return sources, [u1, u2], loads


def by_net(solution, scenario="main"):
    return {c.net: c.pads for c in solution.cases if c.scenario == scenario}


def conserved(solution):
    assert solution.cases
    for c in solution.cases:
        assert sum(c.pads.values()) == pytest.approx(0, abs=1e-12), (c.net, c.pads)


def test_currents_from_the_loads_up():
    got = circuit.solve(*chain())
    conserved(got)
    assert not got.errors and not got.problems
    nets = by_net(got)
    linear_in = 0.2 + 0.01
    buck_out = 0.5 + linear_in
    buck_in = 5.0 * buck_out / (0.8 * 12.0)
    assert nets["3"] == pytest.approx({"U2.2": 0.2, "J3.1": -0.1, "J3.2": -0.1})       # split evenly
    assert nets["5"] == pytest.approx({"L1.2": buck_out, "U2.3": -linear_in, "J2.1": -0.5})
    assert nets["SW"] == pytest.approx({"U1.3": buck_out, "L1.1": -buck_out})
    assert nets["12"] == pytest.approx({"J1.1": buck_in, "U1.1": -buck_in})
    assert nets["G"]["J1.2"] == pytest.approx(-buck_in)
    assert nets["G"]["U1.4"] == nets["G"]["U1.9"] == pytest.approx((buck_in - buck_out) / 2)
    assert nets["G"]["U2.1"] == pytest.approx(0.01)
    assert got.flows["main", "regulator", "U1"].watts == pytest.approx(12 * buck_in - 5 * buck_out)
    assert got.flows["main", "regulator", "U2"].watts == pytest.approx(5 * linear_in - 3.3 * 0.2)


def test_scenarios():
    got = circuit.solve(*chain(amps={"idle": 0.0, "full": 1.0}))
    conserved(got)
    assert got.scenarios == ["idle", "full"]
    assert by_net(got, "idle")["5"] == pytest.approx({"L1.2": 0.21, "U2.3": -0.21})
    assert by_net(got, "full")["5"]["J2.1"] == pytest.approx(-1.0)
    assert by_net(got, "idle")["G"]["J3.3"] == pytest.approx(0.2)                       # a number holds in every scenario


def test_isolated_has_two_grounds():
    sources = [Source("in", T("P", "J1.1"), T("G1", "J1.2"), 24.0)]
    dcdc = Regulator("U1", "isolated", T("P", "U1.1"), T("S", "U1.3"), T("G1", "U1.2"), T("G2", "U1.4"), volts=5.0, efficiency=0.75)
    got = circuit.solve(sources, [dcdc], [Load("x", T("S", "J2.1"), T("G2", "J2.2"), 0.9)])
    conserved(got)
    nets = by_net(got)
    assert nets["G1"] == pytest.approx({"J1.2": -0.25, "U1.2": 0.25}) and nets["G2"] == pytest.approx({"J2.2": 0.9, "U1.4": -0.9})


def test_a_net_nothing_feeds_is_not_computed():
    sources, regulators, loads = chain()
    regulators[0].input = T("FUSED", "U1.1")
    got = circuit.solve(sources, regulators, loads)
    conserved(got)
    assert "FUSED" not in by_net(got) and "G" not in by_net(got) and "12" not in by_net(got)
    assert by_net(got)["5"]["L1.2"] == pytest.approx(0.71)                             # below the buck all is still known
    assert any("FUSED" in p and "nothing feeds it" in p for p in got.problems)
    assert any(p.startswith("Ground net G not computed") for p in got.problems)


def test_an_unknown_current_is_not_left_out():
    sources, regulators, loads = chain()
    regulators[0].volts = None
    got = circuit.solve(sources, regulators, loads)
    assert "12" not in by_net(got) and "G" not in by_net(got)
    assert any("Net 12 not computed" in p and "missing the output voltage" in p for p in got.problems)


def test_ground_nets_that_do_not_balance():
    sources, regulators, loads = chain()
    loads[0].ground = T("AGND", "J2.2")
    got = circuit.solve(sources, regulators, loads)
    conserved(got)
    assert not {"G", "AGND"} & set(by_net(got))
    assert sum("do not" in p or "add up to" in p for p in got.problems) == 2


def test_loop_and_two_supplies_are_errors():
    a = Regulator("U1", "linear", T("a", "U1.1"), T("b", "U1.2"), volts=3.0)
    b = Regulator("U2", "linear", T("b", "U2.1"), T("a", "U2.2"), volts=5.0)
    got = circuit.solve([], [a, b], [Load("x", T("b", "J1.1"), T("G", "J1.2"), 1.0)])
    assert got.errors == ["Loop in the power tree: a -> b -> a"] and not got.cases
    sources, regulators, loads = chain()
    sources.append(Source("usb", T("5", "J9.1"), T("G", "J9.2"), 5.0))
    got = circuit.solve(sources, regulators, loads)
    for c in got.cases:
        assert sum(c.pads.values()) == pytest.approx(0, abs=1e-12)
    assert any("Two supplies on net 5" in e for e in got.errors) and "5" not in by_net(got)


# ---------------------------------------------------------------------------------------------- cuprum.toml
TREE = '''schema = 1

# the bench supply
[sources.input]
supply = ["J1.1"]
ground = ["J1.2"]
volts = 12  # measured

[loads.logic.amps]
idle = 0.1
full = 1.0

[loads.logic]
supply = ["J2.1"]
ground = ["J2.2"]

[links.F1]
ohms = 0.05  # datasheet
'''


def test_settings_round_trip(tmp_path):
    path = tmp_path / "cuprum.toml"
    path.write_text(TREE)
    d = config.load_toml(path)
    assert d.loads["logic"].amps == {"idle": 0.1, "full": 1.0}
    config.save_toml(path, d)
    assert path.read_text() == TREE
    d.sources["input"].volts = 13
    d.loads["logic"].amps = 0.5
    d.regulators["U1"] = config.declared_from_dict({"regulators": {"U1": {"efficiency": 0.9, "proposed": ["efficiency"]}}}).regulators["U1"]
    config.save_toml(path, d)
    text = path.read_text()
    assert "# the bench supply" in text and "volts = 13  # measured" in text and "idle" not in text
    assert tomllib.loads(text)["regulators"] == {"U1": {"efficiency": 0.9, "proposed": ["efficiency"]}}
    assert config.load_toml(path).to_dict() == d.to_dict()
    d.links["F1"].enabled = False
    config.save_toml(path, d)
    assert "ohms = 0.05  # datasheet" in path.read_text() and config.load_toml(path).links["F1"].enabled is False
    d.sources.clear()
    config.save_toml(path, d)
    assert "sources" not in path.read_text() and config.load_toml(path).to_dict() == d.to_dict()


def test_save_is_strict():
    pads = {"J1.1": "A", "J1.2": "GND", "J2.1": "B"}
    ctx = config.Ctx(["A", "B", "GND"], ["F.Cu"], pads.get, None, {"J1", "J2", "U1"})
    body = {"sources": {"in": {"supply": ["J1.1", "J2.1"], "ground": ["J9.1"], "volts": 0}},
            "regulators": {"U9": {}, "U1": {"type": "linear", "efficiency": 0.5, "output_ground": ["J1.2"]}},
            "loads": {"x": {"supply": [], "amps": {"a": -1}}}}
    _, errors = config.validate(body, ctx)
    assert sorted(e["path"] for e in errors) == sorted([
        "sources.in.supply", "sources.in.ground", "sources.in.volts", "regulators.U9", "regulators.U1.efficiency",
        "regulators.U1.output_ground", "loads.x.supply", "loads.x.amps", "loads.x.ground"])
    declared, errors = config.validate({"loads": {"x": {"supply": ["J1.1"], "ground": ["J1.2"], "amps": 1}}}, ctx)
    assert not errors and declared.loads["x"].amps == 1


def test_the_web_form_keeps_the_tree(tmp_path):
    """The form does not send the tables of the tree: a save leaves them as they are."""
    from cuprum.project import find_project
    from cuprum.session import Session
    folder = copy_board(tmp_path, "tree")
    store = Session.open(find_project(folder))
    with (folder / "cuprum.toml").open("a") as f:
        f.write("\n[links.R1]\nenabled = false\n")
    body = {k: v for k, v in store.settings().to_dict()["declared"].items() if k not in ("sources", "regulators", "loads", "links")}
    body["environment"]["ambient_c"] = 40
    before = tomllib.loads((folder / "cuprum.toml").read_text())
    out, errors = save_settings(store, body)
    after = tomllib.loads((folder / "cuprum.toml").read_text())
    tables = ("sources", "regulators", "loads", "links")
    assert not errors and {k: after[k] for k in tables} == {k: before[k] for k in tables}
    assert out["tree"]["cases"]


# ---------------------------------------------------------------------------------------------- the test board
def amps(ctx, net):
    case = next(c for c in ctx.cases() if c.net == net)
    return {i.label: i.amps for i in case.injections}, case


def test_tree_board(tmp_path):
    exp = tree_expected()
    _p, _inp, ctx = load_env(copy_board(tmp_path, "tree"))
    near = lambda v: pytest.approx(v, rel=1e-3)           # the inferred 5 V is rounded to a millivolt
    assert amps(ctx, "+12V")[0] == near({"J1.1": exp["i12"], "U1.2": -exp["i12"]})
    assert amps(ctx, "+5V")[0] == near({"L1.2": exp["i5"], "J2.1": -0.5, "U2.3": -exp["linear_in"]})
    assert amps(ctx, "/SW")[0] == near({"U1.3": exp["i5"], "L1.1": -exp["i5"]})
    assert amps(ctx, "+3V3")[0] == near({"U2.2": exp["i3"], "J3.1": -exp["i3"]})
    ground, case = amps(ctx, "GND")
    assert ground["J1.2"] == near(-exp["i12"]) and ground["U1.4"] + ground["U1.9"] == near(exp["u1_ground"])
    assert sum(ground.values()) == pytest.approx(0, abs=1e-9)
    assert case.source == "inferred" and "source input" in case.why
    assert ctx.merged["tree"]["power"]["main"]["U1"]["value"] == near(exp["u1_watts"])
    from cuprum.checks.thermal_data import part_rows
    rows = {r["ref"]: r["power"] for r in part_rows(ctx, "main")[0]}
    assert rows["U1"].value == near(exp["u1_watts"]) and rows["U2"].value == near(exp["u2_watts"]) and rows["U1"].source == "inferred"
    res = run_check(ctx, "current.tree")
    assert res.status == "pass" and {n["id"] for n in res.data["nodes"]} == {
        "source:input", "regulator:U1", "regulator:U2", "load:logic5", "load:logic3"}
    res = run_check(ctx, "voltage.drop")
    assert not [f for f in res.findings if f.severity == "error"], res.findings


def toml_of(folder):
    return (folder / "cuprum.toml").read_text()


def context(folder, text):
    (folder / "cuprum.toml").write_text(text)
    return load_env(folder)[2]


def test_tree_changes_reach_the_cache_the_corners_and_the_provenance(tmp_path):
    from cuprum.checks import all_checks
    from cuprum.engine import registry
    from cuprum.runner import worst_context
    folder = copy_board(tmp_path, "tree")
    base = toml_of(folder)
    one = context(folder, base)
    checks = {c.id: c for c in all_checks()}
    keys = lambda ctx: {i: registry.check_key(checks[i], ctx) for i in ("current.tree", "current.density", "thermal.junction")}
    two = context(folder, base.replace("efficiency = 0.9", "efficiency = 0.8"))
    assert all(keys(one)[i] != keys(two)[i] for i in keys(one))
    assert amps(two, "+12V")[0]["J1.1"] == pytest.approx(amps(one, "+12V")[0]["J1.1"] * 0.9 / 0.8)

    ctx = context(folder, base.replace("efficiency = 0.9", 'efficiency = 0.9\nproposed = ["efficiency"]'))
    assert amps(ctx, "+12V")[1].source == "proposed" and amps(ctx, "+3V3")[1].source == "inferred"

    text = base + "\n[corners]\ncurrent_factor = 2\n"
    (folder / "cuprum.toml").write_text(text)
    project, inp, ctx = load_env(folder)
    worst = worst_context(ctx, inp)
    assert amps(worst, "+3V3")[0]["U2.2"] == pytest.approx(0.6)
    assert amps(worst, "+5V")[0]["L1.2"] == pytest.approx(2 * 0.8 + 0.005)        # the quiescent current is not a declared load


def test_hand_cases_stay_out_of_the_tree(tmp_path):
    folder = copy_board(tmp_path, "tree")
    ctx = context(folder, toml_of(folder) + '\n[[currents]]\nname = "tree +3V3"\nnet = "+3V3"\n'
                  'injections = [ { pad = "U2.2", amps = 5 }, { pad = "J3.1", amps = -5 } ]\n')
    names = [c.name for c in ctx.cases()]
    assert names[0] == "tree +3V3" and "tree +3V3 #2" in names and len(names) == len(set(names))
    assert amps(ctx, "+5V")[0]["U2.3"] == pytest.approx(-0.305)


def test_a_wrong_table_computes_nothing(tmp_path):
    folder = copy_board(tmp_path, "tree")
    ctx = context(folder, toml_of(folder).replace('supply = ["J3.1"]', 'supply = ["J3.7"]'))
    assert not ctx.cases() and "J3.7" in ctx.merged["tree"]["errors"][0]
    assert run_check(ctx, "current.tree").status == "fail"


def test_without_tables_there_is_no_tree(tmp_path):
    folder = copy_board(tmp_path, "tree")
    ctx = context(folder, "schema = 1\n")
    assert ctx.merged["tree"] == power_tree.empty() and ctx.missing(["currents"]) == ["currents"]
    assert run_check(ctx, "current.tree").status == "info"
