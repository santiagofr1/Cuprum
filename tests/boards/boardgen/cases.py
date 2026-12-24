"""The small boards: one function per case, each returning a Project; EXPECTED holds the value each one must give.

Every defect has a healthy twin `<name>_ok`. Copper is 70 um and declared in cuprum.toml unless a case says otherwise.
"""
RHO = 1.72e-8          # ohm m at 20 C, the constant of cuprum/solvers/dc.py (RHO_CU)
CU_UM = 70.0
STACKUP = {"copper_um": CU_UM, "board_mm": 1.6}
HEADER = "PinHeader_1x02_P2.54mm_Vertical"


def _toml(extra=""):
    return 'schema = 1\n\n[environment]\ncopper_um = { "F.Cu" = 70, "B.Cu" = 70 }\n' + extra


def _net(name, **kv):
    items = "\n".join(f"{k} = {v if not isinstance(v, str) else chr(34) + v + chr(34)}" for k, v in kv.items())
    return f'\n[nets."{name}"]\n{items}\n'


def _case(name, net, injections, scenario=None):
    inj = ", ".join(f'{{ pad = "{p}", amps = {a:g} }}' for p, a in injections)
    return f'\n[[currents]]\nname = "{name}"\nnet = "{net}"\ninjections = [ {inj} ]\n'


def _box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _P(name, w, h, **kw):
    from .project import Project
    return Project(name, _box(0, 0, w, h), **kw)


# ---------------------------------------------------------------------------------------------- clearance
def clearance_dims(ok=False):
    return dict(gap=0.25 if ok else 0.10, width=0.3, volts=60.0)


def _clearance(name, ok):
    d = clearance_dims(ok)
    p = _P(name, 60, 30, clearance=0.09 if not ok else 0.15, toml=_toml(_net("/A", v_max=d["volts"])))
    p.add("J1", "Conn_01x02", HEADER, "IN", 10, 10, nets={"1": "/A", "2": "GND"})
    p.add("J2", "Conn_01x02", HEADER, "OUT", 50, 10, nets={"1": "/A", "2": "GND"})
    half = (d["width"] + d["gap"]) / 2
    ya, yb, ym = 10 + 1.27 - half, 10 + 1.27 + half, 11.27
    # both tracks run side by side between 45 degree bends; the gap between their edges is `gap`
    a, b = ym - half - 10, 12.54 - (ym + half)
    p.track("/A", "F.Cu", [(10, 10), (13, 10), (13 + (ya - 10), ya), (47 - (ya - 10), ya), (47, 10), (50, 10)])
    p.track("GND", "F.Cu", [(10, 12.54), (13, 12.54), (13 + (12.54 - yb), yb), (47 - (12.54 - yb), yb), (47, 12.54), (50, 12.54)])
    return p


def clearance():
    return _clearance("clearance", False)


def clearance_ok():
    return _clearance("clearance_ok", True)


def clearance_expected():
    return dict(required_mm=0.13, gap_mm=clearance_dims()["gap"], ok_gap_mm=clearance_dims(True)["gap"])


# ---------------------------------------------------------------------------------------------- no_volts
def _no_volts(name, ok):
    toml = _toml(_net("/PA", v_max=12) + _net("/PB", v_max=12)) if ok else _toml()
    p = _P(name, 50, 40, toml=toml)
    p.add("J1", "Conn_01x04", "TerminalBlock_1x04_P5.08mm", "IN", 10, 8, nets={"1": "/PA", "2": "/PB", "3": "GND", "4": "GND"})
    p.add("R1", "R", "R_0805_2012Metric", "10k", 14.5, 22, nets={"1": "/PA", "2": "/PB"})
    x1, x2 = 10, 15.08
    p.track("/PA", "F.Cu", [(x1, 8), (x1, 14), (13.6, 17.6), (13.6, 22)], 1.0)
    p.track("/PB", "F.Cu", [(x2, 8), (x2, 18.0), (15.4, 18.32), (15.4, 22)], 1.0)
    p.autoroute = True
    return p


def no_volts():
    return _no_volts("no_volts", False)


def no_volts_ok():
    return _no_volts("no_volts_ok", True)


# ---------------------------------------------------------------------------------------------- hv_resistor
def _hv(name, ok):
    volts = 60.0 if ok else 3.3
    p = _P(name, 60, 30, toml=_toml(_net("/TAP", v_max=volts)))
    p.add("J1", "Conn_01x02", HEADER, "HV", 10, 8, nets={"1": "+60V", "2": "GND"})
    p.add("R1", "R", "R_0805_2012Metric", "10k", 30, 8, nets={"1": "+60V", "2": "/TAP"})
    p.add("J2", "Conn_01x02", HEADER, "TAP", 50, 8, nets={"1": "/TAP", "2": "GND"})
    p.track("+60V", "F.Cu", [(10, 8), (29.0875, 8)])
    p.track("/TAP", "F.Cu", [(30.9125, 8), (50, 8)])
    p.track("GND", "F.Cu", [(10, 10.54), (50, 10.54)])
    return p


def hv_resistor():
    return _hv("hv_resistor", False)


def hv_resistor_ok():
    return _hv("hv_resistor_ok", True)


# ---------------------------------------------------------------------------------------------- kelvin
def kelvin_dims(ok=False):
    return dict(strip_w=5.0, tap_mm=1.0 if ok else 10.0, amps=10.0, shunt_ohm=0.02)


def _kelvin(name, ok):
    d = kelvin_dims(ok)
    sw = d["strip_w"]
    cy = 30.0
    p = _P(name, 110, 60, toml=_toml(_case("HI", "/HI", [("J1.1", d["amps"]), ("R1.1", -d["amps"])]) +
                                      _case("GND return", "GND", [("R1.2", d["amps"]), ("J2.1", -d["amps"])])))
    p.add("J1", "Conn_01x01", "TestPad_Rect_1x5mm", "IN", 10.5, cy, nets={"1": "/HI"})
    p.add("R1", "R", "R_2512_6332Metric", "0.02", 30, cy, nets={"1": "/HI", "2": "GND"})
    p.add("J2", "Conn_01x01", "TestPad_Rect_1x5mm", "OUT", 100.5, cy, nets={"1": "GND"})
    r1x1, r1x2 = 30 - 2.8, 30 + 2.8   # centres of the shunt pads
    p.zone("/HI", "F.Cu", [(11, cy - sw / 2), (r1x1 + 0.5, cy - sw / 2), (r1x1 + 0.5, cy + sw / 2), (11, cy + sw / 2)], connect="solid",
           name="HI")
    p.zone("GND", "F.Cu", [(r1x2 - 0.5, cy - sw / 2), (100, cy - sw / 2), (100, cy + sw / 2), (r1x2 - 0.5, cy + sw / 2)], connect="solid",
           name="GND strip")
    # sense resistors sit above the strip with one pad on the copper: R2 on the shunt pad of the high side
    r2 = p.add("R2", "R", "R_0805_2012Metric", "1k", 0, 0, rot=90, nets={"1": "/HI", "2": "/SENSE_IN"})
    r3 = p.add("R3", "R", "R_0805_2012Metric", "1k", 0, 0, rot=90, nets={"1": "GND", "2": "/SENSE_REF"})
    # the high side tap is a straight wire from above onto the shunt pad
    r2.x, r2.y = r1x1 - r2.pad_xy("1")[0], cy - 10 - r2.pad_xy("1")[1]
    p.track("/HI", "F.Cu", [(r1x1, cy - 10), (r1x1, cy)], 0.3)
    if ok:      # the same for the low side
        r3.x, r3.y = r1x2 - r3.pad_xy("1")[0], cy - 10 - r3.pad_xy("1")[1]
        p.track("GND", "F.Cu", [(r1x2, cy - 10), (r1x2, cy)], 0.3)
    else:       # tap_mm down the strip, from the edge of the shunt pad, with one pad of R3 on the copper
        r3.x, r3.y = r1x2 + 0.7 + d["tap_mm"] - r3.pad_xy("1")[0], cy - sw / 2 + 0.6 - r3.pad_xy("1")[1]
    p.add("U1", "OPA2188", "SOIC-8_3.9x4.9mm_P1.27mm", "OPA2188", 60, 48,
          nets={"1": "nc", "2": "/SENSE_REF", "3": "/SENSE_IN", "4": "GND", "5": "nc", "6": "nc", "7": "nc", "8": "+5V"})
    p.autoroute = True
    return p


def kelvin():
    return _kelvin("kelvin", False)


def kelvin_ok():
    return _kelvin("kelvin_ok", True)


def kelvin_expected():
    """Error of the low side tap as a fraction of the shunt drop: rho * L / (w * t) * I over I * R."""
    d = kelvin_dims()
    err = RHO * d["tap_mm"] * 1e-3 / (d["strip_w"] * 1e-3 * CU_UM * 1e-6) * d["amps"]
    return dict(fraction=err / (d["amps"] * d["shunt_ohm"]), error_mv=err * 1e3, tolerance=0.10, ok_limit=0.005)


# ---------------------------------------------------------------------------------------------- flyback
def _flyback(name, ok):
    extra = _net("/SW", v_max=12, **({"moves_with": "+12V"} if ok else {}))
    p = _P(name, 50, 40, toml=_toml(extra))
    p.add("J1", "Conn_01x02", HEADER, "12V", 10, 8, nets={"1": "+12V", "2": "GND"})
    p.add("J2", "Conn_01x02", HEADER, "SW", 40, 8, nets={"1": "/SW", "2": "GND"})
    p.add("D1", "D_Schottky", "D_DO-41_SOD81_P10.16mm_Horizontal", "1N5819", 15, 20, nets={"1": "+12V", "2": "/SW"})
    p.add("C1", "C", "C_0603_1608Metric", "100n", 30, 30, nets={"1": "+12V", "2": "/SW"})
    p.autoroute = True
    return p


def flyback():
    return _flyback("flyback", False)


def flyback_ok():
    return _flyback("flyback_ok", True)


def flyback_expected():
    return dict(volts=12.0, ok_volts=0.0)


# ---------------------------------------------------------------------------------------------- multi_unit
def _multi(name, ok):
    p = _P(name, 50, 40, toml=_toml())
    p.add("U1", "LM393", "SOIC-8_3.9x4.9mm_P1.27mm", "LM393", 30, 20, variant=0 if ok else 1,
          nets={"1": "/OA", "2": "/IA", "3": "/RA", "4": "GND", "5": "/RA", "6": "/IB", "7": "/OB", "8": "+5V"})
    p.add("J1", "Conn_01x04", "TerminalBlock_1x04_P5.08mm", "IN", 8, 6, nets={"1": "/IA", "2": "/RA", "3": "/IB", "4": "GND"})
    p.add("J2", "Conn_01x04", "TerminalBlock_1x04_P5.08mm", "OUT", 8, 34, nets={"1": "/OA", "2": "/OB", "3": "+5V", "4": "GND"})
    p.autoroute = True
    return p


def multi_unit():
    return _multi("multi_unit", False)


def multi_unit_ok():
    return _multi("multi_unit_ok", True)


# ---------------------------------------------------------------------------------------------- corners
def _corners(name, ok):
    p = _P(name, 50, 40, toml=_toml())
    p.add("J1", "Conn_01x02", HEADER, "IN", 10, 10, nets={"1": "/N1", "2": "/N2"})
    p.add("J2", "Conn_01x01", "TestPad_Rect_1.5x1.5mm", "O1", 30, 20, nets={"1": "/N1"})
    if ok:
        p.add("J3", "Conn_01x01", "TestPad_Rect_1.5x1.5mm", "O2", 26, 24.54, nets={"1": "/N2"})
        p.track("/N1", "F.Cu", [(10, 10), (28, 10), (30, 12), (30, 20)])
        p.track("/N2", "F.Cu", [(10, 12.54), (24, 12.54), (26, 14.54), (26, 24.54)])
    else:
        p.add("J3", "Conn_01x01", "TestPad_Rect_1.5x1.5mm", "O2", 14, 16.54, nets={"1": "/N2"})
        p.track("/N1", "F.Cu", [(10, 10), (30, 10), (30, 20)])             # one 90 degree corner
        p.track("/N2", "F.Cu", [(10, 12.54), (22, 12.54), (14, 16.54)])    # one acute angle: 26.6 degrees between the legs
    return p


def corners():
    return _corners("corners", False)


def corners_ok():
    return _corners("corners_ok", True)


# ---------------------------------------------------------------------------------------------- stackup
def _stackup(name, ok):
    p = _P(name, 40, 30, toml=None if ok else _toml(), stackup=STACKUP if ok else None)
    p.add("J1", "Conn_01x02", HEADER, "IN", 10, 10, nets={"1": "/N", "2": "GND"})
    p.add("R1", "R", "R_0805_2012Metric", "1k", 25, 10, nets={"1": "/N", "2": "GND"})
    p.autoroute = True
    return p


def stackup():
    return _stackup("stackup", False)


def stackup_ok():
    return _stackup("stackup_ok", True)


# ---------------------------------------------------------------------------------------------- strip and plane
def strip_dims():
    return dict(length=100.0, width=10.0, pad=1.0, amps=10.0)


def _bar(name, length, width, pad, amps, net, margin=5.0):
    x0 = y0 = margin
    p = _P(name, length + 2 * pad + 2 * margin, width + 2 * margin,
           toml=_toml(_case(name, net, [("J1.1", amps), ("J2.1", -amps)])))
    fp = f"TestPad_Rect_{pad:g}x{width:g}mm"
    p.add("J1", "Conn_01x01", fp, "IN", x0 + pad / 2, y0 + width / 2, nets={"1": net})
    p.add("J2", "Conn_01x01", fp, "OUT", x0 + pad + length + pad / 2, y0 + width / 2, nets={"1": net})
    p.zone(net, "F.Cu", _box(x0 + pad, y0, x0 + pad + length, y0 + width), connect="solid", name=name)
    return p


def strip():
    d = strip_dims()
    return _bar("strip", d["length"], d["width"], d["pad"], d["amps"], "/STRIP")


def plane_dims():
    return dict(length=135.0, width=135.0, pad=0.5, amps=20.0)


def plane():
    d = plane_dims()
    return _bar("plane", d["length"], d["width"], d["pad"], d["amps"], "/PLANE")


def _drop(d):
    r = RHO * d["length"] * 1e-3 / (d["width"] * 1e-3 * CU_UM * 1e-6)
    return dict(drop_mv=r * d["amps"] * 1e3, loss_w=r * d["amps"] ** 2, ohms=r)


def strip_expected():
    return _drop(strip_dims())


def plane_expected():
    return _drop(plane_dims())


# ---------------------------------------------------------------------------------------------- heat
def heat_dims():
    return dict(board=60.0, pour=30.0, pad=5.0, watts=1.0)


def heat():
    """1 W in a 5 x 5 mm pad at the centre of a 30 x 30 mm pour, over a full ground plane on the other side and no vias."""
    d = heat_dims()
    c, half = d["board"] / 2, d["pour"] / 2
    p = _P("heat", d["board"], d["board"], toml=_toml(f'\n[parts.J1]\npower_w = {d["watts"]:g}\n'), stackup=STACKUP)
    p.add("J1", "Conn_01x01", f"TestPad_Rect_{d['pad']:g}x{d['pad']:g}mm", "HEAT", c, c, nets={"1": "/HEAT"})
    p.add("J2", "Conn_01x01", "TestPad_Rect_1x1mm", "SENSE", c + 10, c + 10, nets={"1": "/HEAT"})
    p.add("J3", "Conn_01x02", HEADER, "GND", 4, 4, nets={"1": "GND", "2": "GND"})
    p.zone("/HEAT", "F.Cu", _box(c - half, c - half, c + half, c + half), connect="solid", name="HEAT")
    p.zone("GND", "B.Cu", _box(0.5, 0.5, d["board"] - 0.5, d["board"] - 0.5), connect="solid", name="GND")
    return p


# ---------------------------------------------------------------------------------------------- tree
def tree_dims():
    """12 V in, a buck (MP2307, 0.925 V reference, 44k2 / 10k divider) to 5 V, a linear regulator to 3.3 V."""
    return dict(volts=12.0, vref=0.925, r_top=44.2e3, r_bot=10e3, efficiency=0.9, quiescent=0.005, load5=0.5, load3=0.3)


def tree():
    d = tree_dims()
    extra = (f'\n[sources.input]\nsupply = ["J1.1"]\nground = ["J1.2"]\nvolts = {d["volts"]:g}\n'
             f'\n[regulators.U1]\nefficiency = {d["efficiency"]:g}\n'
             f'\n[regulators.U2]\nquiescent_a = {d["quiescent"]:g}\n'
             f'\n[loads.logic5]\nsupply = ["J2.1"]\nground = ["J2.2"]\namps = {d["load5"]:g}\n'
             f'\n[loads.logic3]\nsupply = ["J3.1"]\nground = ["J3.2"]\namps = {d["load3"]:g}\n')
    p = _P("tree", 80, 50, toml=_toml(extra))
    p.add("J1", "Conn_01x02", HEADER, "12V", 8, 10, nets={"1": "+12V", "2": "GND"})
    p.add("U1", "MP2307DN", "SOIC-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.3mm", "MP2307DN", 24, 20,
          nets={"1": "nc", "2": "+12V", "3": "/SW", "4": "GND", "5": "/FB", "6": "nc", "7": "nc", "8": "nc", "9": "GND"})
    p.add("L1", "L", "L_10.4x10.4_H4.8", "10u", 42, 16, nets={"1": "/SW", "2": "+5V"})
    p.add("R1", "R", "R_0805_2012Metric", "44k2", 24, 32, nets={"1": "+5V", "2": "/FB"})
    p.add("R2", "R", "R_0805_2012Metric", "10k", 16, 32, nets={"1": "/FB", "2": "GND"})
    p.add("U2", "AMS1117-3.3", "SOT-223-3_TabPin2", "AMS1117-3.3", 58, 32, nets={"1": "GND", "2": "+3V3", "3": "+5V"})
    p.add("J2", "Conn_01x02", HEADER, "5V", 70, 10, nets={"1": "+5V", "2": "GND"})
    p.add("J3", "Conn_01x02", HEADER, "3V3", 70, 40, nets={"1": "+3V3", "2": "GND"})
    p.autoroute = True
    return p


def tree_expected():
    """The currents of each net, from the loads up, and what each regulator dissipates."""
    d = tree_dims()
    v5 = d["vref"] * (1 + d["r_top"] / d["r_bot"])
    linear_in = d["load3"] + d["quiescent"]
    buck_out = d["load5"] + linear_in
    buck_in = v5 * buck_out / (d["efficiency"] * d["volts"])
    return dict(v5=v5, i3=d["load3"], i5=buck_out, linear_in=linear_in, i12=buck_in, u1_ground=buck_in - buck_out,
                u1_watts=d["volts"] * buck_in - v5 * buck_out, u2_watts=v5 * linear_in - 3.3 * d["load3"])


# ---------------------------------------------------------------------------------------------- budget
def budget_dims():
    """A linear regulator to 5 V (U1, only in cuprum.toml) feeds a 5 A load through two 60 x 10 mm strips joined by a link
    declared as Q1, and takes it back through a 120 x 5 mm strip. J5 and J8 are remote sense points on the way."""
    return dict(volts=5.0, amps=5.0, accuracy_pct=1.0, tolerance_pct=2.0, ohms=0.005, l1=60.0, l2=60.0, width=10.0,
                ground_l=120.0, ground_w=5.0, sense_mm=20.0, sense_ground_mm=60.0, pad=1.0)


def budget():
    d = budget_dims()
    half = d["pad"] / 2
    x1, x3, xg = 6.0, 75.0, 11.0                # where the three strips start
    y, yg = 10.0, 27.5                          # their centre lines
    extra = ('\n[sources.bench]\nsupply = ["J9.1"]\nground = ["J6.1"]\nvolts = 12\n'
             f'\n[regulators.U1]\ntype = "linear"\ninput = ["J10.1"]\noutput = ["J1.1"]\nground = ["J6.1"]\n'
             f'volts = {d["volts"]:g}\naccuracy_pct = {d["accuracy_pct"]:g}\nsense = ["J5.1"]\nsense_ground = ["J8.1"]\n'
             f'\n[loads.far]\nsupply = ["J4.1"]\nground = ["J7.1"]\namps = {d["amps"]:g}\ntolerance_pct = {d["tolerance_pct"]:g}\n'
             f'\n[links.Q1]\na = ["J2.1"]\nb = ["J3.1"]\nohms = {d["ohms"]:g}\n')
    p = _P("budget", 140, 55, toml=_toml(extra))

    def pad(ref, value, x, y, w, h, net):
        p.add(ref, "Conn_01x01", f"TestPad_Rect_{w:g}x{h:g}mm", value, x, y, nets={"1": net})
    for net, x0, length, first, second in (("/VIN", x1, d["l1"], "J1", "J2"), ("/OUT", x3, d["l2"], "J3", "J4")):
        pad(first, net[1:], x0 - half, y, d["pad"], d["width"], net)
        pad(second, net[1:], x0 + length + half, y, d["pad"], d["width"], net)
        p.zone(net, "F.Cu", _box(x0, y - d["width"] / 2, x0 + length, y + d["width"] / 2), connect="solid", name=net[1:])
    pad("J5", "SENSE", x3 + d["sense_mm"], y, 1, 1, "/OUT")
    pad("J6", "GND_IN", xg - half, yg, d["pad"], d["ground_w"], "GND")
    pad("J7", "GND_LOAD", xg + d["ground_l"] + half, yg, d["pad"], d["ground_w"], "GND")
    p.zone("GND", "F.Cu", _box(xg, yg - d["ground_w"] / 2, xg + d["ground_l"], yg + d["ground_w"] / 2), connect="solid",
           name="GND strip")
    pad("J8", "SENSE_GND", xg + d["sense_ground_mm"], yg, 1, 1, "GND")
    pad("J9", "BENCH", 10, 45, 1, 1, "/IN")
    pad("J10", "U1_IN", 15, 45, 1, 1, "/IN")
    p.track("/IN", "F.Cu", [(10, 45), (15, 45)], 1.0)
    return p


def budget_expected():
    """The drops of the load from rho L / (w t), with and without remote sense."""
    d = budget_dims()
    r = lambda length, width: RHO * length * 1e-3 / (width * 1e-3 * CU_UM * 1e-6)
    amps = d["amps"]
    supply = amps * (r(d["l1"], d["width"]) + r(d["l2"], d["width"]))
    back = amps * r(d["ground_l"], d["ground_w"])
    link = amps * d["ohms"]
    accuracy = d["volts"] * d["accuracy_pct"] / 100
    sensed_supply = amps * r(d["l2"] - d["sense_mm"], d["width"])
    sensed_back = amps * r(d["ground_l"] - d["sense_ground_mm"], d["ground_w"])
    return dict(supply_mv=supply * 1e3, return_mv=back * 1e3, links_mv=link * 1e3, accuracy_mv=accuracy * 1e3,
                sensed_supply_mv=sensed_supply * 1e3, sensed_return_mv=sensed_back * 1e3,
                effective_v=d["volts"] - accuracy - supply - back - link,
                sensed_v=d["volts"] - accuracy - sensed_supply - sensed_back,
                limit_v=d["volts"] * (1 - d["tolerance_pct"] / 100))


# ---------------------------------------------------------------------------------------------- relief
def relief_dims(ok=False):
    """Two 3 x 3 mm pads take 8 A through a pour with thermal reliefs (4 spokes each); a ground pad has the pour on one side only."""
    return dict(amps=8.0, spoke=1.0 if ok else 0.3, gap=0.5, spokes=4, pad=3.0, rise=10.0)


def _relief(name, ok):
    d = relief_dims(ok)
    p = _P(name, 45, 35, toml=_toml(_case("feed", "/P", [("J1.1", d["amps"]), ("J2.1", -d["amps"])])))
    fp = f"TestPad_Rect_{d['pad']:g}x{d['pad']:g}mm"
    for ref, net, x, y in (("J1", "/P", 10, 10), ("J2", "/P", 30, 10), ("J3", "GND", 15, 25), ("J4", "GND", 30, 25)):
        p.add(ref, "Conn_01x01", fp, net.strip("/"), x, y, nets={"1": net})
    p.zone("/P", "F.Cu", _box(5, 5, 35, 15), thermal_gap=d["gap"], bridge=d["spoke"], name="P")
    # the ground pour ends 0.1 mm past the pads on three sides of J3: only the spoke towards J4 has copper to reach
    edge = d["pad"] / 2 + 0.1
    ground = _box(10, 20, 35, 30) if ok else _box(15 - edge, 25 - edge, 35, 25 + edge)
    p.zone("GND", "F.Cu", ground, thermal_gap=d["gap"], bridge=1.0, name="GND")
    return p


def relief():
    return _relief("relief", False)


def relief_ok():
    return _relief("relief_ok", True)


def relief_expected():
    """IPC-2221 of one spoke (outer layer: I = 0.048 dT^0.44 A^0.725, A in mil2) times the spokes, and the resistance of the
    spokes side by side across the gap."""
    out = {}
    for ok in (False, True):
        d = relief_dims(ok)
        mil2 = d["spoke"] / 0.0254 * CU_UM / 25.4
        allowed = d["spokes"] * 0.048 * d["rise"] ** 0.44 * mil2 ** 0.725
        ohms = RHO * d["gap"] * 1e-3 / (d["spokes"] * d["spoke"] * 1e-3 * CU_UM * 1e-6)
        out["ok_" if ok else ""] = dict(allowed=allowed, ratio=d["amps"] / allowed, ohms=ohms, drop_mv=ohms * d["amps"] * 1e3)
    return dict(**out[""], **{f"ok_{k}": v for k, v in out["ok_"].items()}, amps=relief_dims()["amps"],
                spoke=relief_dims()["spoke"], spokes=relief_dims()["spokes"])


# ---------------------------------------------------------------------------------------------- creepage
def creepage_dims(ok=False):
    """A mains net and a SELV net on the top face, `gap` mm of laminate between their 3 x 3 mm pads. The twin has a slot of
    `slot_w` x 2 `slot_half` mm halfway, wider than the 1 mm that pollution degree 2 asks for."""
    return dict(gap=4.0, pad=3.0, slot_w=1.2 if ok else 0.0, slot_half=4.0, rms=250.0, peak=354.0, mains=230.0)


def _creepage(name, ok):
    d = creepage_dims(ok)
    toml = _toml(f'''
[insulation]
pollution_degree = 2
material_group = "IIIa"
altitude_m = 2000
overvoltage_category = "II"
mains_v = {d["mains"]:g}

[barriers.mains]
a = ["/L"]
b = ["/SELV"]
insulation = "reinforced"
working_v_rms = {d["rms"]:g}
working_v_peak = {d["peak"]:g}
''')
    p = _P(name, 40, 30, toml=toml)
    fp = f"TestPad_Rect_{d['pad']:g}x{d['pad']:g}mm"
    x_l, x_s = 14.0, 14.0 + d["pad"] + d["gap"]
    for ref, net, x in (("J1", "/L", x_l), ("J2", "/SELV", x_s), ("J3", "/L", x_l - 8), ("J4", "/SELV", x_s + 8)):
        p.add(ref, "Conn_01x01", fp, net.strip("/"), x, 15, nets={"1": net})
    p.track("/L", "F.Cu", [(x_l - 8, 15), (x_l, 15)], 1.0)
    p.track("/SELV", "F.Cu", [(x_s, 15), (x_s + 8, 15)], 1.0)
    if ok:
        mid, half = (x_l + x_s) / 2, d["slot_w"] / 2
        p.cutouts.append(_box(mid - half, 15 - d["slot_half"], mid + half, 15 + d["slot_half"]))
    return p


def creepage():
    return _creepage("creepage", False)


def creepage_ok():
    return _creepage("creepage_ok", True)


def creepage_expected():
    """Reinforced, 250 V r.m.s., pollution degree 2, material group IIIa: twice 2.5 mm of creepage. 230 V mains in category
    II: 2500 V impulse, one step up 4000 V, 3 mm of clearance. With the slot the creepage goes from a corner of a pad to a
    corner of the slot, over its end and back to the other pad; the clearance stays the gap, the air crosses the slot."""
    d, ok = creepage_dims(), creepage_dims(True)
    dx = (ok["gap"] - ok["slot_w"]) / 2
    dy = ok["slot_half"] - ok["pad"] / 2
    return dict(required_creepage_mm=2 * 2.5, required_clearance_mm=3.0, creepage_mm=d["gap"], clearance_mm=d["gap"],
                ok_creepage_mm=2 * (dx * dx + dy * dy) ** 0.5 + ok["slot_w"], ok_clearance_mm=ok["gap"])


# ---------------------------------------------------------------------------------------------- routing of fast nets
def _fast(name, nets=("/CLK", "GND"), w=60, h=30, y=10):
    """A board with a two pin header at each end: `nets` on pins 1 and 2."""
    p = _P(name, w, h, toml=_toml())
    for ref, x in (("J1", 10), ("J2", w - 10)):
        p.add(ref, "Conn_01x02", HEADER, ref, x, y, nets={"1": nets[0], "2": nets[1]})
    return p


def split_dims(ok=False):
    return dict(slot=0.0 if ok else 1.0, x=30.0, depth=18.0)


def _split(name, ok):
    d = split_dims(ok)
    p = _fast(name)
    outline = _box(2, 2, 58, 28)
    if not ok:      # a slot in the ground plane, open to its top edge, under the track
        a, b = d["x"] - d["slot"] / 2, d["x"] + d["slot"] / 2
        outline = [(2, 2), (a, 2), (a, d["depth"]), (b, d["depth"]), (b, 2), (58, 2), (58, 28), (2, 28)]
    p.zone("GND", "B.Cu", outline)
    p.track("/CLK", "F.Cu", [(10, 10), (50, 10)])
    return p


def split():
    return _split("split", False)


def split_ok():
    return _split("split_ok", True)


def split_expected():
    d = split_dims()
    return dict(gap_mm=d["slot"], x=d["x"])


def plane_edge_dims(ok=False):
    return dict(width=0.3, inside=1.85 if ok else 0.2, limit=0.5, top=2.0)


def _plane_edge(name, ok):
    d = plane_edge_dims(ok)
    p = _fast(name, y=8)
    p.zone("GND", "B.Cu", _box(2, d["top"], 58, 28))
    y = d["top"] + d["inside"] + d["width"] / 2
    p.track("/CLK", "F.Cu", [(10, 8), (10 + 8 - y, y), (50 - 8 + y, y), (50, 8)], d["width"])
    return p


def plane_edge():
    return _plane_edge("plane_edge", False)


def plane_edge_ok():
    return _plane_edge("plane_edge_ok", True)


def plane_edge_expected():
    """The flat part of the track, and of each 45 degree leg what rises the last (limit - inside) mm."""
    d = plane_edge_dims()
    y = d["top"] + d["inside"] + d["width"] / 2
    return dict(length_mm=(50 - 8 + y) - (10 + 8 - y) + 2 * (d["limit"] - d["inside"]) * 2 ** 0.5)


def layer_change_dims(ok=False):
    return dict(x=30.0, y=10.0, stitch=1.5 if ok else None)


def _layer_change(name, ok):
    d = layer_change_dims(ok)
    p = _fast(name)
    for layer in ("F.Cu", "B.Cu"):
        p.zone("GND", layer, _box(2, 2, 58, 28))
    p.track("/CLK", "F.Cu", [(10, d["y"]), (d["x"], d["y"])])
    p.via("/CLK", d["x"], d["y"])
    p.track("/CLK", "B.Cu", [(d["x"], d["y"]), (50, d["y"])])
    if ok:
        p.via("GND", d["x"], d["y"] + d["stitch"])
    return p


def layer_change():
    return _layer_change("layer_change", False)


def layer_change_ok():
    return _layer_change("layer_change_ok", True)


def layer_change_expected():
    """Without the stitching via the nearest way between the planes is the ground pin of a header, 2.54 mm below pin 1."""
    d = layer_change_dims()
    return dict(nearest_mm=((d["x"] - 10) ** 2 + 2.54 ** 2) ** 0.5)


def stubs_dims(ok=False):
    return dict(test_point=2.0 if ok else 8.0, dead=0.0 if ok else 6.0, limit=3.0)


def _stubs(name, ok):
    d = stubs_dims(ok)
    p = _fast(name)
    p.add("TP1", "Conn_01x01", "TestPad_Rect_1.5x1.5mm", "CLK", 25, 10 + d["test_point"], nets={"1": "/CLK"})
    p.track("/CLK", "F.Cu", [(10, 10), (50, 10)])
    p.track("/CLK", "F.Cu", [(25, 10), (25, 10 + d["test_point"])])
    if d["dead"]:
        p.track("/CLK", "F.Cu", [(35, 10), (35, 10 - d["dead"])])
    p.track("GND", "F.Cu", [(10, 12.54), (13, 12.54), (22.46, 22), (50, 22), (50, 12.54)])
    return p


def stubs():
    return _stubs("stubs", False)


def stubs_ok():
    return _stubs("stubs_ok", True)


def stubs_expected():
    d = stubs_dims()
    return dict(test_point_mm=d["test_point"], dead_mm=d["dead"])


def pairs_dims(ok=False):
    return dict(width=0.3, gap=0.2, detour=0.0 if ok else 4.0)


def _pairs(name, ok):
    d = pairs_dims(ok)
    p = _fast(name, nets=("/D_P", "/D_N"))
    low = 11 + d["width"] + d["gap"]      # the two run at y = 11 and `low`
    into = 12.54 - low
    p.track("/D_P", "F.Cu", [(10, 10), (11, 11), (49, 11), (50, 10)])
    middle = [(25, low), (25, low + d["detour"]), (35, low + d["detour"]), (35, low)] if d["detour"] else []
    p.track("/D_N", "F.Cu", [(10, 12.54), (10 + into, low)] + middle + [(50 - into, low), (50, 12.54)])
    return p


def pairs():
    return _pairs("pairs", False)


def pairs_ok():
    return _pairs("pairs_ok", True)


def pairs_expected():
    """/D_P: 38 mm straight and two 45 degree legs of 1 mm a side; /D_N: its own legs are 1.04 mm a side, and the detour adds
    twice its depth. Uncoupled: the detour, but the first 0.2 mm down and up, where the gap is still within tolerance, and
    at each end the part of /D_N's leg more than 0.7 mm (centre to centre) from the corner (11, 11) of /D_P: at x = 10 + t,
    (1 - t)^2 + (1.54 - t)^2 > 0.7^2, t < 0.855, which is 0.855 sqrt(2) mm of leg."""
    d = pairs_dims()
    p_len = 38 + 2 * 2 ** 0.5
    n_len = (40 - 2 * 1.04) + 2 * 1.04 * 2 ** 0.5 + 2 * d["detour"]
    return dict(length_p_mm=p_len, length_n_mm=n_len, gap_mm=d["gap"], uncoupled_mm=10 + 2 * (d["detour"] - 0.2) + 2 * 0.855 * 2 ** 0.5)


# ---------------------------------------------------------------------------------------------- ground_return
def ground_return_dims():
    return dict(strip_w=5.0, sense=(40.0, 70.0), fan_x=55.0, motor_a=8.0, fan_a=2.0)


def _ground_return(name, ok):
    d = ground_return_dims()
    sw, cy = d["strip_w"], 30.0
    toml = _toml('''
[sources.input]
supply = ["J1.1"]
ground = ["J2.1"]
volts = 12

[loads.motor]
supply = ["J3.1"]
ground = ["J4.1"]
amps = %g

[loads.fan]
supply = ["J5.1"]
ground = ["J6.1"]
amps = %g
''' % (d["motor_a"], d["fan_a"]))
    p = _P(name, 110, 60, toml=toml)
    for ref, value, x, y, net in (("J1", "IN", 10.5, 10, "+12V"), ("J3", "MOTOR", 100.5, 10, "+12V"), ("J5", "FAN", d["fan_x"], 10, "+12V"),
                                  ("J2", "IN_GND", 10.5, cy, "GND"), ("J4", "MOTOR_GND", 100.5, cy, "GND"),
                                  ("J6", "FAN_GND", d["fan_x"], cy, "GND")):
        p.add(ref, "Conn_01x01", "TestPad_Rect_1x5mm", value, x, y, nets={"1": net})
    for net, y in (("+12V", 10), ("GND", cy)):
        p.zone(net, "F.Cu", _box(10, y - sw / 2, 101, y + sw / 2), connect="solid", name=f"{net} strip")
    p.add("J7", "Conn_01x02", HEADER, "ADC", 54, 52, rot=90, nets={"1": "/ADC_IN", "2": "/VREF"})
    for ref, x, net, pin in (("R2", d["sense"][0], "/ADC_IN", "1"), ("R3", d["sense"][1], "/VREF", "2")):
        r = p.add(ref, "R", "R_0805_2012Metric", "10k", 0, 0, rot=90, nets={"1": "GND", "2": net})
        # ground pad on the strip, the signal pad above it; the twin has both parts below, on a spur that carries no current
        gy = cy + 12 if ok else cy - 1.6
        r.x, r.y = x - r.pad_xy("1")[0], gy - r.pad_xy("1")[1]
        sx, sy = x, gy - 2 * (gy - r.y)
        jx, jy = p.parts["J7"].pad_xy(pin)
        if ok:
            p.track(net, "F.Cu", [(sx, sy), (sx, sy - 1.5)], 0.3)
            p.via(net, sx, sy - 1.5)
        else:
            p.track(net, "F.Cu", [(sx, sy), (sx, cy - 6)], 0.3)
            p.via(net, sx, cy - 6)
        start = (sx, sy - 1.5) if ok else (sx, cy - 6)
        p.track(net, "B.Cu", [start, (sx, 46), (jx, 46), (jx, jy)], 0.3)
    if ok:      # one spur from one point of the strip
        x1, x2 = d["sense"]
        p.track("GND", "F.Cu", [(x1, cy + 12), (x1, cy + 14), (x2, cy + 14), (x2, cy + 12)], 0.5)
        p.track("GND", "F.Cu", [(62, cy), (62, cy + 14)], 0.5)
    return p


def ground_return():
    return _ground_return("ground_return", False)


def ground_return_ok():
    return _ground_return("ground_return_ok", True)


def ground_return_expected():
    """Between the two ground pads the strip carries both loads up to the pad of the fan and the motor alone beyond it."""
    d = ground_return_dims()
    r_per_mm = RHO * 1e-3 / (d["strip_w"] * 1e-3 * CU_UM * 1e-6)
    x1, x2 = d["sense"]
    motor = r_per_mm * (x2 - x1) * d["motor_a"] * 1e3
    fan = r_per_mm * (d["fan_x"] - x1) * d["fan_a"] * 1e3
    return dict(motor_mv=motor, fan_mv=fan, offset_mv=motor + fan, amps=d["motor_a"] + d["fan_a"])


CASES = {f.__name__: f for f in (clearance, clearance_ok, no_volts, no_volts_ok, hv_resistor, hv_resistor_ok, kelvin, kelvin_ok,
                                 flyback, flyback_ok, multi_unit, multi_unit_ok, corners, corners_ok, stackup, stackup_ok, strip, plane,
                                 heat, tree, budget, relief, relief_ok, creepage, creepage_ok, split, split_ok, plane_edge,
                                 plane_edge_ok, layer_change, layer_change_ok, stubs, stubs_ok, pairs, pairs_ok,
                                 ground_return, ground_return_ok)}
EXPECTED = {"clearance": clearance_expected, "kelvin": kelvin_expected, "flyback": flyback_expected, "strip": strip_expected,
            "plane": plane_expected, "tree": tree_expected, "budget": budget_expected,
            "relief": relief_expected, "creepage": creepage_expected, "split": split_expected,
            "plane_edge": plane_edge_expected, "layer_change": layer_change_expected, "stubs": stubs_expected,
            "pairs": pairs_expected, "ground_return": ground_return_expected}
