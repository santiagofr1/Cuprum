"""Part-level inference: heat candidates, thermal limits, ratings and the power hook."""
import re
from dataclasses import dataclass, field
from typing import Dict, List

from .schematic import parse_rating, parse_value
from .values import Value, fmt

CHIP_WATTS = {"0201": 1 / 20, "0402": 1 / 16, "0603": 1 / 10, "0805": 1 / 8, "1206": 1 / 4, "1210": 1 / 2,
              "2010": 3 / 4, "2512": 1.0}
FOOTPRINT_WATTS = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*W(?![A-Za-z])")   # THT resistors: 'R_..._2W_...'
PLAIN_VOLTS = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*V\s*$", re.I)           # a field holding just '50V'
RATING_FIELDS = ("Voltage", "Vmax", "V_rated", "Rated voltage")
POWER_FIELDS = ("Power", "Wattage", "Power rating")
SKIP_FIELDS = ("Datasheet", "Description", "Footprint", "Reference", "Value")
MCU = re.compile(r"ESP32|WROOM|STM32", re.I)
SCHOTTKY = re.compile(r"SS\d|SB\d|MBR|BAT|1N58|Schottky", re.I)
BIG_PKG = re.compile(r"TO-?(220|247|264|3P)", re.I)
SIGNAL_DIODE = re.compile(r"BAV|BAS|1N4148|1N914", re.I)
TRUE = {"1", "true", "yes", "si", "sí", "y"}


@dataclass
class PartInfo:
    ref: str
    value: str = ""
    footprint: str = ""
    package: str = ""
    role: str = ""
    num: float = None
    lib: str = ""                                    # 'Device C': library and symbol name
    pins: List[tuple] = field(default_factory=list)  # (pin, net)
    dnp: bool = False                                # not fitted
    candidate: bool = False
    why_candidate: str = ""
    power_w: Value = field(default_factory=Value)
    heatsink: Value = field(default_factory=Value)
    theta_jb: Value = field(default_factory=Value)
    theta_jc: Value = field(default_factory=Value)
    t_max_c: Value = field(default_factory=Value)
    rated_volts: Value = field(default_factory=Value)
    rated_watts: Value = field(default_factory=Value)
    fields: Dict[str, str] = field(default_factory=dict)


def _role(ref, value, lib):
    pre = re.match(r"[A-Za-z]+", ref).group(0).upper() if re.match(r"[A-Za-z]+", ref) else ""
    if pre == "D" and re.search(r"LED", f"{value} {lib}", re.I):
        return "led"
    return {"R": "resistor", "C": "capacitor", "L": "inductor", "FB": "ferrite", "D": "diode", "Q": "transistor",
            "U": "ic", "F": "fuse", "J": "connector", "P": "connector", "X": "connector", "TH": "thermistor"}.get(pre, "other")


def _field_val(fields, name, parse=parse_value):
    t = fields.get(name)
    return parse(t) if t not in (None, "") else None


def infer_parts(board, nl, inf) -> Dict[str, PartInfo]:
    refs = set(nl.components) | set(board["footprints"])
    kind_of = lambda n: inf.nets[n].kind.value if n in inf.nets else None
    parts = {}
    for ref in sorted(refs):
        comp = nl.components.get(ref)
        fp_b = board["footprints"].get(ref, {})
        value = comp.value if comp else fp_b.get("value", "")
        fpname = (comp.footprint if comp and comp.footprint else fp_b.get("fpid", ""))
        lib = f"{comp.lib} {comp.part}" if comp else ""
        p = PartInfo(ref, value, fpname, role=_role(ref, value, lib), fields=dict(comp.fields) if comp else {}, lib=lib,
                     dnp=bool(comp and comp.dnp))
        m = re.search(r"(0201|0402|0603|0805|1206|1210|2010|2512)", fpname)
        p.package = m.group(1) if m else ""
        p.num = parse_value(value) if p.role in ("resistor", "capacitor", "inductor") else None
        p.pins = [(pin, net) for pin, (net, _f, _t) in nl.pins_of(ref).items()] if comp else \
                 [(x["num"], x["net"]) for x in board["pads"] if x["ref"] == ref]
        _limits(p, value, lib, inf)
        _ratings(p, value)
        _candidate(p, inf, kind_of)
        parts[ref] = p
    return parts


def _limits(p, value, lib, inf):
    f = p.fields
    tmax = _field_val(f, "Cuprum_Tmax")
    p.t_max_c = (Value(tmax, "field", "field Cuprum_Tmax") if tmax is not None else
                 Value(85, "default", "microcontroller module: 85 °C") if MCU.search(f"{value} {lib}") else
                 Value(125, "default", "generic silicon limit: 125 °C"))
    tj = _field_val(f, "Cuprum_ThetaJB")
    p.theta_jb = (Value(tj, "field", "field Cuprum_ThetaJB") if tj is not None else
                  Value(0, "default", "no data: only the board temperature is reported"))
    jc = _field_val(f, "Cuprum_ThetaJC")
    p.theta_jc = Value(jc, "field", "field Cuprum_ThetaJC") if jc is not None else Value()
    hs = f.get("Cuprum_Heatsink")
    if hs not in (None, ""):
        p.heatsink = Value(hs.strip().lower() in TRUE, "field", "field Cuprum_Heatsink")
    elif p.role == "transistor" and BIG_PKG.search(p.footprint):
        p.heatsink = Value(True, "inferred", f"package {BIG_PKG.search(p.footprint).group(0)}: a heatsink is assumed")
    else:
        p.heatsink = Value(False, "default", "no heatsink declared")
    pw = _field_val(f, "Cuprum_P")
    p.power_w = Value(pw, "field", "field Cuprum_P") if pw is not None else Value()


def _field_volts(fields):
    """(volts, field name) from Cuprum_Vmax, a Voltage/Vmax field or any field holding just '50V'."""
    vm = _field_val(fields, "Cuprum_Vmax")
    if vm is not None:
        return vm, "Cuprum_Vmax"
    for name in RATING_FIELDS:
        v = parse_rating(fields.get(name)).get("volts") or _field_val(fields, name)
        if v:
            return v, name
    for name, text in fields.items():
        m = PLAIN_VOLTS.match(text or "")
        if m and not name.startswith("Sim") and name not in SKIP_FIELDS:
            return float(m.group(1).replace(",", ".")), name
    return None, None


def _ratings(p, value):
    r = parse_rating(value)
    vm, name = _field_volts(p.fields)
    if vm is not None:
        p.rated_volts = Value(vm, "field", f"field {name}")
    elif r["volts"] and p.role != "connector":
        p.rated_volts = Value(r["volts"], "inferred", f"part value: {value}")
    if p.role != "resistor":
        return
    fw = next((parse_rating(p.fields[n]).get("watts") or _field_val(p.fields, n) for n in POWER_FIELDS if p.fields.get(n)), None)
    fp_w = FOOTPRINT_WATTS.search(p.footprint.split(":")[-1])
    if fw:
        p.rated_watts = Value(fw, "field", "power field")
    elif r["watts"]:
        p.rated_watts = Value(r["watts"], "inferred", f"part value: {value}")
    elif p.package in CHIP_WATTS:
        p.rated_watts = Value(CHIP_WATTS[p.package], "default", f"package {p.package}")
    elif fp_w:
        p.rated_watts = Value(float(fp_w.group(1)), "inferred", f"footprint name: {p.footprint.split(':')[-1]}")


def _candidate(p, inf, kind_of):
    on_power = any(kind_of(n) in ("power", "switching") for _pin, n in p.pins)
    why = ""
    if p.power_w.source == "field":
        why = "has a Cuprum_P field"
    elif p.ref in inf.regulators:
        why = "regulator"
    elif p.role == "resistor" and p.num is not None and 0 < p.num <= 0.1:
        why = f"{fmt(p.num)} Ω shunt"
    elif p.role == "diode" and on_power and not SIGNAL_DIODE.search(p.value):
        why = "diode on a power net"
    elif p.role == "transistor" and on_power:
        why = "transistor on a power net"
    elif p.role == "inductor" and on_power:
        why = "inductor on a power net"
    elif p.role == "resistor" and p.rated_watts.source == "inferred" and p.rated_watts.value >= 1:
        why = f"{fmt(p.rated_watts.value)} W resistor"
    elif p.role == "resistor" and on_power and p.num is not None and (p.num <= 100 or not p.package):
        why = "power resistor"
    p.candidate, p.why_candidate = bool(why), why


def _vf(p):
    return 0.45 if SCHOTTKY.search(f"{p.value} {p.fields.get('Description', '')}") else 0.8


def pad_currents(ref, currents):
    """{pad id: net amps injected} of one part, adding the cases that happen together (one scenario)."""
    tot = {}
    for case in currents:
        for inj in case.injections:
            pad = str(inj.get("pad", ""))
            if pad.startswith(ref + "."):
                tot[pad] = tot.get(pad, 0.0) + inj["amps"]
    return tot


def through_current(ref, currents) -> float:
    """Current through a part: the largest |injection| at any of its pads (0 when no case touches it)."""
    return max((abs(v) for v in pad_currents(ref, currents).values()), default=0.0)


def rail_power(part, nets):
    """(V²/R of a resistor between a power rail and a ground net of known voltages, the rail), else (missing, None). `nets`
    is {name: net of the merged configuration}. The ground is taken at 0 V when no voltage is stated for it."""
    on = sorted({net for _pin, net in part.pins})
    if part.dnp or part.role != "resistor" or not part.num or part.num <= 0 or len(part.pins) != 2 or len(on) != 2:
        return Value(), None
    by_kind = {nets[n]["kind"]["value"]: n for n in on if n in nets}
    rail, ground = by_kind.get("power"), by_kind.get("ground")
    if rail is None or ground is None or nets[rail]["v_max"]["value"] is None:
        return Value(), None
    high, low = (nets[rail]["v_max"], nets[rail]["v_min"]), (nets[ground]["v_max"], nets[ground]["v_min"])
    v = max(abs(high[0]["value"] - (low[1]["value"] or 0)), abs((low[0]["value"] or 0) - (high[1]["value"] or 0)))
    if not v:
        return Value(), None
    return Value(v ** 2 / part.num, "inferred", f"V²/R: {fmt(v)} V from {rail} (v_max {high[0]['source']}) to {ground} "
                                               f"across {part.value}"), rail


def part_power(inf, ref, currents) -> Value:
    """Dissipated power of a part given the cases that happen together (a scenario); missing when unknown."""
    p = inf.parts.get(ref)
    if p is None:
        return Value()
    if p.power_w.source == "field":
        return p.power_w
    amps = through_current(ref, currents)
    names = ", ".join(f"'{c.name}'" for c in currents if pad_currents(ref, [c]))
    if p.role == "resistor" and p.num and amps:
        return Value(amps ** 2 * p.num, "inferred", f"I²R: {fmt(amps)} A in {names} through {p.value}")
    if p.role == "diode" and amps:
        vf = _vf(p)
        return Value(vf * amps, "inferred", f"Vf·I: {fmt(vf)} V × {fmt(amps)} A in {names}")
    reg = inf.regulators.get(ref)
    if reg and reg.type == "linear" and reg.vout.known:
        iout = sum(abs(i["amps"]) for c in currents if c.net == reg.vout_net for i in c.injections if i["amps"] < 0)
        vin = inf.nets.get(reg.vin_net)
        if iout > 0 and vin and vin.v_max.known:
            return Value((vin.v_max.value - reg.vout.value) * iout, "inferred",
                         f"(Vin − Vout)·Iout of {ref}: ({fmt(vin.v_max.value)} − {fmt(reg.vout.value)}) V × {fmt(iout)} A")
    return Value()
