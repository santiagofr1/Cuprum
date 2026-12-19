"""The stackup of a board, read from its file."""
from pathlib import Path

from .sexpr import child, children, parse

DEFAULT_BOARD_MM = 1.6


def read_stackup(node):
    """Copper thickness per layer (um), dielectrics and board thickness from the (stackup ...) of the file.

    Falls back to 35 um / 1.6 mm with provenance 'default' when there is none (None)."""
    result = {"copper_um": {}, "dielectrics": [], "board_thickness_mm": DEFAULT_BOARD_MM, "provenance": "default"}
    total, any_layer = 0.0, False
    for layer in children(node or [], "layer"):
        typ, th = child(layer, "type"), child(layer, "thickness")
        if not typ or not th:
            continue
        try:
            mm = float(th[1])
        except (ValueError, IndexError):
            continue
        any_layer = True
        total += mm
        if typ[1] == "copper":
            result["copper_um"][layer[1]] = round(mm * 1000, 3)
        elif typ[1] in ("core", "prepreg"):
            result["dielectrics"].append({"name": layer[1], "type": typ[1], "thickness_mm": mm})
    if any_layer:
        result["provenance"] = "inferred"
        result["board_thickness_mm"] = round(total, 4)
    return result


def parse_stackup(pcb_path):
    """read_stackup of a board file (None: no file)."""
    if pcb_path is None:
        return read_stackup(None)
    root = parse(Path(pcb_path).read_text(encoding="utf-8", errors="replace"))
    return read_stackup(child(child(root, "setup") or [], "stackup"))
