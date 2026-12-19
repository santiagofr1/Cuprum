"""Symbols and footprints drawn by code.

Symbols are boxes with pins on the left and right (and, rarely, top and bottom); footprints follow the geometry of the
KiCad library ones of the same name, simplified. Everything is a function of the name, so a board only quotes names.
"""
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .sexpr import Sym, uid

LIB = "Test"
GRID = 1.27


# ------------------------------------------------------------------------------------------------ symbols
@dataclass
class Pin:
    number: str
    name: str
    etype: str                    # passive, input, output, power_in, power_out, open_collector, bidirectional, ...
    side: str = "L"               # L, R, T, B
    hide_name: bool = False


@dataclass
class Symbol:
    name: str
    prefix: str                   # reference prefix
    units: List[List[Pin]]        # pins of each unit (unit 1 first); a common unit is not used
    desc: str = ""
    power: bool = False
    width: float = 10.16          # body width (mm)
    hide_names: bool = False      # passives: no pin names or numbers inside the body
    variant: int = 0              # > 0: a deliberately different drawing (the copy embedded in a schematic)

    def box(self, unit):
        pins = self.units[unit - 1]
        left = [p for p in pins if p.side == "L"]
        right = [p for p in pins if p.side == "R"]
        rows = max(len(left), len(right), 1)
        return rows, left, right

    def pin_pos(self, unit, pin):
        """(x, y) of the connection point of a pin in symbol coordinates (y up)."""
        rows, left, right = self.box(unit)
        h = rows * 2.54
        w = self.width
        if pin.side in "LR":
            col = left if pin.side == "L" else right
            i = col.index(pin)
            top = (len(col) - 1) / 2 * 2.54
            x = -(w / 2 + 2.54) if pin.side == "L" else (w / 2 + 2.54)
            return x, top - i * 2.54, 0 if pin.side == "L" else 180
        col = [p for p in self.units[unit - 1] if p.side == pin.side]
        i = col.index(pin)
        x = (i - (len(col) - 1) / 2) * 2.54
        y = h / 2 + 2.54 if pin.side == "T" else -(h / 2 + 2.54)
        return x, y, 270 if pin.side == "T" else 90

    def all_pins(self):
        for u, pins in enumerate(self.units, 1):
            for p in pins:
                yield u, p


def _p(number, name, etype, side="L", hide=False):
    return Pin(str(number), name, etype, side, hide)


def _two(prefix, name, desc, n1="~", n2="~", t1="passive", t2="passive", width=5.08):
    return Symbol(name, prefix, [[_p(1, n1, t1, "L", n1 == "~"), _p(2, n2, t2, "R", n2 == "~")]], desc, width=width,
                  hide_names=n1 == "~" and n2 == "~")


def _conn(n, name):
    return Symbol(name, "J", [[_p(i, f"Pin_{i}", "passive", "L") for i in range(1, n + 1)]], "Generic connector, single row",
                  width=5.08)


def _build():
    s = {}
    for sym in (
        _two("R", "R", "Resistor"), _two("C", "C", "Unpolarized capacitor"), _two("C", "CP", "Polarized capacitor", "+", "-"),
        _two("L", "L", "Inductor"), _two("FB", "FerriteBead", "Ferrite bead"),
        _two("D", "D", "Diode", "K", "A"), _two("D", "D_Schottky", "Schottky diode", "K", "A"),
        _two("D", "D_TVS", "Unidirectional TVS diode", "K", "A"),
        _two("TH", "Thermistor_NTC", "Temperature dependent resistor, negative temperature coefficient"),
        _conn(1, "Conn_01x01"), _conn(2, "Conn_01x02"), _conn(4, "Conn_01x04"),
        Symbol("Conn_02x05_Odd_Even", "J", [[_p(i, f"Pin_{i}", "passive", "L" if i % 2 else "R") for i in range(1, 11)]],
               "Generic connector, double row", width=5.08),
        Symbol("Q_NMOS_GDS", "Q", [[_p(1, "G", "input"), _p(2, "D", "passive", "R"), _p(3, "S", "passive", "R")]],
               "N-MOSFET, gate/drain/source", width=7.62),
        Symbol("Q_NMOS_GSD", "Q", [[_p(1, "G", "input"), _p(2, "S", "passive", "R"), _p(3, "D", "passive", "R")]],
               "N-MOSFET, gate/source/drain", width=7.62),
        Symbol("OPA2188", "U", [[_p(3, "+", "input"), _p(2, "-", "input"), _p(5, "+", "input"), _p(6, "-", "input"),
                                 _p(8, "V+", "power_in", "T"), _p(4, "V-", "power_in", "B"),
                                 _p(1, "OUT", "output", "R"), _p(7, "OUT", "output", "R")]], "Dual precision op-amp"),
        Symbol("LM393", "U", [[_p(3, "+", "input"), _p(2, "-", "input"), _p(1, "OUT", "open_collector", "R")],
                              [_p(5, "+", "input"), _p(6, "-", "input"), _p(7, "OUT", "open_collector", "R")],
                              [_p(8, "V+", "power_in", "T"), _p(4, "GND", "power_in", "B")]], "Dual comparator"),
        Symbol("TL431", "U", [[_p(2, "R", "input"), _p(1, "K", "passive", "R"), _p(3, "A", "passive", "R")]],
               "Adjustable precision shunt regulator", width=7.62),
        Symbol("INA180", "U", [[_p(5, "IN+", "input"), _p(4, "IN-", "input"), _p(3, "V+", "power_in", "T"),
                                _p(2, "GND", "power_in", "B"), _p(1, "OUT", "output", "R")]], "Current sense amplifier"),
        Symbol("ADS1115IDGS", "U", [[_p(4, "AIN0", "input"), _p(5, "AIN1", "input"), _p(6, "AIN2", "input"),
                                     _p(7, "AIN3", "input"), _p(1, "ADDR", "input"), _p(9, "SDA", "bidirectional", "R"),
                                     _p(10, "SCL", "input", "R"), _p(2, "ALERT", "output", "R"),
                                     _p(8, "VDD", "power_in", "T"), _p(3, "GND", "power_in", "B")]], "16-bit ADC"),
        Symbol("MP2307DN", "U", [[_p(5, "FB", "input"), _p(6, "COMP", "passive"), _p(7, "EN", "input"), _p(8, "SS", "passive"),
                                  _p(1, "BS", "passive", "R"), _p(3, "SW", "power_out", "R"), _p(2, "IN", "power_in", "T"),
                                  _p(4, "GND", "power_in", "B"), _p(9, "GND", "power_in", "B")]], "Step-down converter, 3 A"),
        Symbol("AMS1117-3.3", "U", [[_p(3, "VI", "power_in"), _p(1, "GND", "power_in", "B"), _p(2, "VO", "power_out", "R")]],
               "Linear regulator 3.3 V", width=7.62),
        Symbol("PWR_FLAG", "#FLG", [[_p(1, "pwr", "power_out", "B", True)]], "Power flag", power=True, width=2.54),
    ):
        s[sym.name] = sym
    return s


SYMBOLS: Dict[str, Symbol] = _build()


def _font(size=1.27, hide=False):
    return ["effects", ["font", ["size", size, size]]] + ([["hide", True]] if hide else [])


def _prop(name, value, x, y, hide=False, justify=None):
    node = ["property", name, value, ["at", x, y, 0]]
    if hide:
        node.append(["hide", True])
    eff = _font()
    if justify:
        eff.append(["justify", Sym(justify)])
    return node + [eff]


def symbol_node(sym: Symbol, name=None):
    """The (symbol ...) node of the library (name 'R') or of lib_symbols of a schematic (name 'Test:R')."""
    name = name or sym.name
    rows = max(sym.box(u)[0] for u in range(1, len(sym.units) + 1))
    h = rows * 2.54
    node = ["symbol", name]
    if sym.power:
        node.append(["power", Sym("global")])
    node += [["pin_names", ["offset", 0.254]] + ([["hide", True]] if sym.hide_names else []),
             ["exclude_from_sim", False], ["in_bom", not sym.power], ["on_board", not sym.power]]
    node += [_prop("Reference", sym.prefix, sym.width / 2 + 1.27 if False else 0, h / 2 + 1.27, justify=None),
             _prop("Value", sym.name, 0, -h / 2 - 1.27),
             _prop("Footprint", "", 0, 0, True), _prop("Datasheet", "", 0, 0, True),
             _prop("Description", sym.desc, 0, 0, True)]
    for u, pins in enumerate(sym.units, 1):
        urows = sym.box(u)[0]
        uh = urows * 2.54
        body = ["symbol", f"{name.split(':')[-1]}_{u}_1"]
        if not sym.power:
            body.append(["rectangle", ["start", -sym.width / 2, uh / 2], ["end", sym.width / 2, -uh / 2],
                         ["stroke", ["width", 0.254], ["type", Sym("default")]], ["fill", ["type", Sym("none")]]])
        if sym.variant:        # a visible difference: a second box inside
            body.append(["rectangle", ["start", -sym.width / 2 + 1.27, uh / 2 - 1.27], ["end", sym.width / 2 - 1.27, -uh / 2 + 1.27],
                         ["stroke", ["width", 0.1], ["type", Sym("default")]], ["fill", ["type", Sym("none")]]])
        for p in pins:
            x, y, ang = sym.pin_pos(u, p)
            body.append(["pin", Sym(p.etype), Sym("line"), ["at", x, y, ang], ["length", 2.54],
                         ["name", p.name, _font(1.016)], ["number", p.number, _font(1.016)]] +
                        ([["hide", True]] if False else []))
        node.append(body)
    node.append(["embedded_fonts", False])
    return node


# ------------------------------------------------------------------------------------------------ footprints
@dataclass
class Pad:
    num: str
    kind: str          # smd | thru
    shape: str         # rect | roundrect | circle | oval
    x: float
    y: float
    w: float
    h: float
    drill: float = 0.0
    solid: bool = False   # joins its zones without thermal relief


@dataclass
class Footprint:
    name: str
    descr: str
    attr: str                      # smd | through_hole
    pads: List[Pad]
    court: tuple                   # (x0, y0, x1, y1)
    body: tuple                    # (x0, y0, x1, y1) fab outline
    mark: tuple = None             # (x, y) of the pin 1 / cathode mark on the silkscreen
    circle: float = 0.0            # radius of a round body (instead of the box)
    silk: List[tuple] = field(default_factory=list)   # extra silk lines (x1, y1, x2, y2)

    def pad_by_num(self):
        return {p.num: p for p in self.pads}


def _r(x, y, w, h, n="1", shape="roundrect"):
    return Pad(str(n), "smd", shape, x, y, w, h)


def _two_pads(dx, w, h):
    return [_r(-dx, 0, w, h, 1), _r(dx, 0, w, h, 2)]


def _chip(name, descr, dx, w, h, cx, cy, bx, by):
    return Footprint(name, descr, "smd", _two_pads(dx, w, h), (-cx, -cy, cx, cy), (-bx, -by, bx, by), (-dx - w / 2 - 0.3, 0))


def _tht(n, pitch, drill, size, shape="circle", rect_first=True, axis="x"):
    pads = []
    for i in range(n):
        s = "rect" if (i == 0 and rect_first) else shape
        pads.append(Pad(str(i + 1), "thru", s, i * pitch if axis == "x" else 0, i * pitch if axis == "y" else 0, size, size, drill))
    return pads


def _soic(n, pitch, xc, pw, ph, w_body, h_body, ep=None):
    half = n // 2
    pads = []
    for i in range(half):
        y = (i - (half - 1) / 2) * pitch
        pads.append(_r(-xc, y, pw, ph, i + 1))
        pads.append(_r(xc, y, pw, ph, n - i))
    if ep:
        pads.append(Pad(str(n + 1), "smd", "rect", 0, 0, ep[0], ep[1]))
    return pads


def _make():
    f = {}

    def add(fp):
        f[fp.name] = fp

    add(_chip("R_0805_2012Metric", "Resistor SMD 0805 (2012 Metric)", 0.9125, 1.025, 1.4, 1.68, 0.95, 0.9, 0.6))
    add(_chip("C_0603_1608Metric", "Capacitor SMD 0603 (1608 Metric)", 0.775, 0.8, 0.95, 1.48, 0.73, 0.8, 0.4))
    add(_chip("C_0805_2012Metric", "Capacitor SMD 0805 (2012 Metric)", 0.95, 1.0, 1.45, 1.7, 0.98, 1.0, 0.625))
    add(_chip("C_1206_3216Metric", "Capacitor SMD 1206 (3216 Metric)", 1.475, 1.3, 1.75, 2.3, 1.15, 1.6, 0.8))
    add(_chip("L_0805_2012Metric", "Inductor SMD 0805 (2012 Metric)", 1.0375, 1.15, 1.4, 1.75, 0.98, 1.0, 0.6))
    add(_chip("R_2512_6332Metric", "Resistor SMD 2512 (6332 Metric)", 2.8, 1.4, 3.35, 4.2, 1.9, 3.1, 1.6))
    add(_chip("D_SOD-123", "Diode SOD-123", 1.65, 0.91, 1.22, 2.4, 1.1, 1.4, 0.8))
    add(_chip("D_SMA", "Diode SMA (DO-214AC)", 2.0, 1.5, 1.7, 3.4, 2.1, 2.3, 1.4))
    add(_chip("D_SMC", "Diode SMC (DO-214AB)", 3.4, 3.3, 2.5, 4.8, 3.4, 3.5, 3.0))
    add(Footprint("R_Shunt_Vishay_WSR2_WSR3", "Power metal strip resistor, 2 terminals", "smd",
                  [Pad("1", "smd", "rect", -4.4, 0, 3.2, 6.8, solid=True), Pad("2", "smd", "rect", 4.4, 0, 3.2, 6.8, solid=True)], (-6.3, -4.1, 6.3, 4.1),
                  (-5.6, -3.7, 5.6, 3.7), (-6.3, -4.1)))
    add(Footprint("R_Axial_DIN0414_L11.9mm_D4.5mm_P15.24mm_Horizontal", "Resistor, axial, DIN0414", "through_hole",
                  [Pad("1", "thru", "circle", 0, 0, 2.4, 2.4, 1.2), Pad("2", "thru", "oval", 15.24, 0, 2.4, 2.4, 1.2)],
                  (-1.75, -2.75, 16.99, 2.75), (1.67, -2.25, 13.57, 2.25), (-1.9, -1.6)))
    add(Footprint("D_DO-41_SOD81_P10.16mm_Horizontal", "Diode DO-41, horizontal", "through_hole",
                  [Pad("1", "thru", "rect", 0, 0, 2.2, 2.2, 1.1), Pad("2", "thru", "oval", 10.16, 0, 2.2, 2.2, 1.1)],
                  (-1.65, -1.85, 11.81, 1.85), (2.54, -1.35, 7.62, 1.35), (2.0, -1.6), silk=[(3.0, -1.5, 3.0, 1.5)]))
    add(Footprint("TO-264-3_Vertical", "TO-264-3, vertical", "through_hole",
                  [Pad(str(i + 1), "thru", "rect" if i == 0 else "circle", i * 5.45, 0, 3.5, 3.5, 1.8) for i in range(3)],
                  (-4.8, -3.2, 15.7, 3.2), (-4.55, -2.5, 15.45, 2.5), (-2.4, -2.2)))
    add(Footprint("SOT-23", "SOT-23", "smd", [_r(-1.1375, -0.95, 1.475, 0.6, 1), _r(-1.1375, 0.95, 1.475, 0.6, 2),
                                              _r(1.1375, 0, 1.475, 0.6, 3)], (-2.0, -1.75, 2.0, 1.75), (-0.65, -1.45, 0.65, 1.45),
                  (-2.2, -1.5)))
    add(Footprint("SOT-23-5", "SOT-23-5", "smd", [_r(-1.1375, -0.95, 1.475, 0.6, 1), _r(-1.1375, 0, 1.475, 0.6, 2),
                                                  _r(-1.1375, 0.95, 1.475, 0.6, 3), _r(1.1375, 0.95, 1.475, 0.6, 4),
                                                  _r(1.1375, -0.95, 1.475, 0.6, 5)], (-2.0, -1.75, 2.0, 1.75),
                  (-0.65, -1.45, 0.65, 1.45), (-2.2, -1.5)))
    add(Footprint("SOIC-8_3.9x4.9mm_P1.27mm", "SOIC-8, 3.9 x 4.9 mm, 1.27 mm pitch", "smd", _soic(8, 1.27, 2.475, 1.95, 0.6, 3.9, 4.9),
                  (-3.2, -2.7, 3.2, 2.7), (-1.95, -2.45, 1.95, 2.45), (-3.4, -2.4)))
    add(Footprint("SOIC-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.3mm", "SOIC-8 with exposed pad", "smd",
                  _soic(8, 1.27, 2.475, 1.95, 0.6, 3.9, 4.9, ep=(2.41, 3.3)), (-3.2, -2.7, 3.2, 2.7), (-1.95, -2.45, 1.95, 2.45),
                  (-3.4, -2.4)))
    pads = []
    for i in range(5):
        y = (i - 2) * 0.5
        pads += [_r(-2.15, y, 1.45, 0.3, i + 1), _r(2.15, y, 1.45, 0.3, 10 - i)]
    add(Footprint("TSSOP-10_3x3mm_P0.5mm", "TSSOP-10, 3 x 3 mm, 0.5 mm pitch", "smd", pads, (-3.0, -1.9, 3.0, 1.9),
                  (-1.5, -1.5, 1.5, 1.5), (-3.2, -1.5)))
    add(Footprint("SOT-223-3_TabPin2", "SOT-223, tab on pin 2", "smd",
                  [_r(-3.15, -2.3, 2.0, 1.5, 1), _r(-3.15, 0, 2.0, 1.5, 2), _r(-3.15, 2.3, 2.0, 1.5, 3),
                   _r(3.15, 0, 2.0, 3.8, 2)], (-4.7, -3.6, 4.7, 3.6), (-3.25, -3.25, 3.25, 3.25), (-4.4, -2.9)))
    add(Footprint("CP_Radial_D8.0mm_P3.50mm", "Polarized capacitor, radial, 8 mm, 3.5 mm pitch", "through_hole",
                  [Pad("1", "thru", "rect", 0, 0, 1.6, 1.6, 0.8), Pad("2", "thru", "circle", 3.5, 0, 1.6, 1.6, 0.8)],
                  (-2.75, -4.5, 6.25, 4.5), (-2.25, -4.0, 5.75, 4.0), (-1.4, -1.6), circle=4.0))
    add(Footprint("C_Rect_L7.2mm_W7.2mm_P5.00mm", "Film capacitor, 7.2 x 7.2 mm, 5 mm pitch", "through_hole",
                  [Pad("1", "thru", "circle", 0, 0, 1.6, 1.6, 0.8), Pad("2", "thru", "circle", 5.0, 0, 1.6, 1.6, 0.8)],
                  (-1.35, -3.85, 6.35, 3.85), (-1.1, -3.6, 6.1, 3.6), (-1.0, -3.9)))
    add(Footprint("L_10.4x10.4_H4.8", "Inductor SMD, 10.4 x 10.4 mm", "smd",
                  [_r(-4.2, 0, 3.0, 5.6, 1, "rect"), _r(4.2, 0, 3.0, 5.6, 2, "rect")], (-5.7, -5.4, 5.7, 5.4),
                  (-5.2, -5.2, 5.2, 5.2), (-5.9, -5.0)))
    add(Footprint("TerminalBlock_1x04_P5.08mm", "Terminal block, 4 positions, 5.08 mm pitch", "through_hole",
                  [Pad(str(i + 1), "thru", "rect" if i == 0 else "oval", i * 5.08, 0, 3.0, 3.4, 1.7) for i in range(4)],
                  (-3.2, -3.6, 18.5, 4.6), (-2.54, -3.1, 17.8, 4.1), (-3.0, -2.0)))
    add(Footprint("XT30_Horizontal", "XT30 connector, 2 positions", "through_hole",
                  [Pad("1", "thru", "rect", 0, 0, 3.0, 3.0, 1.7), Pad("2", "thru", "circle", 5.0, 0, 3.0, 3.0, 1.7)],
                  (-3.3, -3.8, 8.3, 3.8), (-2.8, -3.3, 7.8, 3.3), (-3.1, -1.8)))
    add(Footprint("PinHeader_1x02_P2.54mm_Vertical", "Pin header, 1 x 2, 2.54 mm", "through_hole",
                  _tht(2, 2.54, 1.0, 1.7, "oval", axis="y"), (-1.4, -1.4, 1.4, 3.95), (-1.27, -1.27, 1.27, 3.81), (-1.6, -1.27)))
    ids = [Pad(str(n), "thru", "rect" if n == 1 else "circle", (n + 1) % 2 * 2.54, (n - 1) // 2 * 2.54, 1.7, 1.7, 1.0)
           for n in range(1, 11)]
    add(Footprint("IDC-Header_2x05_P2.54mm_Vertical", "IDC header, 2 x 5, 2.54 mm", "through_hole", ids,
                  (-3.35, -3.35, 5.9, 13.5), (-3.1, -3.1, 5.6, 13.2), (-3.4, -1.27)))
    return f


FOOTPRINTS: Dict[str, Footprint] = _make()
_TESTPAD = re.compile(r"^TestPad_Rect_([\d.]+)x([\d.]+)mm$")


def footprint(name) -> Footprint:
    """A footprint by name; `TestPad_Rect_WxHmm` is one rectangular SMD pad of that size, for the strip and plane cases."""
    if name in FOOTPRINTS:
        return FOOTPRINTS[name]
    m = _TESTPAD.match(name)
    if not m:
        raise KeyError(f"no footprint named {name}")
    w, h = float(m.group(1)), float(m.group(2))
    return Footprint(name, f"One rectangular pad of {w:g} x {h:g} mm", "smd", [Pad("1", "smd", "rect", 0, 0, w, h)],
                     (-w / 2 - 0.25, -h / 2 - 0.25, w / 2 + 0.25, h / 2 + 0.25), (-w / 2, -h / 2, w / 2, h / 2), None)


def pad_abs(pad: Pad, x, y, rot):
    """Absolute (x, y) of a pad of a footprint placed at (x, y) rotated by rot degrees (counter-clockwise on screen)."""
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return x + pad.x * c + pad.y * s, y - pad.x * s + pad.y * c


def pad_size_abs(pad: Pad, rot):
    """Width and height of the pad on the board (a quarter turn swaps them)."""
    return (pad.h, pad.w) if int(round(rot)) % 180 == 90 else (pad.w, pad.h)
