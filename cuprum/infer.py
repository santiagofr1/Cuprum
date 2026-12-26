"""Inference rules: values derived from the board and the schematic, each with a short English `why`.

Nothing here reads cuprum.toml: declared values are merged on top by config.merged().
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, get_args

from .infer_parts import infer_parts
from .infer_volts import opamp_outputs, resistive
from .model.settings import Kind
from .schematic import Netlist, parse_rating, parse_value
from .values import Value, fmt

# Feedback reference voltage (V) of common adjustable regulators: (regex on value/part, Vref, source).
# Each value was read from the manufacturer datasheet (TPS/LM from TI, XL4015 from XLSEMI, MP2315 and MP2307 from
# MPS, MT3608 from the vendor PDF); the MP1584 and AP3012 URLs are reproductions of the datasheet table.
FB_VREF = [
    (re.compile(r"MP2307", re.I), 0.925, "https://cdn-shop.adafruit.com/datasheets/MP2307_r1.9.pdf"),
    (re.compile(r"MP1584", re.I), 0.8, "https://digibuo.uniovi.es/dspace/bitstream/handle/10651/80287/Anexos%20TFM%20Alba%20Gonz%C3%A1lez%20Fern%C3%A1ndez.pdf"),
    (re.compile(r"MP2315", re.I), 0.791, "https://www.monolithicpower.com/en/documentview/productdocument/index/version/2/document_type/Datasheet/lang/en/sku/MP2315/"),
    (re.compile(r"LM2596", re.I), 1.23, "https://www.ti.com/lit/ds/symlink/lm2596.pdf"),
    (re.compile(r"LM2576", re.I), 1.23, "https://www.ti.com/lit/ds/symlink/lm2576.pdf"),
    (re.compile(r"TPS5430", re.I), 1.221, "https://www.ti.com/lit/ds/symlink/tps5430.pdf"),
    (re.compile(r"TPS54331", re.I), 0.8, "https://www.ti.com/lit/ds/symlink/tps54331.pdf"),
    (re.compile(r"XL4015", re.I), 1.25, "http://www.xlsemi.com/datasheet/XL4015-EN.pdf"),
    (re.compile(r"AP3012", re.I), 1.25, "https://www.diodes.com/datasheet/download/AP3012.pdf"),
    (re.compile(r"MT3608", re.I), 0.6, "https://www.olimex.com/Products/Breadboarding/BB-PWR-3608/resources/MT3608.pdf"),
]
DEFAULT_VREF = 0.8

KIND_ORDER = list(get_args(Kind))
REG_PREFIX = re.compile(r"^(AMS|LM|LD|AP|MCP|XC|TLV|TPS|RT|MP|LMR|LM2596|L78|78)\w*", re.I)
IN_FN, OUT_FN, SW_FN = {"VIN", "IN", "VI"}, {"VO", "VOUT", "OUT"}, {"SW", "LX", "PH"}
REG_FN = IN_FN | OUT_FN | SW_FN | {"FB", "GND"}
GROUND = [re.compile(p, re.I) for p in (r"^(A|D|P)?GND\w*$", r"^\w*GND$", r"^VSS\w*$", r"^0V$")]
RAIL = [re.compile(p, re.I) for p in (
    r"^[+-]?(\d+)V(\d+)?(?:[_-]?[A-Z]\w*)?$", r"^[+-]?(\d+\.\d+)V(?:[_-]?[A-Z]\w*)?$",
    r"^V(?:CC|DD|IN|OUT)?_?(\d+)V(\d*)")]
ANALOG_NAME = re.compile(r"SENSE|ADC|REF|NTC|ISET|DAC", re.I)
ANALOG_PART = re.compile(r"^(LM|TL|OPA|AD|MCP|LMV|TLV|INA|MAX|LT)\d+", re.I)
ANALOG_PIN = re.compile(r"^(\+|-|IN\+|IN-|VREF|REF|CH\d+|AIN\d+)$", re.I)
HIGHSPEED = re.compile(r"(USB_?D|^D[+-]$|^D[PM]$|CLK|^USB)", re.I)
SIGNAL_BUS = re.compile(r"^(SDA|SCL|SCK|MOSI|MISO)", re.I)
DATA_LINE = re.compile(r"(USB_?D|^D[+-]$|^D[PM]$)", re.I)
# the other end of a differential name; a bare +/- is left out, as BATT+ and OUT- carry power
PAIR_ENDS = {"_P": "_N", "_N": "_P", "_DP": "_DM", "_DM": "_DP"}
HEADER_FP = re.compile(r"Header|PinSocket|Pin_Socket", re.I)


def last_component(name):
    return name.rsplit("/", 1)[-1]


def is_ground_name(name):
    last = last_component(name)
    return any(p.match(last) for p in GROUND)


def is_data_name(name, nets):
    """The name says a data line: USB data, or one end of a `_P`/`_N` or `_DP`/`_DM` pair whose other end is on the board."""
    if DATA_LINE.search(last_component(name)):
        return True
    return any(name.upper().endswith(end) and any(o[:-len(other)] == name[:-len(end)] and o.upper().endswith(other) for o in nets)
               for end, other in PAIR_ENDS.items())


def name_voltage(name):
    """Voltage encoded in a net name ('+3V3' -> 3.3, '12V' -> 12) or None."""
    last = last_component(name).lstrip("+-")
    if is_ground_name(name):
        return None
    m = RAIL[0].match(last)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}") if m.group(2) else float(m.group(1))
    m = RAIL[1].match(last)
    if m:
        return float(m.group(1))
    m = RAIL[2].match(last)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}") if m.group(2) else float(m.group(1))
    if re.match(r"^VBUS$", last, re.I):
        return 5.0
    return None


@dataclass
class NetInfo:
    name: str
    kind: Value
    v_max: Value


@dataclass
class Regulator:
    ref: str
    value: str
    type: str  # linear | switching
    vin_net: str = ""
    vout_net: str = ""
    sw_net: str = ""
    vout: Value = field(default_factory=Value)
    fb_derived: bool = False


@dataclass
class Inferred:
    environment: Dict[str, Value] = field(default_factory=dict)
    stackup: Dict[str, Value] = field(default_factory=dict)
    nets: Dict[str, NetInfo] = field(default_factory=dict)
    regulators: Dict[str, Regulator] = field(default_factory=dict)
    fuses: List[dict] = field(default_factory=list)
    parts: Dict[str, object] = field(default_factory=dict)
    guessed: set = field(default_factory=set)    # nets whose v_max is only the supply of a part on them
    netlist: object = None

    def fault_amps(self, net):
        amps = [f["amps"] for f in self.fuses if net in f["nets"]]
        return Value(min(amps), "inferred", "fuse on the net") if amps else Value(0, "default", "no fuse: not checked")


def _norm_fn(pf):
    return re.sub(r"[^A-Z0-9+\-]", "", (pf or "").upper())


def _vout_from_text(*texts):
    for t in texts:
        m = re.match(r"^(?:L|LM|MC|UA|KA)?78(\d{2})", t or "", re.I)
        if m:
            return float(m.group(1))
        m = re.search(r"-(\d+\.\d+|\d{1,2})(?:V)?\b", t or "")
        if m:
            s = m.group(1)
            return float(s) / 10 if "." not in s and len(s) == 2 else float(s)
    return None


def _detect_regulators(nl: Netlist, is_ground):
    regs = {}
    for ref, comp in nl.components.items():
        if not (REG_PREFIX.match(comp.value.strip()) or REG_PREFIX.match(comp.part.strip())):
            continue
        pins = nl.pins_of(ref)
        fns = {}
        for pin, (net, pf, _t) in pins.items():
            fns.setdefault(_norm_fn(pf), []).append(net)
        if not (fns.keys() & IN_FN and fns.keys() & (OUT_FN | SW_FN) and fns.keys() & {"GND", "FB"}):
            continue
        pick = lambda names: next((fns[f][0] for f in sorted(fns) if f in names), "")
        reg = Regulator(ref, comp.value, "switching" if fns.keys() & SW_FN else "linear",
                        vin_net=pick(IN_FN), vout_net=pick(OUT_FN), sw_net=pick(SW_FN))
        v = _vout_from_text(comp.value, comp.part)
        if v is not None:
            reg.vout = Value(v, "inferred", f"{comp.value} ({ref}): {fmt(v)} V output")
        elif "FB" in fns:
            _fb_divider(nl, reg, fns["FB"][0], is_ground)
        if reg.type == "switching" and not reg.vout_net:
            for n in nl.nets.get(reg.sw_net, []):
                c = nl.components.get(n.ref)
                if c and n.ref[0] == "L" and not n.ref.startswith("LED"):
                    others = [x for x, (nn, _, _) in nl.pins_of(n.ref).items() if x != n.pin]
                    if others:
                        reg.vout_net = nl.pins_of(n.ref)[others[0]][0]
        regs[ref] = reg
    return regs


def _vref_for(*texts):
    """(Vref, why, from_table) from the FB_VREF table, or the 0.8 V default."""
    for rx, v, url in FB_VREF:
        if any(rx.search(t or "") for t in texts):
            return v, f"manufacturer data ({url})", True
    return DEFAULT_VREF, "assumed, no manufacturer data", False


def _fb_divider(nl, reg, fb_net, is_ground):
    comp = nl.components.get(reg.ref)
    vref, vref_src, known = _vref_for(reg.value, comp.part if comp else "")
    top = bot = None
    for n in nl.nets.get(fb_net, []):
        if n.ref == reg.ref or not n.ref.startswith("R"):
            continue
        other = [(p, v) for p, v in nl.pins_of(n.ref).items() if p != n.pin]
        val = parse_value(nl.components[n.ref].value)
        if not other or not val:
            continue
        net2 = other[0][1][0]
        if is_ground(net2):
            bot = (n.ref, val)
        else:
            top = (n.ref, val, net2)
    if top and bot:
        v = vref * (1 + top[1] / bot[1])
        reg.fb_derived = True
        reg.vout = Value(round(v, 3), "inferred" if known else "default",
                         f"{reg.value} ({reg.ref}): FB divider {top[0]}/{bot[0]} with Vref {fmt(vref)} V "
                         f"({vref_src}) gives {fmt(v)} V")
        if not reg.vout_net:
            reg.vout_net = top[2]


def infer(project, board, netlist: Netlist) -> Inferred:
    """board: dict from board.board_facts(). netlist: schematic.load_netlist()."""
    inf = Inferred()
    inf.environment = {
        "ambient_c": Value(25, "default", "typical bench ambient"),
        "airflow": Value("natural", "default", "no fan declared"),
        "air_speed_ms": Value(0, "default", "natural convection"),
        "copper_rise_c": Value(10, "default", "allowed copper temperature rise"),
        "fab": Value("generic", "default", "generic fab rules"),
        "assembly": Value("bare", "default", "no assembly declared"),
        "plane_edge_mm": Value(0.5, "default", "Cuprum's own choice, from no standard"),
        "stitch_mm": Value(3, "default", "Cuprum's own choice, from no standard"),
        "stub_mm": Value(3, "default", "Cuprum's own choice, from no standard"),
        "pair_mismatch_mm": Value(1, "default", "Cuprum's own choice: fast interfaces ask for less, see their datasheets"),
        "pair_uncoupled_mm": Value(5, "default", "Cuprum's own choice, to allow the fan out at both ends"),
        "sense_area_mm": Value(2, "default", "Cuprum's own choice, from no standard"),
        "return_offset_mv": Value(10, "default", "Cuprum's own choice, the limit of Ground offset"),
        "return_offset_pct": Value(1, "default", "Cuprum's own choice, the error at which Kelvin sense fails"),
        "convection_factor": Value(1, "default", "the textbook correlations as they are"),
        "emissivity": Value(0.9, "default", "solder mask and plastic packages are close to it"),
        "calibration_source": Value(None, "default", "not fitted to measurements"),
    }
    st = board["stackup"]
    for lname in board["layers"]:
        um = st["copper_um"].get(lname)
        inf.stackup[lname] = (Value(um, "inferred", "from the board stackup") if um is not None
                              else Value(35.0, "default", "the board has no stackup: 35 µm"))
    names = [n for n in board["nets"]]
    comps = netlist.components
    inf.regulators = _detect_regulators(netlist, is_ground_name)

    kinds, vmax, why_kind = {}, {}, {}
    for n in names:
        if is_ground_name(n):
            kinds[n] = ("ground", f"net name ({last_component(n)})")
            vmax[n] = Value(0, "inferred", "ground: 0 V")
        else:
            v = name_voltage(n)
            if v is not None:
                vmax[n] = Value(v, "inferred", f"net name says {fmt(v)} V")
                kinds[n] = ("power", f"name says {fmt(v)} V rail")
    # regulators: output voltage, input v_max, switching node
    for ref, r in inf.regulators.items():
        if r.vout.known and r.vout_net in names:
            old = vmax.get(r.vout_net)
            if not r.fb_derived or not (old and old.known):
                vmax[r.vout_net] = Value(r.vout.value, "inferred", r.vout.why)
            elif abs(old.value - r.vout.value) > 0.1 * old.value:
                old.why += f"; {r.vout.why}"
        if r.vout.known and r.vin_net in names:
            old = vmax.get(r.vin_net)
            if not (old and old.known and old.value >= r.vout.value):
                vmax[r.vin_net] = Value(r.vout.value, "inferred", f"input of regulator {ref}")
        for net, why in ((r.vin_net, f"input of regulator {ref}"), (r.vout_net, f"output of regulator {ref}")):
            if net in names and kinds.get(net, ("",))[0] not in ("ground",):
                kinds.setdefault(net, ("power", f"VIN/VOUT pin of regulator {ref}"))
        if r.sw_net in names and any(x.ref.startswith("L") and not x.ref.startswith("LED")
                                      for x in netlist.nets.get(r.sw_net, [])):
            kinds[r.sw_net] = ("switching", f"SW node of {r.value} ({ref}) going to an inductor")
            vin = vmax.get(r.vin_net)
            vmax[r.sw_net] = (Value(vin.value, "inferred", f"input voltage of {ref}")
                              if vin and vin.known else Value())

    pads_by_net: Dict[str, list] = {}
    for p in board["pads"]:
        pads_by_net.setdefault(p["net"], []).append(p)
    fuses = [c for r, c in comps.items() if re.match(r"^F\d", r)]
    fuse_nets = {}
    for f in fuses:
        nets = sorted({v[0] for v in netlist.pins_of(f.ref).values()})
        amps = parse_rating(f.value)["amps"]
        if amps:
            inf.fuses.append({"ref": f.ref, "amps": amps, "nets": nets})
        for n in nets:
            fuse_nets.setdefault(n, f.ref)

    skipped = {}     # nets whose connector pads were not read as power, and why

    def power_reason(n):
        data = is_data_name(n, names)
        for node in netlist.nets.get(n, []):
            c = comps.get(node.ref)
            if not c:
                continue
            if node.ref.startswith("R") and not node.ref.startswith("RV"):
                v = parse_value(c.value)
                if v is not None and 0 < v <= 0.1:
                    return f"touches shunt {node.ref} ({c.value})"
        if n in fuse_nets:
            return f"touches fuse {fuse_nets[n]}"
        for p in pads_by_net.get(n, []):
            fp = board["footprints"].get(p["ref"], {})
            conn = re.match(r"^(J|P|X|CN)\d", p["ref"]) or re.search(r"Connector|Terminal", fp.get("fpid", ""))
            if conn and not HEADER_FP.search(fp.get("fpid", "")) and (p["drill"] > 1.0 or p["size"] >= 2.0):
                if data and not p["drill"] and p["narrow"] < 2.0:     # a long thin contact of a data connector
                    skipped[n] = (f"connector pad {p['id']} not read as power: the name says a data line and the pad is "
                                  f"{fmt(p['narrow'])} mm wide")
                    continue
                return f"connector pad {p['id']} (drill {fmt(p['drill'])} mm, pad {fmt(p['size'])} mm)"
        t = board["tracks"].get(n)
        if t and t["len"] > 0 and t["wide"] / t["len"] > 0.5:
            return f"wide tracks (≥ 0.8 mm over {t['wide'] / t['len'] * 100:.0f} % of the length)"
        return None

    def analog_reason(n, by_pin=True):
        if ANALOG_NAME.search(last_component(n)):
            return f"name ({last_component(n)}) says analog signal"
        if not by_pin:
            return None
        for node in netlist.nets.get(n, []):
            c = comps.get(node.ref)
            if c and (ANALOG_PART.match(c.value) or ANALOG_PART.match(c.part)) and ANALOG_PIN.match(node.pinfunction or ""):
                return f"input {node.pinfunction} of {c.value} ({node.ref})"
        return None

    for n in names:
        if n in kinds or n.startswith("unconnected-"):
            continue
        r = analog_reason(n, by_pin=False)
        if r:
            kinds[n] = ("analog", r)
            continue
        r = power_reason(n)
        if r:
            kinds[n] = ("power", r)
            continue
        r = analog_reason(n)
        if r:
            kinds[n] = ("analog", r)
            continue
        last = last_component(n)
        if HIGHSPEED.search(last):
            kinds[n] = ("highspeed", f"name ({last}) says fast line")
        elif SIGNAL_BUS.match(last):
            kinds[n] = ("signal", f"I2C/SPI bus by name ({last})")
        else:
            kinds[n] = ("signal", "no power, analog or fast rule applies")
        if n in skipped:
            kinds[n] = (kinds[n][0], f"{kinds[n][1]}; {skipped[n]}")

    inf.guessed = _propagate_vmax(netlist, names, kinds, vmax, board)
    inf.netlist = netlist
    for n in names:
        inf.nets[n] = NetInfo(n, Value(kinds[n][0], "inferred", kinds[n][1]) if n in kinds
                              else Value("signal", "default", "no rules"), vmax.get(n, Value()))
    inf.parts = infer_parts(board, netlist, inf)
    return inf


def _propagate_vmax(nl, names, kinds, vmax, board):
    """v_max of nets without a value: connector rating in its value, series diodes/fuses, op-amp outputs, resistors,
    else the supply of the parts on it. Returns the nets that got only that last guess."""
    known = lambda n: n in vmax and vmax[n].known and vmax[n].value > 0
    for ref, c in nl.components.items():
        m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*V\b", c.value)
        if m and re.match(r"^(J|P|X)\d", ref):
            v = float(m.group(1).replace(",", "."))
            for _p, (net, _f, _t) in nl.pins_of(ref).items():
                if net in names and not known(net) and kinds.get(net, ("",))[0] != "ground":
                    vmax[net] = Value(v, "inferred", f"connector value {ref}: {fmt(v)} V")
    for _ in range(2):
        for ref in nl.components:
            if not re.match(r"^(D|F|FB)\d", ref):
                continue
            nets = list({v[0] for v in nl.pins_of(ref).values()})
            if len(nets) != 2:
                continue
            a, b = nets
            for x, y in ((a, b), (b, a)):
                if known(x) and y in names and not known(y) and kinds.get(y, ("",))[0] != "ground":
                    vmax[y] = Value(vmax[x].value, "inferred", f"through {ref} from {x}")
    def values():
        return {n: v.value for n, v in vmax.items() if v.known}

    analog = lambda text: bool(ANALOG_PART.match(text))
    for found in (lambda: opamp_outputs(nl, names, values(), analog), lambda: resistive(nl, names, values())):
        for n, (v, why) in found().items():
            if not known(n) and kinds.get(n, ("",))[0] != "ground":
                vmax[n] = Value(v, "inferred", why)
    guessed = set()
    for n in names:
        if known(n) or n.startswith("unconnected-") or kinds.get(n, ("",))[0] in ("ground",):
            continue
        best = None
        for node in nl.nets.get(n, []):
            if node.ref[0] in "RCLFDJ":
                continue
            for _p, (net2, _f, ptype) in nl.pins_of(node.ref).items():
                if ptype == "power_in" and known(net2) and (best is None or vmax[net2].value > best[0]):
                    best = (vmax[net2].value, node.ref, net2)
        if best:
            vmax[n] = Value(best[0], "inferred", f"supply of {best[1]} ({best[2]}, {fmt(best[0])} V)")
            guessed.add(n)
    return guessed
