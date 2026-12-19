"""S-expressions, the syntax of the KiCad files: "(name atom (child ...))" becomes [name, atom, [child, ...]], every atom a string."""
import re

TOKEN = re.compile(r'[()]|"(?:[^"\\]|\\.)*"|[^\s()"]+', re.S)
ESCAPE = re.compile(r"\\(.)", re.S)
CONTROL = {"n": "\n", "r": "\r", "t": "\t"}


def parse(text):
    """The first expression of `text`. Raises ValueError when the parentheses do not match."""
    top = []
    stack = []
    node = top
    for t in TOKEN.findall(text):
        if t == "(":
            stack.append(node)
            new = []
            node.append(new)
            node = new
        elif t == ")":
            if not stack:
                raise ValueError("unexpected ')'")
            node = stack.pop()
        elif t[0] == '"':
            node.append(ESCAPE.sub(lambda m: CONTROL.get(m.group(1), m.group(1)), t[1:-1]) if "\\" in t else t[1:-1])
        else:
            node.append(t)
    if stack or not top or not isinstance(top[0], list):
        raise ValueError("the file is cut short" if stack else "not an s-expression")
    return top[0]


def children(node, name):
    return [c for c in node if type(c) is list and c and c[0] == name]


def child(node, name):
    for c in node:
        if type(c) is list and c and c[0] == name:
            return c
    return None


def atom(node, name, default=None):
    """The first value of the child `name`: (width 0.3) -> "0.3"."""
    c = child(node, name)
    return c[1] if c and len(c) > 1 else default


def number(node, name, default=None):
    v = atom(node, name)
    return default if v is None else float(v)


def point(node, name):
    c = child(node, name)
    return None if c is None else (float(c[1]), float(c[2]))


def flag(node, name):
    """Is the option on? KiCad writes it as (name yes), (name) or the bare word."""
    c = child(node, name)
    return name in node[1:] if c is None else len(c) < 2 or c[1] == "yes"
