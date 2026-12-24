"""The voltage budget, the power tree and the power of a series resistor against the same circuit solved by ngspice.
The netlists are written here from the dimensions of the boards, not from what Cuprum read. accuracy.py runs these groups."""
import re
import subprocess
from pathlib import Path

from boardgen.cases import _P, _toml, budget_dims, tree_dims
from boardgen.project import write_libs
from boards_common import copy_board, load_env, run_check

AGAINST = "ngspice"
TOL = 3.0               # % of a copper drop: ngspice gets rho L / (w t), as the other DC rows
ARITHMETIC_TOL = 0.1    # % where both solve the same lumped circuit


def operating_point(folder, deck, wanted):
    """[value] of the expressions `wanted` at the operating point of the netlist `deck`."""
    path = Path(folder) / "deck.cir"
    path.write_text("validation\n" + deck + ".control\nop\n" + "".join(f"let v{i} = {e}\nprint v{i}\n" for i, e in enumerate(wanted))
                    + ".endc\n.end\n", encoding="utf-8")
    out = subprocess.run(["ngspice", "-b", str(path)], capture_output=True, text=True, timeout=60).stdout
    found = dict(re.findall(r"^v(\d+) = (\S+)", out, re.M))
    return [float(found[str(i)]) for i in range(len(wanted))]


def _budget_deck(d, ohm_per_square, sensed):
    """The board `budget`: the regulator holds its output 1 % low between its sense points (its pads without remote sense)."""
    r = lambda length, width: ohm_per_square * length / width
    sense = "senseplus,senseret" if sensed else "out,retn"
    return (f"Btarget target 0 V = {d['volts'] * (1 - d['accuracy_pct'] / 100)}\n"
            f"Breg out retn V = v(target) + v(out,retn) - v({sense})\n"
            "Vref retn 0 0\n"
            f"R1 out mid1 {r(d['l1'], d['width'])}\n"
            f"Rlink mid1 mid2 {d['ohms']}\n"
            f"R2 mid2 senseplus {r(d['sense_mm'], d['width'])}\n"
            f"R3 senseplus load {r(d['l2'] - d['sense_mm'], d['width'])}\n"
            f"Iload load loadret {d['amps']}\n"
            f"R4 loadret senseret {r(d['ground_l'] - d['sense_ground_mm'], d['ground_w'])}\n"
            f"R5 senseret retn {r(d['sense_ground_mm'], d['ground_w'])}\n")


def budget(Row, tmp):
    from cuprum.solvers import dc
    d = budget_dims()
    text = (Path(__file__).resolve().parent.parent / "boards" / "budget" / "cuprum.toml").read_text()
    for sensed, what in ((True, "with remote sense"), (False, "without remote sense")):
        toml = text if sensed else re.sub(r"^sense(_ground)? = .*\n", "", text, flags=re.M)
        ctx = load_env(copy_board(Path(tmp) / str(sensed), "budget", toml))[2]
        row = run_check(ctx, "voltage.budget").data["rows"][0]
        sheet = dc.RHO_CU * ctx.stack.rho_factor / (ctx.stack.copper_um["F.Cu"] * 1e-6)
        volts, = operating_point(tmp, _budget_deck(d, sheet, sensed), ["v(load) - v(loadret)"])
        drop = (d["volts"] - volts) * 1e3
        yield Row("Voltage budget", f"`budget` {what}: what the 5 V load loses", AGAINST, "mV", drop, row["drop_mv"], TOL)


def tree(Row, tmp):
    """Each converter draws from its input what its output takes: a buck its power over its efficiency, a linear regulator
    the same current plus its own."""
    d = tree_dims()
    v5 = d["vref"] * (1 + d["r_top"] / d["r_bot"])
    deck = (f"Vin in 0 {d['volts']}\nVsense12 in in2 0\nBbuckout five 0 V = {v5}\nVsense5 five five2 0\n"
            f"I5 five2 0 {d['load5']}\nBlin three 0 V = 3.3\nVsense3 three three2 0\nI3 three2 0 {d['load3']}\n"
            f"Blinin five2 0 I = i(Vsense3) + {d['quiescent']}\n"
            f"Bbuckin in2 0 I = v(five) * i(Vsense5) / ({d['efficiency']} * v(in2))\n")
    wanted = ["i(vsense12)", "i(vsense5)", "i(vsense3)", "v(in2) * i(vsense12) - v(five) * i(vsense5)",
              "v(five) * (i(vsense3) + " + str(d["quiescent"]) + ") - v(three) * i(vsense3)"]
    i12, i5, i3, u1, u2 = operating_point(tmp, deck, wanted)
    ctx = load_env(copy_board(Path(tmp), "tree"))[2]
    cases = {c["net"]: sum(abs(i["amps"]) for i in c["injections"] if i["amps"] > 0) for c in ctx.merged["tree"]["cases"]}
    power = ctx.merged["tree"]["power"]["main"]
    for what, unit, reference, mine in (("current into +12V", "A", i12, cases["+12V"]), ("current of +5V", "A", i5, cases["+5V"]),
                                        ("current of +3V3", "A", i3, cases["+3V3"]), ("power of U1 (buck)", "W", u1, power["U1"]["value"]),
                                        ("power of U2 (linear)", "W", u2, power["U2"]["value"])):
        yield Row("Power tree", f"`tree`: {what}", AGAINST, unit, reference, mine, ARITHMETIC_TOL)


def _series(tmp):
    """12 V, a 20 mohm resistor, 2 A after it and 0.5 A before it."""
    extra = "".join(f"\n[loads.{name}]\nsupply = [\"{pad}.1\"]\nground = [\"J2.1\"]\namps = {amps}\n"
                    for name, pad, amps in (("after", "J3", 2.0), ("before", "J4", 0.5)))
    p = _P("series", 60, 40, toml=_toml('\n[sources.input]\nsupply = ["J1.1"]\nground = ["J2.1"]\nvolts = 12\n' + extra))
    pad = "TestPad_Rect_3x3mm"
    for ref, net, x, y in (("J1", "/IN", 8, 10), ("J2", "GND", 8, 30), ("J3", "/OUT", 50, 10), ("J4", "/IN", 8, 20)):
        p.add(ref, "Conn_01x01", pad, net.strip("/"), x, y, nets={"1": net})
    p.add("R3", "R", "R_2512_6332Metric", "20m 3W", 30, 10, nets={"1": "/IN", "2": "/OUT"})
    p.track("/IN", "F.Cu", [(8, 10), p.parts["R3"].pad_xy(1)], 2.0)
    p.track("/IN", "F.Cu", [(8, 10), (8, 20)], 1.0)
    p.track("/OUT", "F.Cu", [p.parts["R3"].pad_xy(2), (50, 10)], 2.0)
    p.zone("GND", "B.Cu", [(2, 2), (58, 2), (58, 38), (2, 38)])
    p.write(Path(tmp))
    write_libs(Path(tmp), {pad, "R_2512_6332Metric"})
    return Path(tmp) / "series"


def resistors(Row, tmp):
    from cuprum.checks.thermal_data import part_rows
    ctx = load_env(_series(tmp))[2]
    mine = next(r["power"].value for r in part_rows(ctx, "main")[0] if r["ref"] == "R3")
    watts, = operating_point(tmp, "V1 in 0 12\nR3 in out 0.02\nIafter out 0 2\nIbefore in 0 0.5\n", ["v(in,out) * v(in,out) / 0.02"])
    yield Row("Resistor power", "20 mohm in series with a 2 A load", AGAINST, "W", watts, mine, ARITHMETIC_TOL)


NOTES = """
## Circuits against ngspice

`tests/validation/spice.py` writes the netlist of each board from its dimensions: rho L / (w t) for the copper strips,
behavioural sources for the regulators. It checks the arithmetic and the bookkeeping of the budget and the power tree, with
the same assumptions (converter efficiency, currents as declared). The power of a resistor is I² R of the current declared
or propagated through it; a resistor that only has a voltage across it (from a rail to ground) gets no power at all.
"""


def groups(Row):
    """{name: group(tmp)} for accuracy.py; none without ngspice."""
    def bind(f):
        return lambda tmp: f(Row, tmp)
    return {f"spice_{f.__name__}": bind(f) for f in (budget, tree, resistors)}
