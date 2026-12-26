"""Insulation coordination tables of IEC 60664-1 and the rules to read them. No value here is from memory.

Sources, both public and read page by page (A is the official adoption of the standard, B the committee draft of the next
edition; every table below is the same in both, unless its comment says otherwise):

  A  IS 15382 (Part 1):2003, identical to IEC 60664-1:2002 (Tables 1, 2, 4, 7a, A.2 and clauses 2.7.1.3, 3.1, 3.2,
     3.3.3.2.2, 4.2)
     https://law.resource.org/pub/in/bis/S05/is.15382.1.2003.pdf
  B  IEC 109/166/CD, IEC 60664-1 edition 3, committee draft (Tables F.1, F.2, F.5, F.8a, A.2 and clauses 4.2, 5.2, 5.3, 5.4.3.2,
     6.7), published by BEAMA:
     https://www.beama.org.uk/static/c1c7dfdf-7e2b-4d9d-9340e9962f25c83c/Insulation-coordination-for-equipment-within-low-voltage-supply-systems-Part-1-Principlesrequirements-and-tests-Proposed-horizontal-standard.pdf

The published edition in force (IEC 60664-1:2020) was not read. The table numbers given are those of B, with those of A.

Not here, so never assumed: the printed wiring material columns of the creepage table (they need protection against pollution
that a board file cannot show; the general columns are larger), pollution degree 4, homogeneous fields (case B), working
voltages above 1000 V, frequencies above 30 kHz (IEC 60664-4), coatings (IEC 60664-3), solid insulation, and IEC 62368-1,
whose tables were not found in a source that can be cited.
"""
from bisect import bisect_left
from math import sqrt

STANDARD = "IEC 60664-1"
CREEPAGE_TABLE = "IEC 60664-1 Table F.5 (Table 4 of the 2002 edition)"
IMPULSE_TABLE = "IEC 60664-1 Table F.2, case A (Table 2 of the 2002 edition)"
RATIONALIZED_TABLE = "IEC 60664-1 Tables F.3 and F.4 (3a and 3b of the 2002 edition)"
PEAK_TABLE = "IEC 60664-1 Table F.8a, case A (Table 7a of the 2002 edition)"
MAINS_TABLE = "IEC 60664-1 Table F.1 (Table 1 of the 2002 edition)"
ALTITUDE_TABLE = "IEC 60664-1 Table A.2"
GROOVE_TABLE = "IEC 60664-1 clause 6.7, Table 1 (clause 4.2 of the 2002 edition)"

GROUPS = ("I", "II", "IIIa", "IIIb")       # by CTI: >= 600, 400-600, 175-400, 100-175 (B 5.3.2.4, A 2.7.1.3)
MAX_RMS = 1000.0
# short term temporary overvoltage of the mains, Un + this, V r.m.s. (B 5.4.3.2, A 3.3.3.2.2; both from IEC 60364-4-44);
# the long term one, Un + 250 V, asks less
TEMPORARY_V = 1200

# Table F.5 / 4, general columns: V r.m.s., then mm for PD1 and for PD2 and PD3 by material group (III is IIIa and IIIb)
RMS_V = (10, 12.5, 16, 20, 25, 32, 40, 50, 63, 80, 100, 125, 160, 200, 250, 320, 400, 500, 630, 800, 1000)
CREEPAGE = {
    (1, None): (0.08, 0.09, 0.1, 0.11, 0.125, 0.14, 0.16, 0.18, 0.2, 0.22, 0.25, 0.28, 0.32, 0.42, 0.56, 0.75, 1.0, 1.3, 1.8, 2.4, 3.2),
    (2, "I"): (0.4, 0.42, 0.45, 0.48, 0.5, 0.53, 0.56, 0.6, 0.63, 0.67, 0.71, 0.75, 0.8, 1.0, 1.25, 1.6, 2.0, 2.5, 3.2, 4.0, 5.0),
    (2, "II"): (0.4, 0.42, 0.45, 0.48, 0.5, 0.53, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.4, 1.8, 2.2, 2.8, 3.6, 4.5, 5.6, 7.1),
    (2, "III"): (0.4, 0.42, 0.45, 0.48, 0.5, 0.53, 1.1, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6, 2.0, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0),
    (3, "I"): (1.0, 1.05, 1.1, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0, 12.5),
    (3, "II"): (1.0, 1.05, 1.1, 1.2, 1.25, 1.3, 1.6, 1.7, 1.8, 1.9, 2.0, 2.1, 2.2, 2.8, 3.6, 4.5, 5.6, 7.1, 9.0, 11.0, 14.0),
    (3, "III"): (1.0, 1.05, 1.1, 1.2, 1.25, 1.3, 1.8, 1.9, 2.0, 2.1, 2.2, 2.4, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0, 12.5, 16.0),
}

# Tables F.3 and F.4 (3a and 3b): nominal voltage of the mains -> voltage rationalized for the creepage table, the column
# line to line of all systems, which is never below the line to earth ones
RATIONALIZED = {12.5: 12.5, 24: 25, 25: 25, 30: 32, 42: 50, 48: 50, 50: 50, 60: 63, 100: 100, 110: 125, 120: 125, 127: 125,
                150: 160, 200: 200, 208: 200, 220: 250, 230: 250, 240: 250, 300: 320, 380: 400, 400: 400, 415: 400, 440: 500,
                480: 500, 500: 500, 575: 630, 600: 630, 660: 630, 690: 630, 720: 800, 830: 800, 960: 1000, 1000: 1000}

# Table F.2 / 2 (case A, inhomogeneous field) and F.8a / 7a (case A): kV, then mm up to 2000 m
KV = (0.33, 0.4, 0.5, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10, 12, 15, 20, 25, 30)
IMPULSE = {
    1: (0.01, 0.02, 0.04, 0.06, 0.1, 0.15, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.5, 8.0, 11, 14, 18, 25, 33, 40),
    2: (0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.5, 8.0, 11, 14, 18, 25, 33, 40),
    3: (0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 1.0, 1.5, 2.0, 3.0, 4.0, 5.5, 8.0, 11, 14, 18, 25, 33, 40),
}
PEAK = (0.01, 0.02, 0.04, 0.06, 0.13, 0.26, 0.42, 0.76, 1.27, 1.8, 2.4, 3.8, 5.7, 7.9, 11.0, 15.2, 19, 25, 34, 44, 55)

# Table F.1 / 1: highest line-to-neutral voltage of the mains -> rated impulse voltage (V) for categories I to IV
MAINS_V = (50, 100, 150, 300, 600, 1000)
MAINS = ((330, 500, 800, 1500), (500, 800, 1500, 2500), (800, 1500, 2500, 4000), (1500, 2500, 4000, 6000),
         (2500, 4000, 6000, 8000), (4000, 6000, 8000, 12000))
CATEGORIES = ("I", "II", "III", "IV")
PREFERRED = (330, 500, 800, 1500, 2500, 4000, 6000, 8000, 12000)        # impulse voltages, B 4.2.2.1

# Table A.2: altitude (m) -> factor on clearances
ALTITUDE = ((2000, 1.0), (3000, 1.14), (4000, 1.29), (5000, 1.48), (6000, 1.70), (7000, 1.95), (8000, 2.25), (9000, 2.62),
            (10000, 3.02), (15000, 6.67), (20000, 14.5))

GROOVE = {1: 0.25, 2: 1.0, 3: 1.5}      # narrowest groove (mm) whose walls the creepage follows, by pollution degree


class NotImplementedRange(ValueError):
    """The tables that are here do not cover the case: it is not evaluated."""


def _interpolate(x, xs, ys):
    """Linear between rows (B 5.3.4 and footnote 5 of Table F.2); below the first row, the first row. Returns (value, row text)."""
    i = bisect_left(xs, x)
    if i == 0:
        return ys[0], f"row {xs[0]:g}"
    if i == len(xs):
        raise NotImplementedRange(f"above the last row, {xs[-1]:g}")
    if abs(xs[i] - x) < 1e-9:
        return ys[i], f"row {xs[i]:g}"
    a, b = xs[i - 1], xs[i]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - a) / (b - a), f"between rows {a:g} and {b:g}"


def creepage_mm(volts_rms, pollution, group):
    """(mm, where in the table) of basic or functional insulation at a working voltage (V r.m.s.)."""
    if pollution not in (1, 2, 3):
        raise NotImplementedRange(f"pollution degree {pollution}")
    if volts_rms > MAX_RMS:
        raise NotImplementedRange(f"working voltages above {MAX_RMS:g} V r.m.s.")
    column = None
    if pollution > 1:
        if group not in GROUPS:
            raise NotImplementedRange(f"material group {group}")
        column = "III" if group.startswith("III") else group
    mm, row = _interpolate(volts_rms, RMS_V, CREEPAGE[pollution, column])
    return mm, f"{row} V, pollution degree {pollution}" + (f", material group {column}" if column else ", all material groups")


def creepage_volts(volts_rms, mains_v):
    """The voltage (V r.m.s.) to read the creepage table with for basic insulation of a circuit fed directly from the mains:
    the rationalized one of the working voltage or of the mains (`mains_v`, line to neutral), never below the working voltage
    (A 2.2.1.1.1: the rationalized voltages are the minimum to be used)."""
    return max(volts_rms, *(RATIONALIZED.get(v, 0) for v in (volts_rms, mains_v)))


def impulse_clearance_mm(volts, pollution):
    """(mm, where) of the clearance that withstands an impulse voltage (V), up to 2000 m."""
    if pollution not in IMPULSE:
        raise NotImplementedRange(f"pollution degree {pollution}")
    mm, row = _interpolate(volts / 1000, KV, IMPULSE[pollution])
    return mm, f"{row} kV, pollution degree {pollution}"


def peak_clearance_mm(volts):
    """(mm, where) of the clearance that withstands a steady or recurring peak voltage (V), up to 2000 m."""
    mm, row = _interpolate(volts / 1000, KV, PEAK)
    return mm, f"{row} kV peak"


def mains_impulse_v(line_to_neutral, category):
    """(V, where) of the rated impulse voltage of equipment fed from the mains."""
    if category not in CATEGORIES:
        raise NotImplementedRange(f"overvoltage category {category}")
    for top, row in zip(MAINS_V, MAINS):
        if line_to_neutral <= top:
            return row[CATEGORIES.index(category)], f"row up to {top} V line to neutral, category {category}"
    raise NotImplementedRange(f"mains above {MAINS_V[-1]} V line to neutral")


def reinforced_impulse_v(basic):
    """(V, rule) of reinforced insulation: one step up in the preferred series, or 160 % of a value outside it (B 5.2.5,
    A 3.1.5)."""
    if basic in PREFERRED:
        i = PREFERRED.index(basic)
        if i + 1 == len(PREFERRED):
            raise NotImplementedRange(f"reinforced insulation above the preferred series ({basic:g} V basic)")
        return PREFERRED[i + 1], "one step up in the preferred series"
    return 1.6 * basic, "160 % of the basic value"


def altitude_factor(metres):
    """(factor on clearances, where). Between two rows the upper one: no interpolation between altitudes (B 5.2.3.4)."""
    for top, factor in ALTITUDE:
        if metres <= top:
            return factor, f"row {top} m"
    raise NotImplementedRange(f"altitudes above {ALTITUDE[-1][0]} m")


def groove_mm(pollution, clearance=None):
    """Narrowest slot the creepage has to follow; a third of the required clearance when that is under 3 mm."""
    x = GROOVE[pollution]
    return min(x, clearance / 3) if clearance is not None and clearance < 3 else x


def clearance_mm(kind, pollution, altitude_m, impulse_v, peak_v, mains_v=None):
    """(mm, [steps in words]) of the clearance of an insulation: the largest of what the impulse voltage, the working peak
    voltage and the temporary overvoltage of the mains ask (B 5.2.5, A 3.1), times the altitude factor. The first step says
    which of them governs. `impulse_v` is that of basic insulation; reinforced steps it up, and takes 160 % of the other two
    (B 5.2.5). `mains_v` (line to neutral, r.m.s.) only for a circuit connected to the mains; functional insulation has no
    temporary overvoltage (B 5.2.4)."""
    steps, factor = [], 1.0
    if kind == "reinforced":
        impulse_v, rule = reinforced_impulse_v(impulse_v)
        steps.append(f"reinforced: {impulse_v:g} V impulse ({rule}) and 160 % of the peak and temporary voltages")
        factor = 1.6
    mm, where = impulse_clearance_mm(impulse_v, pollution)
    asked = [(mm, "impulse voltage", IMPULSE_TABLE, where)]
    mm, where = peak_clearance_mm(factor * peak_v)
    asked.append((mm, "working peak voltage", PEAK_TABLE, where))
    if mains_v is not None and kind != "functional":
        mm, where = peak_clearance_mm(factor * sqrt(2) * (mains_v + TEMPORARY_V))
        asked.append((mm, f"temporary overvoltage of the mains ({mains_v:g} V + {TEMPORARY_V} V r.m.s.)", PEAK_TABLE, where))
    mm, criterion, table, where = max(asked, key=lambda x: x[0])
    steps.insert(0, f"governed by the {criterion}: {table}, {where}")
    altitude, row = altitude_factor(altitude_m)
    if altitude != 1:
        steps.append(f"x {altitude:g} for altitude ({ALTITUDE_TABLE}, {row})")
    return mm * altitude, steps


def required_creepage_mm(kind, pollution, group, volts_rms, clearance=None, mains_v=None):
    """(mm, [steps]) of the creepage of an insulation: the table value, twice it for reinforced (B 5.3.5, A 3.2.3), and never
    less than the required clearance (B 5.3.2.5, A 3.2.1.5). `mains_v` (line to neutral, r.m.s.) only for a circuit connected
    to the mains: basic and reinforced insulation then take the rationalized voltage (B 5.3.5); functional insulation keeps
    the working voltage."""
    volts = volts_rms if mains_v is None or kind == "functional" else creepage_volts(volts_rms, mains_v)
    mm, where = creepage_mm(volts, pollution, group)
    steps = [f"{CREEPAGE_TABLE}, {where}"]
    if volts != volts_rms:
        steps.append(f"mains voltage rationalized to {volts:g} V ({RATIONALIZED_TABLE})")
    if kind == "reinforced":
        mm *= 2
        steps.append("x 2 for reinforced")
    if clearance is not None and clearance > mm:
        mm = clearance
        steps.append("raised to the required clearance")
    return mm, steps
