"""Part-level inference: heat candidates, thermal limits, ratings and the power hook."""
import re
from dataclasses import dataclass, field
from typing import Dict, List

from .schematic import parse_rating, parse_value
from .values import Value, fmt

CHIP_WATTS = {"0402": 1 / 16, "0603": 1 / 10, "0805": 1 / 8, "1206": 1 / 4, "2010": 3 / 4, "2512": 1.0}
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
    pins: List[tuple] = field(default_factory=list)  # (pin, net)
    candidate: bool = False
    why_candidate: str = ""
    power_w: Value = field(default_factory=Value)
    heatsink: Value = field(default_factory=Value)
    theta_jb: Value = field(default_factory=Value)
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
        p = PartInfo(ref, value, fpname, role=_role(ref, value, lib), fields=dict(comp.fields) if comp else {})
        m = re.search(r"(0402|0603|0805|1206|2010|2512)", fpname)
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
    p.t_max_c = (Value(tmax, "field", "campo Cuprum_Tmax") if tmax is not None else
                 Value(85, "default", "módulo con microcontrolador: 85 °C") if MCU.search(f"{value} {lib}") else
                 Value(125, "default", "límite genérico de silicio: 125 °C"))
    tj = _field_val(f, "Cuprum_ThetaJB")
    p.theta_jb = (Value(tj, "field", "campo Cuprum_ThetaJB") if tj is not None else
                  Value(0, "default", "sin dato: se informa la temperatura de la placa"))
    hs = f.get("Cuprum_Heatsink")
    if hs not in (None, ""):
        p.heatsink = Value(hs.strip().lower() in TRUE, "field", "campo Cuprum_Heatsink")
    elif p.role == "transistor" and BIG_PKG.search(p.footprint):
        p.heatsink = Value(True, "inferred", f"encapsulado {BIG_PKG.search(p.footprint).group(0)}: se asume disipador")
    else:
        p.heatsink = Value(False, "default", "sin disipador declarado")
    pw = _field_val(f, "Cuprum_P")
    p.power_w = Value(pw, "field", "campo Cuprum_P") if pw is not None else Value()


def _ratings(p, value):
    r = parse_rating(value)
    vm = _field_val(p.fields, "Cuprum_Vmax")
    if vm is not None:
        p.rated_volts = Value(vm, "field", "campo Cuprum_Vmax")
    elif r["volts"] and p.role != "connector":
        p.rated_volts = Value(r["volts"], "inferred", f"valor del componente: {value}")
    if r["watts"] and p.role == "resistor":
        p.rated_watts = Value(r["watts"], "inferred", f"valor del componente: {value}")
    elif p.role == "resistor" and p.package in CHIP_WATTS:
        p.rated_watts = Value(CHIP_WATTS[p.package], "default", f"encapsulado {p.package}")


def _candidate(p, inf, kind_of):
    on_power = any(kind_of(n) in ("power", "switching") for _pin, n in p.pins)
    why = ""
    if p.power_w.source == "field":
        why = "tiene el campo Cuprum_P"
    elif p.ref in inf.regulators:
        why = "regulador"
    elif p.role == "resistor" and p.num is not None and 0 < p.num <= 0.1:
        why = f"shunt de {fmt(p.num)} Ω"
    elif p.role == "diode" and on_power and not SIGNAL_DIODE.search(p.value):
        why = "diodo en una red de potencia"
    elif p.role == "transistor" and on_power:
        why = "transistor en una red de potencia"
    elif p.role == "inductor" and on_power:
        why = "inductor en una red de potencia"
    elif p.role == "resistor" and p.rated_watts.source == "inferred" and p.rated_watts.value >= 1:
        why = f"resistor de {fmt(p.rated_watts.value)} W"
    elif p.role == "resistor" and on_power and p.num is not None and (p.num <= 100 or not p.package):
        why = "resistor de potencia"
    p.candidate, p.why_candidate = bool(why), why


def _vf(p):
    return 0.45 if SCHOTTKY.search(f"{p.value} {p.fields.get('Description', '')}") else 0.8


def part_power(inf, ref, currents) -> Value:
    """Dissipated power of a part given the declared current cases (missing when it cannot be known)."""
    p = inf.parts.get(ref)
    if p is None:
        return Value()
    if p.power_w.source == "field":
        return p.power_w
    best = None  # (amps, case name)
    for case in currents:
        for inj in case.injections:
            if str(inj.get("pad", "")).startswith(ref + ".") and (best is None or abs(inj["amps"]) > best[0]):
                best = (abs(inj["amps"]), case.name)
    if p.role == "resistor" and p.num and best:
        return Value(best[0] ** 2 * p.num, "inferred", f"I²R: {fmt(best[0])} A en «{best[1]}» sobre {p.value}")
    if p.role == "diode" and best:
        vf = _vf(p)
        return Value(vf * best[0], "inferred", f"Vf·I: {fmt(vf)} V × {fmt(best[0])} A en «{best[1]}»")
    reg = inf.regulators.get(ref)
    if reg and reg.type == "linear" and reg.vout.known:
        iout = sum(abs(i["amps"]) for c in currents if c.net == reg.vout_net for i in c.injections if i["amps"] < 0)
        vin = inf.nets.get(reg.vin_net)
        if iout > 0 and vin and vin.v_max.known:
            return Value((vin.v_max.value - reg.vout.value) * iout, "inferred",
                         f"(Vin − Vout)·Iout de {ref}: ({fmt(vin.v_max.value)} − {fmt(reg.vout.value)}) V × {fmt(iout)} A")
    return Value()
