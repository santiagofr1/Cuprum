"""A resistor between a rail and ground takes V²/R in the parts checks without a declared current (#168)."""
import pytest

from phase5_common import check, make_env
from cuprum.checks.thermal_data import part_rows

ENV = '[environment]\nambient_c = 25\n\n[nets."+12V"]\nkind = "power"\nv_max = 12\n\n[nets.GND]\nkind = "ground"\n'


def resistor(tmp_path, toml, value="100", nets=("+12V", "GND")):
    ctx = make_env(tmp_path, toml)[2]
    ref = next(r for r, p in ctx.inferred.parts.items() if p.role == "resistor" and len(p.pins) == 2)
    part = ctx.inferred.parts[ref]
    part.value, part.num = value, float(value)
    part.pins = [(pin, net) for (pin, _), net in zip(part.pins, nets)]
    return ctx, ref, part


def row(ctx, ref):
    return next((r for r in part_rows(ctx, "main")[0] if r["ref"] == ref), None)


def test_v_squared_over_r_without_a_declared_current(tmp_path):
    ctx, ref, _ = resistor(tmp_path, ENV)
    power = row(ctx, ref)["power"]
    assert power.value == pytest.approx(12 ** 2 / 100) and power.source == "inferred"
    assert "12 V" in power.why and "+12V" in power.why
    res = check(ctx, "parts.resistors")
    finding = next(f for f in res.findings if f.where["refs"] == [ref])
    assert {"what": "v_max of +12V", "source": "declared"} in finding.provenance


def test_a_declared_current_is_not_counted_twice(tmp_path):
    ctx = resistor(tmp_path, ENV)[0]
    ref = next(r for r, p in ctx.inferred.parts.items() if p.role == "resistor" and len(p.pins) == 2)
    pads = [p["id"] for p in ctx.facts["pads"] if p["ref"] == ref]
    toml = ENV + (f'\n[[currents]]\nname = "r"\nnet = "+12V"\ninjections = [{{ pad = "{pads[0]}", amps = 0.01 }}, '
                  f'{{ pad = "{pads[1]}", amps = -0.01 }}]\n')
    ctx, ref, _ = resistor(tmp_path / "again", toml)
    assert row(ctx, ref)["power"].value == pytest.approx(0.01 ** 2 * 100)


@pytest.mark.parametrize("toml, nets", [('[nets."+12V"]\nkind = "signal"\nv_max = 12\n', ("+12V", "GND")),
                                        (ENV, ("+12V", "+12V"))])
def test_without_a_rail_and_a_ground_nothing_changes(tmp_path, toml, nets):
    ctx, ref, _ = resistor(tmp_path, toml, nets=nets)
    assert row(ctx, ref) is None


def test_a_rail_of_unknown_voltage_changes_nothing(tmp_path):
    ctx, ref, _ = resistor(tmp_path, '[nets.VRAIL]\nkind = "power"\n', nets=("VRAIL", "GND"))
    assert row(ctx, ref) is None


def test_a_part_that_is_not_fitted_takes_nothing(tmp_path):
    ctx, ref, part = resistor(tmp_path, ENV)
    part.dnp = True
    assert row(ctx, ref) is None


def test_a_rail_resistor_is_a_heat_source_on_its_own(tmp_path):
    """Without any current case or declared power the heat checks can still run."""
    ctx = make_env(tmp_path, '[environment]\nambient_c = 25\n')[2]
    assert not ctx.has("heat")
    net = ctx.netlist.components
    ref = next(r for r, p in ctx.inferred.parts.items() if p.role == "resistor" and len(p.pins) == 2 and r in net)
    pins = ctx.netlist.pins_of(ref)
    rail, ground = [pins[k][0] for k in sorted(pins)]
    ctx = make_env(tmp_path / "again", f'[nets."{rail}"]\nkind = "power"\nv_max = 5\n\n[nets."{ground}"]\nkind = "ground"\n')[2]
    assert ctx.has("heat")
