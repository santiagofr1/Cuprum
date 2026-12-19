"""Results to bytes and back: JSON for the structure, compressed blocks for the arrays.

Not pickle: the stored results live in the folder of the project, which people share, and reading a pickle runs code. Here only the
classes of `_classes` can come out of a file."""
import dataclasses
import json
import struct
import zlib
from functools import lru_cache

import numpy as np

MAGIC = b"CUPRUM1\n"
MAX_BYTES = 1 << 31                     # of one array once decompressed


@lru_cache(maxsize=1)
def _classes():
    """{name: class} of what may be stored. A field named in the class's DERIVED is not: `derive()` works it out again."""
    from ..checks import Finding, Result
    from ..checks.thermal_data import Outcome
    from ..geometry import Grid
    from ..solvers.dc import DCResult, Stack
    from ..solvers.sections import Sections
    from ..solvers.thermal import Solution
    from ..solvers.thermal_board import ThermalResult
    from ..values import Value
    return {c.__name__: c for c in (Finding, Result, Outcome, Grid, DCResult, Stack, Sections, Solution, ThermalResult, Value)}


def dumps(value):
    arrays, names = [], {c: n for n, c in _classes().items()}

    def plain(v):
        if v is None or isinstance(v, (bool, int, float, str)) and not isinstance(v, np.generic):
            return v
        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            arrays.append(v)
            return {"$array": len(arrays) - 1}
        if isinstance(v, bytes):
            return {"$bytes": plain(np.frombuffer(v, np.uint8))}
        if isinstance(v, list):
            return [plain(x) for x in v]
        if isinstance(v, tuple):
            return {"$tuple": [plain(x) for x in v]}
        if isinstance(v, dict):
            if all(type(k) is str and not k.startswith("$") for k in v):
                return {k: plain(x) for k, x in v.items()}
            return {"$dict": [[plain(k), plain(x)] for k, x in v.items()]}
        if type(v) in names:
            stored = getattr(v, "STORED", None) or [f.name for f in dataclasses.fields(v) if f.name not in getattr(v, "DERIVED", ())]
            return {"$class": names[type(v)], "fields": {n: plain(getattr(v, n)) for n in stored}}
        raise TypeError(f"cannot be stored: {type(v)}")
    tree = plain(value)
    blocks = [zlib.compress(np.ascontiguousarray(a).tobytes(), 1) for a in arrays]
    head = json.dumps({"value": tree, "arrays": [[a.dtype.str, a.shape, len(b)] for a, b in zip(arrays, blocks)]},
                      separators=(",", ":"), ensure_ascii=False).encode()
    return b"".join([MAGIC, struct.pack("<Q", len(head)), head, *blocks])


def loads(data):
    """Raises ValueError, KeyError or TypeError when `data` is not what `dumps` writes."""
    if data[:8] != MAGIC:
        raise ValueError("not a stored result")
    (size,) = struct.unpack_from("<Q", data, 8)
    head, at, arrays = json.loads(data[16:16 + size]), 16 + size, []
    for dtype, shape, length in head["arrays"]:
        kind = np.dtype(dtype)
        if kind.kind not in "biuf" or length < 0 or at + length > len(data):
            raise ValueError("damaged array")
        want = int(np.prod(shape, dtype=np.int64)) * kind.itemsize
        if not 0 <= want <= MAX_BYTES:
            raise ValueError("array too large")
        raw = zlib.decompressobj().decompress(data[at:at + length], want) if want else b""
        arrays.append(np.frombuffer(bytearray(raw), kind).reshape(shape))
        at += length
    classes = _classes()

    def build(v):
        if isinstance(v, list):
            return [build(x) for x in v]
        if not isinstance(v, dict):
            return v
        if "$array" in v:
            return arrays[v["$array"]]
        if "$bytes" in v:
            return build(v["$bytes"]).tobytes()
        if "$tuple" in v:
            return tuple(build(x) for x in v["$tuple"])
        if "$dict" in v:
            return {build(k): build(x) for k, x in v["$dict"]}
        if "$class" in v:
            made = classes[v["$class"]](**{k: build(x) for k, x in v["fields"].items()})
            if getattr(made, "DERIVED", ()):
                made.derive()
            return made
        return {k: build(x) for k, x in v.items()}
    return build(head["value"])
