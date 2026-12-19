"""`Load`, the reference board: an electronic load of 14.5 A / 60 V with two MOSFETs in linear mode, a shunt each, an
analog control section and a 12 V -> 5 V -> 3.3 V supply. See tests/boards/README.md for the list of deliberate defects."""
import json
import math
from pathlib import Path

from . import parts as P
from .project import Project

W, H = 120.0, 90.0
HEADER = "PinHeader_1x02_P2.54mm_Vertical"
R, C = "R_0805_2012Metric", "C_0805_2012Metric"

# ------------------------------------------------------------------------------------------------ the parts
# (ref, symbol, footprint, value, x, y, rot, pins); x = None: placed automatically in the area named in `AREA`
PARTS = [
    # connectors
    ("J1", "Conn_01x04", "TerminalBlock_1x04_P5.08mm", "Screw terminal", 8, 5, 0, "1=/SENSE_P 2=/V_Load 3=GND 4=/SENSE_N"),
    ("J2", "Conn_01x02", "XT30_Horizontal", "XT30 12 V", 100, 6, 0, "1=GND 2=Net-(D10-A)"),
    ("J9", "Conn_01x02", HEADER, "I_MON", None, None, 0, "1=/I_MON 2=GND"),
    ("J11", "Conn_01x02", HEADER, "Fan", 88, 6, 0, "1=+12V 2=/FAN_SW"),
    # power stage
    ("Q1", "Q_NMOS_GDS", "TO-264-3_Vertical", "IXTK90N25L2", 40, 27, 0, "1=Net-(Q1-G) 2=/V_Load 3=/SP1"),
    ("Q2", "Q_NMOS_GDS", "TO-264-3_Vertical", "IXTK90N25L2", 68, 27, 0, "1=Net-(Q2-G) 2=/V_Load 3=/SP2"),
    ("R5", "R", "R_Shunt_Vishay_WSR2_WSR3", "0.02", 51, 38, 270, "1=/SP1 2=GND"),
    ("R41", "R", "R_Shunt_Vishay_WSR2_WSR3", "0.02", 79, 38, 270, "1=/SP2 2=GND"),
    ("R35", "R", "R_Axial_DIN0414_L11.9mm_D4.5mm_P15.24mm_Horizontal", "10", 8, 41, 0, "1=/V_Load 2=Net-(C19-Pad1)"),
    ("C19", "C", "C_Rect_L7.2mm_W7.2mm_P5.00mm", "1u film", 22, 48, 0, "1=Net-(C19-Pad1) 2=GND"),
    ("D9", "D_TVS", "D_SMC", "SMCJ70A", None, None, 0, "1=/V_Load 2=GND"),
    ("D1", "D", "D_DO-41_SOD81_P10.16mm_Horizontal", "1N4007", 8, 46.5, 0, "1=GND 2=/SP1"),
    # gate drive
    ("R3", "R", R, "100", 36.5, 32.5, 0, "1=Net-(C4-Pad1) 2=Net-(Q1-G)"),
    ("R2", "R", R, "100k", 36.5, 36.5, 0, "1=Net-(Q1-G) 2=GND"),
    ("C4", "C", C, "47n", 28.5, 33, 0, "1=Net-(C4-Pad1) 2=Net-(C4-Pad2)"),
    ("R6", "R", R, "1k", 28.5, 37, 0, "1=Net-(C4-Pad2) 2=Net-(U1B--)"),
    ("R4", "R", R, "100", 64.5, 32.5, 0, "1=Net-(C32-Pad1) 2=Net-(Q2-G)"),
    ("R1", "R", R, "100k", 64.5, 36.5, 0, "1=Net-(Q2-G) 2=GND"),
    ("C32", "C", C, "47n", 57, 33, 0, "1=Net-(C32-Pad1) 2=Net-(C32-Pad2)"),
    ("R7", "R", R, "1k", 57, 37, 0, "1=Net-(C32-Pad2) 2=Net-(U1A--)"),
    ("U1", "OPA2188", "SOIC-8_3.9x4.9mm_P1.27mm", "OPA2188", 38, 52, 0,
     "1=Net-(C32-Pad1) 2=Net-(U1A--) 3=/ISET2 4=GND 5=/ISET 6=Net-(U1B--) 7=Net-(C4-Pad1) 8=+12V"),
    ("R12", "R", R, "1k", None, None, 0, "1=Net-(U1B--) 2=/SP1"),
    ("R42", "R", R, "1k", None, None, 0, "1=Net-(U1A--) 2=/SP2"),
    ("R13", "R", R, "10k", None, None, 0, "1=/I_AVG 2=/SP1"),
    ("R46", "R", R, "10k", None, None, 0, "1=/I_AVG 2=/SP2"),
    ("C2", "C", C, "0.1u", 43.0, 48.0, 0, "1=+12V 2=GND"),
    # references and thresholds
    ("U4", "TL431", "SOT-23", "TL431", None, None, 0, "1=/REF25 2=/REF25 3=GND"),
    ("R8", "R", R, "1k", None, None, 0, "1=+5V 2=/REF25"),
    ("R9", "R", R, "10k", None, None, 0, "1=/REF25 2=/ISET"),
    ("R10", "R", R, "10k", 51, 47.3, 90, "1=/ISET 2=GND"),
    ("R11", "R", R, "10k", None, None, 0, "1=/REF25 2=/ISET2"),
    ("R14", "R", R, "10k", None, None, 0, "1=/ISET2 2=GND"),
    ("R15", "R", R, "10k", None, None, 0, "1=/REF25 2=/OC_THRESH"),
    ("R16", "R", R, "4k7", None, None, 0, "1=/OC_THRESH 2=GND"),
    ("U7", "LM393", "SOIC-8_3.9x4.9mm_P1.27mm", "LM393", 34, 72, 0,
     "1=OC_FLAG 2=/I_AVG 3=/OC_THRESH 4=GND 5=/OC_THRESH 6=/ntc_sense 7=OT_FLAG 8=+5V"),
    ("R27", "R", R, "10k", None, None, 0, "1=+5V 2=OC_FLAG"),
    ("R28", "R", R, "10k", None, None, 0, "1=+5V 2=OT_FLAG"),
    ("TH1", "Thermistor_NTC", R, "10k NTC", None, None, 0, "1=/ntc_sense 2=GND"),
    ("R29", "R", R, "10k", None, None, 0, "1=+3.3V 2=/ntc_sense"),
    ("C22", "C", C, "0.1u", None, None, 0, "1=/I_AVG 2=GND"),
    ("R32", "R", R, "1k", None, None, 0, "1=/I_AVG 2=/I_MON"),
    # voltage and current sense
    ("R17", "R", R, "10k", 4.5, 14, 90, "1=/V_Load 2=/SENSE_P"),
    ("R18", "R", R, "470k", 4.5, 19, 90, "1=/SENSE_P 2=/V_sense"),
    ("R19", "R", R, "27k", 4.5, 24, 90, "1=/V_sense 2=GND"),
    ("C20", "C", C, "0.1u", 4.5, 29, 90, "1=/V_sense 2=GND"),
    ("R20", "R", R, "1k", None, None, 0, "1=/SENSE_N 2=/SENSE_N_ADC"),
    ("C21", "C", C, "0.1u", None, None, 0, "1=/SENSE_N_ADC 2=GND"),
    ("D2", "D", "D_DO-41_SOD81_P10.16mm_Horizontal", "1N4007", 95, 49, 0, "1=Net-(D2-K) 2=/SENSE_N"),
    ("R21", "R", R, "10k", 110, 45.8, 0, "1=Net-(D2-K) 2=GND"),
    ("U2", "INA180", "SOT-23-5", "INA180", 112, 70, 0, "1=nc 2=GND 3=+3.3V 4=Net-(D2-K) 5=/I_AVG"),
    ("U3", "ADS1115IDGS", "TSSOP-10_3x3mm_P0.5mm", "ADS1115IDGS", 14, 54, 0,
     "1=GND 2=nc 3=GND 4=/V_sense 5=/I_AVG 6=/ntc_sense 7=/SENSE_N_ADC 8=+3.3V 9=SDA 10=SCL"),
    ("C13", "C", C, "0.1u", 21, 58.5, 0, "1=+3.3V 2=GND"),
    ("R30", "R", R, "4k7", None, None, 0, "1=+3.3V 2=SDA"),
    ("R31", "R", R, "4k7", None, None, 0, "1=+3.3V 2=SCL"),
    # fan and clamp
    ("D4", "D_Schottky", "D_DO-41_SOD81_P10.16mm_Horizontal", "1N5819", 84, 14, 0, "1=+12V 2=/FAN_SW"),
    ("Q3", "Q_NMOS_GSD", "SOT-23", "AO3400A", 88, 22, 0, "1=Net-(Q3-G) 2=GND 3=/FAN_SW"),
    ("R22", "R", R, "1k", None, None, 0, "1=FAN_PWM 2=Net-(Q3-G)"),
    ("R23", "R", R, "100k", None, None, 0, "1=Net-(Q3-G) 2=GND"),
    ("D6", "D", "D_SOD-123", "1N4148", None, None, 0, "1=/CLAMP 2=/ARM_N", ),
    ("D7", "D", "D_SOD-123", "1N4148", None, None, 0, "1=/CLAMP 2=ARM_EN"),
    ("R24", "R", R, "10k", None, None, 0, "1=/CLAMP 2=GND"),
    ("R26", "R", R, "10k", None, None, 0, "1=+5V 2=/ARM_N"),
    ("R33", "R", R, "1k", None, None, 0, "1=LED 2=GND"),
    # 12 V -> 5 V -> 3.3 V
    ("D10", "D_Schottky", "D_SMA", "SS34", 105, 16, 90, "1=+12V 2=Net-(D10-A)"),
    ("C8", "CP", "CP_Radial_D8.0mm_P3.50mm", "220u", 96, 24, 0, "1=+12V 2=GND"),
    ("U16", "MP2307DN", "SOIC-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.3mm", "MP2307DN", 98, 34, 180,
     "1=Net-(U16-BS) 2=+12V 3=Net-(U16-SW) 4=GND 5=Net-(U16-FB) 6=Net-(U16-COMP) 7=Net-(U16-EN) 8=Net-(U16-SS) 9=GND"),
    ("C41", "C", "C_0603_1608Metric", "0.1u", 102.6, 36.2, 270, "1=+12V 2=GND"),
    ("C40", "C", "C_1206_3216Metric", "22u 25V", 96.5, 40.5, 0, "1=+12V 2=GND"),
    ("C42", "C", "C_0603_1608Metric", "10n", 100.475, 38.5, 270, "1=Net-(U16-BS) 2=Net-(U16-SW)"),
    ("L1", "L", "L_10.4x10.4_H4.8", "10u", 110, 34, 90, "1=Net-(U16-SW) 2=+5V"),
    ("R34", "R", R, "44k2", None, None, 0, "1=+5V 2=Net-(U16-FB)"),
    ("R36", "R", R, "10k", None, None, 0, "1=Net-(U16-FB) 2=GND"),
    ("R37", "R", R, "10k", None, None, 0, "1=Net-(U16-COMP) 2=Net-(R37-Pad2)"),
    ("C43", "C", C, "3.3n", None, None, 0, "1=Net-(R37-Pad2) 2=GND"),
    ("C44", "C", C, "22p", None, None, 0, "1=Net-(U16-COMP) 2=GND"),
    ("R38", "R", R, "100k", None, None, 0, "1=+12V 2=Net-(U16-EN)"),
    ("C45", "C", C, "10n", None, None, 0, "1=Net-(U16-SS) 2=GND"),
    ("C9", "C", "C_1206_3216Metric", "22u", None, None, 0, "1=+5V 2=GND"),
    ("C10", "C", "C_1206_3216Metric", "22u", None, None, 0, "1=+5V 2=GND"),
    ("FB1", "FerriteBead", "L_0805_2012Metric", "600R", None, None, 0, "1=+5V 2=+5VA"),
    ("U5", "AMS1117-3.3", "SOT-223-3_TabPin2", "AMS1117-3.3", 74, 60, 0, "1=GND 2=+3.3V 3=+5VA"),
    ("C12", "C", C, "0.1u", 66.3, 62.3, 180, "1=+5VA 2=GND"),
    ("C14", "CP", "CP_Radial_D8.0mm_P3.50mm", "220u", None, None, 0, "1=+3.3V 2=GND"),
    ("C46", "C", "C_0603_1608Metric", "0.1u", 39.0, 69.2, 0, "1=+5V 2=GND"),
    ("C15", "C", "C_0603_1608Metric", "0.1u", 108.3, 70.95, 180, "1=+3.3V 2=GND"),
    ("J10", "Conn_02x05_Odd_Even", "IDC-Header_2x05_P2.54mm_Vertical", "Cable", None, None, 0,
     "1=+5V 2=GND 3=SCL 4=SDA 5=OC_FLAG 6=OT_FLAG 7=LED 8=FAN_PWM 9=ARM_EN 10=nc"),
]

AREAS = {   # x0, y0, x1, y1 where auto placed parts go
    "J9": "right", "R35": "left", "C19": "left", "D9": "right", "D1": "left",
}
BESIDE = {"C12": (63.0, 54.8, 180), "C46": (39.0, 69.2, 90), "C15": (111.2, 68.9, 180)}    # decoupling, at its pin after placing the rest
LEFT = (3, 58, 62, 88)        # analog block below the op-amp
RIGHT = (64, 48, 118, 88)     # supply and connectors


def _pins(text):
    return dict(item.split("=", 1) for item in text.split())


# vertical stack of reserved copper: the area where nothing is auto placed
BAND = (10.0, 2.0, 80.5, 30.5)
V_BAND = [(11.2, 3), (14.96, 3), (14.96, 9), (76, 9), (76, 29.5), (71, 29.5), (71, 21), (47.9, 21), (47.9, 29.5), (43, 29.5),
          (43, 21), (11.2, 21)]
SP1 = [(49.1, 25.3), (52.7, 25.3), (52.7, 32), (54.4, 32), (54.4, 35.2), (47.6, 35.2), (47.6, 32), (49.1, 32)]
SP2 = [(x + 28.0, y) for x, y in SP1]
SW = [(100.5, 33.0), (106.0, 33.0), (106.0, 36.7), (112.8, 36.7), (112.8, 39.7), (104.8, 39.7), (104.8, 33.75), (100.5, 33.75)]


def _rect(part, margin=0.0):
    fp = part.fp()
    x0, y0, x1, y1 = fp.court
    pts = [P.pad_abs(P.Pad("", "smd", "rect", cx, cy, 0, 0), part.x, part.y, part.rot) for cx in (x0, x1) for cy in (y0, y1)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin


def _hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _auto_place(p, refs, area, step=0.5, gap=3.0):
    """Put each part of `refs` at the first free spot of `area`, scanning rows then columns, clear of every courtyard and of the
    reserved copper."""
    x0, y0, x1, y1 = area
    for ref in refs:
        part = p.parts[ref]
        placed = False
        y = y0
        while y <= y1 and not placed:
            x = x0
            while x <= x1:
                part.x, part.y = x, y
                r = _rect(part, gap / 2)
                if r[0] >= x0 - 1 and r[2] <= x1 + 1 and r[1] >= y0 - 1 and r[3] <= y1 + 1 and \
                        not any(_hit(r, _rect(q, gap / 2)) for q in p.parts.values() if q is not part and q.x is not None) and \
                        not _hit(r, BAND):
                    placed = True
                    break
                x += step
            y += step
        if not placed:
            raise RuntimeError(f"no room for {ref} in {area}")


ROUTES = Path(__file__).with_name("load_routes.json")


def _frozen(p):
    """The tracks and vias of the board, read from load_routes.json (they were laid out once by a router and finished by hand).
    A track end or via that no longer lies on the net it was drawn for, or a pad with no copper on it, makes generation fail."""
    data = json.loads(ROUTES.read_text())
    nets = set(p.net_names())
    pads = p.pads()
    for net, layer, x1, y1, x2, y2, width in data["segments"]:
        p.track(net, layer, [(x1, y1), (x2, y2)], width)
    for net, x, y, size, drill in data["vias"]:
        p.via(net, x, y, size, drill)
    bad = sorted(({n for n, *_ in data["segments"]} | {v[0] for v in data["vias"]}) - nets)
    if bad:
        raise RuntimeError(f"{ROUTES.name} has copper on nets that no longer exist: {bad}; lay the board out again and rewrite the file")

    def touches(pad):
        for net, layer, x1, y1, x2, y2, w in data["segments"]:
            if net == pad["net"] and layer in pad["layers"] and _seg_rect(x1, y1, x2, y2, w / 2, pad) <= 1e-6:
                return True
        for net, x, y, size, _d in data["vias"]:
            if net == pad["net"] and _seg_rect(x, y, x, y, size / 2, pad) <= 1e-6:
                return True
        return any(z["net"] == pad["net"] and _in_poly(pad["x"], pad["y"], z["pts"]) for z in p.zones)
    lost = sorted(f"{q['ref']}.{q['num']}" for q in pads if q["net"] and not q["net"].startswith("unconnected-") and not touches(q))
    if lost:
        raise RuntimeError(f"{ROUTES.name} no longer reaches the pads {lost}: lay the board out again and rewrite the file")


def _seg_rect(x1, y1, x2, y2, r, pad):
    """Gap between a track (or via) of radius r and a pad: 0 or less when the copper overlaps."""
    hw, hh = pad["w"] / 2, pad["h"] / 2
    best = 1e9
    for k in range(101):
        x, y = x1 + (x2 - x1) * k / 100, y1 + (y2 - y1) * k / 100
        best = min(best, math.hypot(max(abs(x - pad["x"]) - hw, 0), max(abs(y - pad["y"]) - hh, 0)) - r)
    return best


def _in_poly(x, y, pts):
    inside = False
    for (xi, yi), (xj, yj) in zip(pts, pts[1:] + pts[:1]):
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
    return inside


def load():
    p = Project("Load", [(0, 0), (W, 0), (W, H), (0, H)], clearance=0.15)
    for ref, sym, fp, value, x, y, rot, pins in PARTS:
        pn = _pins(pins)
        p.add(ref, sym, fp, value, x if x is not None else 0, y if y is not None else 0, rot, nets=pn,
              sheet="Cable" if ref == "J10" else "", variant=1 if ref in ("U7", "D6") else 0)
        if x is None:
            p.parts[ref].x = None
    # automatic placement: the control part on the left, the supply on the right
    left = [r for r, *_ in PARTS if p.parts[r].x is None and r not in ("J9", "D9", "J10", "U5", "FB1", "C12", "C14", "C46", "C9", "C10", "R34",
                                                                       "R36", "R37", "C43", "C44", "R38", "C45", "R22", "R23", "R33", "D6", "D7",
                                                                       "R24", "R26", "R30", "R31", "U2", "R20", "C21")]
    for q in p.parts.values():
        if q.x is None:
            q.x = q.y = -1000.0
    _auto_place(p, ["U4"] + [r for r in left if r != "U4"], LEFT)
    right = [r for r in ("U5", "FB1", "C12", "C14", "C46", "C9", "C10", "R34", "R36", "R37", "C43", "C44", "R38", "C45", "J10", "J9",
                         "R22", "R23", "R33", "D6", "D7", "R24", "R26", "R30", "R31", "U2", "R20", "C21", "D9") if r in p.parts]
    _auto_place(p, right, RIGHT)
    for ref, (x, y, rot) in BESIDE.items():
        p.parts[ref].x, p.parts[ref].y, p.parts[ref].rot = x, y, rot
    # copper by hand
    for layer in ("B.Cu", "F.Cu"):
        p.zone("/V_Load", layer, V_BAND, priority=3, connect="solid", clearance=0.7, name=f"V_Load {layer}")
        p.zone("/SP1", layer, SP1, priority=3, connect="solid", clearance=0.7, name=f"SP1 {layer}")
        p.zone("/SP2", layer, SP2, priority=3, connect="solid", clearance=0.7, name=f"SP2 {layer}")
        p.zone("Net-(U16-SW)", layer, SW, priority=3, connect="solid", name=f"SW {layer}")
    for layer in ("B.Cu", "F.Cu"):
        p.zone("GND", layer, [(0.3, 0.3), (W - 0.3, 0.3), (W - 0.3, H - 0.3), (0.3, H - 0.3)], priority=0, clearance=0.7, name=f"GND {layer}")
    _frozen(p)
    p.extra_labels.append(("U5", "1", "SN1"))
    return p
