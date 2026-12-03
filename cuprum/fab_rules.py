"""Fab limits that depend on the board: annular rings, and track width / spacing by the copper weight of each layer.

integrity.py appends rules_text() to fab/<fab>.kicad_dru; being later in the file, a (layer ...) rule takes precedence
over the fixed one. Sources (read 2026-12-03): https://jlcpcb.com/capabilities/pcb-capabilities and
https://www.pcbway.com/capabilities.html; "generic" is Cuprum's own conservative default."""

UM_PER_OZ = 35.0

# (copper weight oz, min track mm, min spacing mm), lightest first; a lighter layer than the first class uses the first
_JLC_HEAVY = [(2.5, 0.20, 0.20), (3.5, 0.25, 0.25), (4.5, 0.30, 0.30)]
_JLC_2L = [(1, 0.10, 0.10), (2, 0.16, 0.16)] + _JLC_HEAVY
_JLC_ML = [(1, 0.09, 0.09), (2, 0.15, 0.15)] + _JLC_HEAVY
_PCBWAY = [(1, 0.10, 0.10), (2, 0.152, 0.178), (3, 0.203, 0.254)]
_GENERIC = [(1, 0.15, 0.15), (2, 0.20, 0.20), (3, 0.30, 0.30)]
VIA_RING = {"generic": 0.15, "jlcpcb": 0.05, "pcbway": 0.15}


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
    return {"via_ring_mm": VIA_RING[fab], "pth_ring_mm": pth_ring(fab, heaviest, n_layers), "layers": layers}


def rules_text(lim):
    """The rules of limits() in .kicad_dru syntax."""
    def ring(what, mm, condition):
        return f'(rule "fab: min annular ring ({what})"\n  (constraint annular_width (min {mm:g}mm))\n  (condition "{condition}"))'
    out = [ring("via", lim["via_ring_mm"], "A.Type == 'Via'"),
           ring("PTH pad", lim["pth_ring_mm"], "A.Type == 'Pad' && A.Pad_Type == 'Through-hole'")]
    for name, v in lim["layers"].items():
        for what, constraint, mm in (("track width", "track_width", v["track_mm"]), ("copper spacing", "clearance", v["space_mm"])):
            out.append(f'(rule "fab: min {what} {name}"\n  (layer "{name}")\n  (constraint {constraint} (min {mm:g}mm)))')
    return "\n".join(out) + "\n"
