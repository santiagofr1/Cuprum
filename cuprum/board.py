"""Load a board with pcbnew and read its stackup."""
import re
import sys
from pathlib import Path

sys.path.append("/usr/lib/python3/dist-packages")
import pcbnew  # noqa: E402

DEFAULT_COPPER_UM = 35.0
DEFAULT_BOARD_MM = 1.6


def load_board(path, fill=True):
    board = pcbnew.LoadBoard(str(path))
    if fill:
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    return board


def copper_layers(board):
    """[(layer_id, name)] in stack order, F.Cu first."""
    return [(i, board.GetLayerName(i)) for i in board.GetEnabledLayers().CuStack()]


def parse_sexpr(text):
    """Minimal s-expression parser: lists of atoms (str) and sub-lists."""
    tokens = re.findall(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()"]+', text)
    stack = [[]]
    for t in tokens:
        if t == "(":
            stack.append([])
        elif t == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif t[0] == '"':
            stack[-1].append(t[1:-1].replace('\\"', '"'))
        else:
            stack[-1].append(t)
    return stack[0]


def _find(node, name):
    for c in node:
        if isinstance(c, list) and c and c[0] == name:
            return c
    return None


def parse_stackup(pcb_path):
    """Copper thickness per layer (um), dielectrics and board thickness from the file text.

    Falls back to 35 um / 1.6 mm with provenance 'default' when the file has no stackup.
    """
    result = {"copper_um": {}, "dielectrics": [], "board_thickness_mm": DEFAULT_BOARD_MM,
              "provenance": "default"}
    text = Path(pcb_path).read_text(encoding="utf-8", errors="replace")
    i = text.find("(stackup")
    if i < 0:
        return result
    depth, j = 0, i
    while j < len(text):
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    tree = parse_sexpr(text[i:j + 1])
    stackup = tree[0] if tree else []
    total, any_layer = 0.0, False
    for node in stackup:
        if not (isinstance(node, list) and node and node[0] == "layer" and len(node) > 1):
            continue
        typ, th = _find(node, "type"), _find(node, "thickness")
        if not typ or not th:
            continue
        try:
            mm = float(th[1])
        except (ValueError, IndexError):
            continue
        any_layer = True
        total += mm
        if typ[1] == "copper":
            result["copper_um"][node[1]] = round(mm * 1000, 3)
        elif typ[1] in ("core", "prepreg"):
            result["dielectrics"].append({"name": node[1], "type": typ[1], "thickness_mm": mm})
    if any_layer:
        result["provenance"] = "inferred"
        result["board_thickness_mm"] = round(total, 4)
    return result
