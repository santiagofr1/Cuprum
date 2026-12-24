"""Fab limits that depend on the board: annular rings, and track width / spacing by the copper weight of each layer.

integrity.py appends rules_text() to fab/<fab>.kicad_dru; being later in the file, a (layer ...) rule takes precedence
over the fixed one. Sources (read 2026-12-03): https://jlcpcb.com/capabilities/pcb-capabilities and
https://www.pcbway.com/capabilities.html; "generic" is Cuprum's own conservative default. The solder mask bridge and
PCBWay's inner layer hole to copper figures were read on 2026-12-24 from the same two pages."""

UM_PER_OZ = 35.0

# (copper weight oz, min track mm, min spacing mm), lightest first; a lighter layer than the first class uses the first
_JLC_HEAVY = [(2.5, 0.20, 0.20), (3.5, 0.25, 0.25), (4.5, 0.30, 0.30)]
_JLC_2L = [(1, 0.10, 0.10), (2, 0.16, 0.16)] + _JLC_HEAVY
_JLC_ML = [(1, 0.09, 0.09), (2, 0.15, 0.15)] + _JLC_HEAVY
_PCBWAY = [(1, 0.10, 0.10), (2, 0.152, 0.178), (3, 0.203, 0.254)]
_GENERIC = [(1, 0.15, 0.15), (2, 0.20, 0.20), (3, 0.30, 0.30)]
VIA_RING = {"generic": 0.15, "jlcpcb": 0.05, "pcbway": 0.15}

# Narrowest solder mask web between two openings, mm: {outer copper of 2 oz or more: (green mask, darkest mask)}.
# jlcpcb: "Soldermask bridge" (1 oz 0.10, black and white 0.13; 2 oz 0.20, any colour). pcbway: Advanced PCB table,
# "green solder mask bridge", normal process (below 2 oz 4 mil, variegated or black 4.5 mil; 2 oz or more 5 mil).
# generic: the stricter of those two, figure by figure.
MASK_BRIDGE = {"jlcpcb": {False: (0.10, 0.13), True: (0.20, 0.20)},
               "pcbway": {False: (0.1016, 0.1143), True: (0.127, 0.127)},
               "generic": {False: (0.1016, 0.13), True: (0.20, 0.20)}}


def pcbway_inner_hole(n_layers):
    """Min hole to copper on inner layers ("isolation ring", normal process: 4L 7, 6L 8, 8L 9, 10L or more 10 mil);
    None without inner layers."""
    if n_layers <= 2:
        return None
    return 0.1778 if n_layers <= 4 else 0.2032 if n_layers <= 6 else 0.2286 if n_layers <= 8 else 0.254


def unchecked(fab, n_layers):
    """What the fab publishes no value for, so the fab rules cannot check it."""
    if fab != "pcbway":
        return []
    where = "on the outer layers" if n_layers > 2 else "on any layer"
    return [f"hole to copper {where}", "silkscreen to pad distance (the DRC check reports silkscreen over openings)"]


def track_space_table(fab, n_layers):
    if fab == "jlcpcb":
        return _JLC_ML if n_layers > 2 else _JLC_2L
    return {"pcbway": _PCBWAY, "generic": _GENERIC}[fab]


def weight_class(um, table):
    """The row of `table` for a copper thickness: the class with the nearest nominal weight (35 um per oz), halfway
    going to the heavier one."""
    row = table[0]
    for lighter, heavier in zip(table, table[1:]):
        if um >= (lighter[0] + heavier[0]) / 2 * UM_PER_OZ - 1e-6:
            row = heavier
    return row


def pth_ring(fab, oz, n_layers):
    """Min annular ring of a plated through-hole pad; `oz` is the class of the heaviest copper layer."""
    if fab != "jlcpcb":
        return 0.15
    return 0.254 if oz >= 2 else 0.15 if n_layers > 2 else 0.18


def limits(fab, copper_um, n_layers):
    """The limits that apply to a board. `copper_um` is {canonical copper layer name: thickness in um}."""
    table = track_space_table(fab, n_layers)
    layers = {}
    for name, um in copper_um.items():
        oz, track, space = weight_class(um, table)
        layers[name] = {"copper_um": um, "oz": oz, "track_mm": track, "space_mm": space}
    heaviest = max(v["oz"] for v in layers.values())
    out = {"via_ring_mm": VIA_RING[fab], "pth_ring_mm": pth_ring(fab, heaviest, n_layers), "layers": layers}
    if fab == "pcbway" and pcbway_inner_hole(n_layers):
        out["inner_hole_mm"] = pcbway_inner_hole(n_layers)
    return out


def rules_text(lim):
    """The rules of limits() in .kicad_dru syntax."""
    def ring(what, mm, condition):
        return f'(rule "fab: min annular ring ({what})"\n  (constraint annular_width (min {mm:g}mm))\n  (condition "{condition}"))'
    out = [ring("via", lim["via_ring_mm"], "A.Type == 'Via'"),
           ring("PTH pad", lim["pth_ring_mm"], "A.Type == 'Pad' && A.Pad_Type == 'Through-hole'")]
    if "inner_hole_mm" in lim:
        out.append(f'(rule "fab: min hole to copper (inner layers)"\n  (layer inner)\n'
                   f'  (constraint hole_clearance (min {lim["inner_hole_mm"]:g}mm)))')
    for name, v in lim["layers"].items():
        for what, constraint, mm in (("track width", "track_width", v["track_mm"]), ("copper spacing", "clearance", v["space_mm"])):
            out.append(f'(rule "fab: min {what} {name}"\n  (layer "{name}")\n  (constraint {constraint} (min {mm:g}mm)))')
    return "\n".join(out) + "\n"
