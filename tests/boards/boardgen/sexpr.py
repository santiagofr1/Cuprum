"""Writer of KiCad s-expressions: nested lists in, text out.

A node is a list whose first item is its name. Strings are quoted, `Sym` strings are written bare, numbers are written
without trailing zeros, True/False become yes/no.
"""
import uuid


class Sym(str):
    """A bare word (yes, smd, rect ...)."""


def num(v):
    """Number as KiCad writes it: at most 6 decimals, no trailing zeros, no '-0'."""
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def uid(*path):
    """Deterministic uuid of an object path (board name first)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "cuprum-boardgen/" + "/".join(str(p) for p in path)))


def quote(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _atom(x, head=False):
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, (int, float)):
        return num(x)
    if isinstance(x, Sym) or head:
        return str(x)
    return quote(x)


def dumps(node, depth=0):
    """Text of one node, indented with tabs like KiCad does."""
    pad = "\t" * depth
    items = list(node)
    if not any(isinstance(i, list) for i in items):
        return pad + "(" + " ".join(_atom(x, k == 0) for k, x in enumerate(items)) + ")"
    first = next(k for k, i in enumerate(items) if isinstance(i, list))
    out = [pad + "(" + " ".join(_atom(x, k == 0) for k, x in enumerate(items[:first]))]
    out += [dumps(i, depth + 1) for i in items[first:]]
    out.append(pad + ")")
    return "\n".join(out)


def write(path, node):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(dumps(node) + "\n")
