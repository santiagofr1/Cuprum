"""Heights of components from their 3D models: kicad-cli writes the board as GLB (OpenCascade reads the STEP files) and the
bounds of each part are taken from the file. Only the JSON part of the GLB is read."""
import json
import math
import re
import struct

FAILED = re.compile(r"Could not add 3D model for (\S+?)\.?\s*$", re.M)
BOARD_MESH = "_PCB"
MM = 1000.0          # glTF is in metres; y is the normal of the board, up from its front


def command(pcb, out, refs):
    return ["kicad-cli", "pcb", "export", "glb", "-f", "-o", str(out), "--component-filter", ",".join(refs), str(pcb)]


def failed(output):
    """Refs kicad-cli says it could not add a model of: what it did add of them is not the whole part."""
    return set(FAILED.findall(output))


def _matrix(node):
    if "matrix" in node:
        m = node["matrix"]          # column major
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    rot = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
           [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
           [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    scale, move = node.get("scale", (1, 1, 1)), node.get("translation", (0, 0, 0))
    return [[rot[r][c] * scale[c] for c in range(3)] + [move[r]] for r in range(3)] + [[0, 0, 0, 1]]


def _multiply(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]


def _document(path):
    data = path.read_bytes()
    if data[:4] != b"glTF" or data[16:20] != b"JSON":
        raise ValueError("not a GLB file")
    return json.loads(data[20:20 + struct.unpack("<I", data[12:16])[0]])


def bounds(path):
    """(y range of the board body or None, {node name of a part: (lowest y, highest y)}), in mm."""
    doc = _document(path)
    nodes, meshes, accessors = doc.get("nodes", []), doc.get("meshes", []), doc.get("accessors", [])
    board, parts = [], {}
    identity = [[float(r == c) for c in range(4)] for r in range(4)]
    roots = doc["scenes"][doc.get("scene", 0)]["nodes"]
    todo = [(i, identity, None) for i in roots]
    while todo:
        index, above, part = todo.pop()
        node = nodes[index]
        matrix = _multiply(above, _matrix(node))
        name = node.get("name", "")
        if part is None and name and not name.startswith("=>"):
            part = name
        if "mesh" in node:
            mesh = meshes[node["mesh"]]
            ys = []
            for primitive in mesh["primitives"]:
                box = accessors[primitive["attributes"]["POSITION"]]
                for corner in range(8):
                    point = [box["max" if corner >> axis & 1 else "min"][axis] for axis in range(3)] + [1.0]
                    ys.append(sum(matrix[1][k] * point[k] for k in range(4)) * MM)
            if mesh.get("name", "").endswith(BOARD_MESH):
                board += ys
            elif part is not None:
                parts.setdefault(part, []).extend(ys)
        todo += [(child, matrix, part) for child in node.get("children", [])]
    return ((min(board), max(board)) if board else None), {n: (min(ys), max(ys)) for n, ys in parts.items()}


def heights(path, sides):
    """{ref: mm above its side of the board} of the parts of `sides` ({ref: 'F' or 'B'}) that the file holds."""
    board, parts = bounds(path)
    if board is None:
        raise ValueError("the board body is not in the 3D export")
    low, high = board
    return {r: round(max(0.0, parts[r][1] - high if side == "F" else low - parts[r][0]), 3)
            for r, side in sides.items() if r in parts}
