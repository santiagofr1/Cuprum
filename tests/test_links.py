"""Series links between nets (#40): inference, the solve of the groups they join, and the Load board described by a tree."""
import pytest
from boards_common import copy_board, load_env, run_check

from cuprum import config, power_tree
from cuprum.model import circuit
from cuprum.model.circuit import Link, Load, Regulator, Source, Terminal
from cuprum.schematic import Component, Netlist, Node

T = lambda net, *pads: Terminal(net, pads)


def by_net(solution):
    return {c.net: c.pads for c in solution.cases}


def conserved(solution):
    assert solution.cases
    for c in solution.cases:
        assert sum(c.pads.values()) == pytest.approx(0, abs=1e-9), (c.net, c.pads)


def link(ref, a, b, ohms=None):
    return Link(ref, T(a, f"{ref}.1"), T(b, f"{ref}.2"), ohms)


def amps(solution, ref):
    return solution.flows["main", "link", ref].amps_in


def watts(solution, ref):
    return solution.flows["main", "link", ref].watts


def supply(load=2.0, ground="G"):
    return [Source("in", T("IN", "J1.1"), T("G", "J1.2"), 12.0)], [Load("x", T("OUT", "J2.1"), T(ground, "J2.2"), load)]


def test_a_chain_is_one_solve():
    """A fuse without resistance, a 10 mohm shunt and a linear regulator behind them."""
    sources = [Source("in", T("IN", "J1.1"), T("G", "J1.2"), 12.0)]
    u1 = Regulator("U1", "linear", T("SNS", "U1.3"), T("3", "U1.2"), T("G", "U1.1"), volts=3.3, quiescent_a=0.01)
    loads = [Load("x", T("3", "J2.1"), T("G", "J2.2"), 2.0), Load("mid", T("FUSED", "J3.1"), T("G", "J3.2"), 0.5)]
    got = circuit.solve(sources, [u1], loads, [link("F1", "IN", "FUSED"), link("R1", "SNS", "FUSED", 0.01)])
    conserved(got)
    assert not got.errors and not got.problems
    nets = by_net(got)
    assert nets["IN"] == pytest.approx({"J1.1": 2.51, "F1.1": -2.51})
    assert nets["FUSED"] == pytest.approx({"F1.2": 2.51, "J3.1": -0.5, "R1.2": -2.01})
    assert nets["SNS"] == pytest.approx({"R1.1": 2.01, "U1.3": -2.01})
    assert nets["G"]["J1.2"] == pytest.approx(-2.51)
    assert amps(got, "F1") == pytest.approx(2.51) and watts(got, "F1") is None
    assert watts(got, "R1") == pytest.approx(2.01 ** 2 * 0.01)
    assert got.flows["main", "regulator", "U1"].watts == pytest.approx(12 * 2.01 - 3.3 * 2.0)


def test_parallel_links_share_by_resistance():
    sources, loads = supply(4.0)
    got = circuit.solve(sources, [], loads, [link("R1", "IN", "OUT", 0.01), link("R2", "IN", "OUT", 0.03)])
    conserved(got)
    assert amps(got, "R1") == pytest.approx(3.0) and amps(got, "R2") == pytest.approx(1.0)
    assert watts(got, "R1") == pytest.approx(0.09) and watts(got, "R2") == pytest.approx(0.03)


@pytest.mark.parametrize("ohms,expected", [((0.0, 0.0), (2.0, 2.0)), ((0.0, 0.01), (4.0, 0.0))])
def test_zero_ohm(ohms, expected):
    sources, loads = supply(4.0)
    got = circuit.solve(sources, [], loads, [link(f"R{i + 1}", "IN", "OUT", r) for i, r in enumerate(ohms)])
    conserved(got)
    assert (amps(got, "R1"), amps(got, "R2")) == pytest.approx(expected, abs=1e-9)
    assert watts(got, "R1") == 0 and not got.problems


def test_a_bridge_network_adds_up():
    """A loop with a tail: the tail needs no resistance, the loop (1 ohm against 1 + 2 ohm) does."""
    sources, loads = supply(4.0)
    links = [link("R1", "IN", "M", 1.0), link("R2", "M", "OUT", 2.0), link("R3", "IN", "N", 1.0), link("F1", "OUT", "END")]
    links.append(link("R4", "N", "OUT", 0.0))
    loads[0].supply = T("END", "J2.1")
    got = circuit.solve(sources, [], loads, links)
    conserved(got)
    assert amps(got, "F1") == pytest.approx(4.0) and amps(got, "R1") == pytest.approx(1.0) and amps(got, "R3") == pytest.approx(3.0)


def test_parallel_paths_need_every_resistance():
    sources, loads = supply(4.0)
    got = circuit.solve(sources, [], loads, [link("R1", "IN", "OUT", 0.01), link("F1", "IN", "OUT")])
    assert not {"IN", "OUT"} & set(by_net(got)) and amps(got, "R1") is None
    assert any("resistance of F1 is unknown" in p for p in got.problems)
    assert by_net(got)["G"] == pytest.approx({"J1.2": -4.0, "J2.2": 4.0})      # what returns is known all the same


def test_two_grounds_joined_by_a_link():
    sources, loads = supply(2.0, ground="AGND")
    got = circuit.solve(sources, [], loads, [link("F1", "IN", "OUT"), link("R1", "AGND", "G", 0.0)])
    conserved(got)
    assert not got.problems and by_net(got)["AGND"] == pytest.approx({"J2.2": 2.0, "R1.1": -2.0})
    assert by_net(got)["G"] == pytest.approx({"R1.2": 2.0, "J1.2": -2.0})


def test_wrong_links_are_errors():
    sources, loads = supply()
    got = circuit.solve(sources, [], loads, [link("R1", "IN", "OUT"), link("R2", "OUT", "G", 0.0)])
    assert any("R1, R2" in e and "ground net" in e for e in got.errors) and "IN" not in by_net(got)
    got = circuit.solve(sources, [], loads, [link("R1", "IN", "OUT"), link("R3", "OUT", "GNDX")], ["GNDX"])
    assert any("ground net (GNDX)" in e for e in got.errors)
    sources.append(Source("usb", T("USB", "J9.1"), T("G", "J9.2"), 5.0))
    got = circuit.solve(sources, [], loads, [link("R1", "IN", "OUT"), link("R2", "USB", "OUT")])
    assert any("Two supplies on nets IN, OUT, USB (in, usb)" in e for e in got.errors)


# ---------------------------------------------------------------------------------------------- what the schematic says
def board(parts):
    """power_tree._Board of parts {ref: (value, [net of each pad], fields, dnp)}."""
    nl, pads = Netlist(), []
    for ref, (value, nets, *more) in parts.items():
        fields, dnp = (*more, {}, False)[:2]
        nl.components[ref] = Component(ref, value, "", "", "", "", fields, dnp=dnp)
        for i, net in enumerate(nets, 1):
            nl.nets.setdefault(net, []).append(Node(ref, str(i), "", "passive"))
            pads.append({"id": f"{ref}.{i}", "net": net})
    return power_tree._Board({"pads": pads}, nl, None)


def test_what_is_a_link():
    b = board({"R1": ("0R", ["A", "B"]), "R2": ("0.02 3W", ["B", "C"]), "R3": ("10", ["C", "D"]),
               "F1": ("2A", ["D", "A"]), "FB1": ("600R", ["A", "E"], {"Cuprum_R": "50m"}), "FB2": ("600R", ["E", "F"]),
               "R4": ("0", ["A", "Z"], {}, True), "L1": ("10u", ["A", "Y"]), "R5": ("10m", ["A", "s1", "s2", "H"]),
               "R6": ("0R", ["Q", "W"])})
    nets = {"A"}
    found, many = power_tree._links(b, {}, nets)
    assert {l.ref: l.ohms for l in found} == {"R1": 0.0, "R2": 0.02, "F1": None, "FB1": 0.05, "FB2": None}
    assert many == ["R5"] and nets == {"A", "B", "C", "D", "E", "F"}
    assert {l.ref for l in power_tree._links(b, {"R1": None}, {"A"})[0]} == {"F1", "FB1", "FB2"}       # without R1, B is not reached


# ---------------------------------------------------------------------------------------------- the Load board
# The two MOSFETs are the load of the 60 V input, each returning through its shunt; 12 V enters through D10 and feeds the
# fan (switched to ground by Q3), the op-amp and the buck; 5 V goes on through FB1 to the linear regulator.
TREE = '''schema = 1

[sources.dut]
supply = ["J1.2"]
ground = ["J1.3"]
volts = 60

[sources.aux]
supply = ["J2.2"]
ground = ["J2.1"]
volts = 12

[links.D10]

[links.Q3]
a = ["Q3.3"]
b = ["Q3.2"]

[regulators.U16]
efficiency = 0.9

[regulators.U5]
quiescent_a = 0.005
'''
LOADS = (("q1", "Q1.2", "Q1.3", 7.25), ("q2", "Q2.2", "Q2.3", 7.25), ("fan", "J11.1", "J11.2", 0.2),
         ("opamp", "U1.8", "U1.4", 0.01), ("cable", "J10.1", "J10.2", 0.3), ("comparator", "U7.8", "U7.4", 0.01),
         ("adc", "U3.8", "U3.3", 0.01), ("monitor", "U2.3", "U2.2", 0.01))


def test_load_board(tmp_path):
    folder = copy_board(tmp_path, "Load")
    text = TREE + "".join(f'\n[loads.{n}]\nsupply = ["{s}"]\nground = ["{g}"]\namps = {a}\n' for n, s, g, a in LOADS)
    (folder / "cuprum.toml").write_text(text)
    ctx = load_env(folder)[2]
    tree = ctx.merged["tree"]
    assert not tree["errors"] and not tree["problems"], tree
    # by hand: 3.3 V takes 10 + 10 mA, the linear regulator 5 more; the buck gives that, the cable and the comparator
    linear_in = 0.02 + 0.005
    buck_out = 0.3 + 0.01 + linear_in                              # 335 mA
    v5 = 5.014                                                     # 0.925 V x (1 + 44k2 / 10k), to the millivolt
    buck_in = v5 * buck_out / (0.9 * 12)                           # 155.5 mA
    d10 = buck_in + 0.2 + 0.01
    near = lambda v: pytest.approx(v, abs=1e-9)
    cases = {c.net: {i.label: i.amps for i in c.injections} for c in ctx.cases()}
    assert cases["/V_Load"] == near({"J1.2": 14.5, "Q1.2": -7.25, "Q2.2": -7.25})
    assert cases["/SP1"] == near({"Q1.3": 7.25, "R5.1": -7.25})
    assert cases["/SP2"] == near({"Q2.3": 7.25, "R41.1": -7.25})
    assert cases["Net-(D10-A)"] == near({"J2.2": d10, "D10.2": -d10})
    assert cases["+12V"] == near({"D10.1": d10, "J11.1": -0.2, "U1.8": -0.01, "U16.2": -buck_in})
    assert cases["/FAN_SW"] == near({"J11.2": 0.2, "Q3.3": -0.2})
    assert cases["Net-(U16-SW)"] == near({"U16.3": buck_out, "L1.1": -buck_out})
    assert cases["+5V"] == near({"L1.2": buck_out, "J10.1": -0.3, "U7.8": -0.01, "FB1.1": -linear_in})
    assert cases["+5VA"] == near({"FB1.2": linear_in, "U5.3": -linear_in})
    assert cases["+3.3V"] == near({"U5.2": 0.02, "U3.8": -0.01, "U2.3": -0.01})
    buck_gnd = (buck_in - buck_out) / 2
    assert cases["GND"] == near({"J1.3": -14.5, "J2.1": -d10, "R5.2": 7.25, "R41.2": 7.25, "Q3.2": 0.2, "U1.4": 0.01,
                                 "J10.2": 0.3, "U7.4": 0.01, "U3.3": 0.01, "U2.2": 0.01, "U5.1": 0.005,
                                 "U16.4": buck_gnd, "U16.9": buck_gnd})
    assert set(cases) == {"/V_Load", "/SP1", "/SP2", "Net-(D10-A)", "+12V", "/FAN_SW", "Net-(U16-SW)", "+5V", "+5VA",
                          "+3.3V", "GND"}
    for net, pads in cases.items():
        assert sum(pads.values()) == near(0), net

    nodes = {n["id"]: n for n in tree["nodes"]}
    assert {i for i in nodes if i.startswith("link:")} == {"link:D10", "link:Q3", "link:FB1", "link:R5", "link:R41"}
    assert nodes["link:D10"]["parent"] == "source:aux" and nodes["regulator:U16"]["parent"] == "link:D10"
    assert nodes["link:FB1"]["parent"] == "regulator:U16" and nodes["regulator:U5"]["parent"] == "link:FB1"
    assert nodes["link:R5"]["ground"] and nodes["link:R5"]["watts"]["main"] == near(7.25 ** 2 * 0.02)
    assert nodes["link:FB1"]["watts"]["main"] is None and "unknown" in nodes["link:FB1"]["why"]
    assert run_check(ctx, "current.tree").status == "pass"

    from cuprum.checks.thermal_data import part_rows
    rows = {r["ref"]: r["power"] for r in part_rows(ctx, "main")[0]}
    for ref in ("R5", "R41"):
        assert rows[ref].value == near(1.05125) and "power tree" in rows[ref].why

    # a declared power wins, and a disabled link is not followed
    (folder / "cuprum.toml").write_text(text + "\n[parts.R5]\npower_w = 2\n\n[links.FB1]\nenabled = false\n")
    ctx = load_env(folder)[2]
    assert {r["ref"]: r["power"].value for r in part_rows(ctx, "main")[0]}["R5"] == 2
    assert any("+5VA" in p and "nothing feeds it" in p for p in ctx.merged["tree"]["problems"])
    assert "+5VA" not in {c.net for c in ctx.cases()}


def test_saving_is_strict():
    pads = {"J1.1": "A", "J1.2": "B", "R1.1": "A", "R1.2": "B"}
    ctx = config.Ctx(["A", "B"], ["F.Cu"], pads.get, None, {"J1", "R1"})
    body = {"links": {"R1": {"a": ["R1.1"], "b": ["J1.1"], "ohms": -1}, "J1": {"a": ["J1.1"]}, "R9": {},
                      "x": {"enabled": "no"}}}
    _, errors = config.validate(body, ctx)
    assert sorted(e["path"] for e in errors) == ["links.J1.b", "links.R1.b", "links.R1.ohms", "links.R9", "links.x",
                                                 "links.x.enabled"]
    declared, errors = config.validate({"links": {"R1": {"ohms": 0, "enabled": True}}}, ctx)
    assert not errors and declared.links["R1"].ohms == 0
