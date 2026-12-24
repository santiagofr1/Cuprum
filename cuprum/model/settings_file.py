"""cuprum.toml on disk: changing it without losing what a person wrote, and bringing old files up to date.

A file is cut into the part before the first [table] and one block per table (with the comment lines right above
its header). Only the keys whose value changes are edited, with tomlkit; a new table is a new block; a removed
one takes its comment along. Blocks that nothing touches are written back byte for byte."""
import math
import threading
import tomllib
from pathlib import Path

import tomlkit

from ..files import write_atomic
from .settings import SCHEMA, TREE, declared_from_dict

LOCK = threading.RLock()    # a migration never overwrites a save that happens meanwhile
HEADER = "# Cuprum settings for {}. Only values you declared are stored; the rest is inferred on every run.\n"


class SettingsError(ValueError):
    """The file cannot be used or written."""


def version(data) -> int:
    """`schema` of a parsed file; 0 when it has none (or nonsense)."""
    v = data.get("schema", 0)
    return v if type(v) is int and v > 0 else 0


def parse(text, name="cuprum.toml") -> dict:
    """The content of a file; SettingsError when a newer Cuprum wrote it."""
    data = tomllib.loads(text)
    if version(data) > SCHEMA:
        raise SettingsError(f"{name} has schema {version(data)}, and this Cuprum only reads up to {SCHEMA}: "
                            "update Cuprum. The file was not changed.")
    return data


# ---- values ----
def _render(value) -> str:
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_render(v)}" for k, v in value.items()) + " }" if value else "{}"
    if isinstance(value, (list, tuple)):
        if value and isinstance(value[0], dict):
            return "[ " + ", ".join(_render(v) for v in value) + " ]"
        return "[" + ", ".join(_render(v) for v in value) + "]"
    return tomlkit.item(value).as_string()


def _key(name) -> str:
    return tomlkit.key(name).as_string()


def _item(value):
    return tomlkit.parse(f"v = {_render(value)}\n").item("v")


def _same(a, b) -> bool:
    if isinstance(a, dict) or isinstance(b, dict):
        return isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        return (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b)
                and all(map(_same, a, b)))
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _view(declared) -> dict:
    """What a Declared is in the structure of the file."""
    d = declared.to_dict()
    run = ({"checks": declared.checks} if declared.checks is not None else {}) | declared.run
    return {"environment": d["environment"], "corners": d.get("corners", {}),
            "nets": {n: d["nets"][n] for n in sorted(d["nets"])}, "currents": d["currents"],
            "parts": {r: d["parts"][r] for r in sorted(d["parts"])},
            **{k: {n: d[k][n] for n in sorted(d.get(k, {}))} for k in ("heatsinks", *TREE)},
            "insulation": d.get("insulation", {}), "barriers": {n: d["barriers"][n] for n in sorted(d.get("barriers", {}))},
            "filters": {n: d["filters"][n] for n in sorted(d.get("filters", {}))},
            "measurements": {n: d["measurements"][n] for n in sorted(d.get("measurements", {}))},
            "enclosure": {n: d["enclosure"][n] for n in sorted(d.get("enclosure", {}))}, "mounting": d.get("mounting", {}),
            "holes": {n: d["holes"][n] for n in sorted(d.get("holes", {}))},
            "accept": declared.accepted, "run": run, "what_if": d.get("what_if", {})}


# ---- blocks ----
def _parses(text) -> bool:
    try:
        tomllib.loads(text)
        return True
    except tomllib.TOMLDecodeError:
        return False


class _Block:
    """One [table] or [[array]] entry; the root (no header) has path ()."""

    def __init__(self, lead="", header="", body="", new=False):
        self.lead, self.header, self.new = lead, header, new
        lines = body.splitlines(keepends=True)
        end = len(lines)
        # blank lines and comments at the end stay after new keys; not the ones inside a multiline value
        while end and lines[end - 1].strip()[:1] in ("", "#") and _parses("".join(lines[:end - 1])):
            end -= 1
        self.doc = tomlkit.parse("".join(lines[:end]))
        self.tail = "".join(lines[end:])
        self.path, self.array = (), False
        if header:
            node = tomllib.loads(header)
            path = []
            while node:
                key, node = next(iter(node.items()))
                path.append(key)
                if isinstance(node, list):
                    self.array, node = True, node[0]
            self.path = tuple(path)

    def text(self):
        core = self.doc.as_string()
        if core and not core.endswith("\n"):
            core += "\n"
        return self.lead + self.header + core + self.tail


class _File:
    def __init__(self, text):
        lines = text.splitlines(keepends=True)
        heads = [i for i, line in enumerate(lines)
                 if line.lstrip().startswith("[") and _parses(line) and _parses("".join(lines[:i]))]
        leads = []
        for n, i in enumerate(heads):
            floor = heads[n - 1] + 1 if n else 0
            j = i
            while j > floor and lines[j - 1].lstrip().startswith("#"):
                j -= 1
            leads.append(i if j == 0 else j)        # comments at the top of the file are of the file
        ends = leads[1:] + [len(lines)]
        self.root = _Block(body="".join(lines[:leads[0] if leads else len(lines)]))
        self.blocks = [_Block("".join(lines[a:i]), lines[i] if lines[i].endswith("\n") else lines[i] + "\n",
                              "".join(lines[i + 1:b])) for a, i, b in zip(leads, heads, ends)]

    def text(self):
        out = self.root.text()
        for n, b in enumerate(self.blocks):
            before = self.blocks[n - 1] if n else self.root
            if out and (b.new or before.new):
                out = out.rstrip("\n") + "\n\n"
            out += b.text()
        return out.rstrip("\n") + "\n" if out.strip() else ""

    def set_schema(self):
        if "schema" in self.root.doc:
            self.root.doc["schema"] = _item(SCHEMA)
            return
        lines = self.root.text().splitlines(keepends=True)
        at = 0
        while at < len(lines) and lines[at].strip()[:1] in ("", "#"):
            at += 1
        head, rest = "".join(lines[:at]).rstrip("\n"), "".join(lines[at:])
        text = (head + "\n\n" if head else "") + f"schema = {_render(SCHEMA)}\n"
        if rest:
            text += rest
        elif self.blocks:
            text += "\n"
        self.root = _Block(body=text)

    # ---- tables ----
    def _own(self, path):
        return next((b for b in self.blocks if not b.array and b.path == path), None)

    def locate(self, path, create=False):
        """(block, mapping that holds the keys of the table `path`), or None."""
        block = self._own(path)
        if block:
            return block, block.doc
        for i in range(len(path) - 1, -1, -1):
            block = self._own(path[:i]) if i else self.root
            if block is None:
                continue
            node = block.doc
            for depth, part in enumerate(path[i:]):
                if part in node and isinstance(node[part], dict):
                    node = node[part]
                    continue
                if create and isinstance(node, tomlkit.items.InlineTable):   # it cannot get a [header] of its own
                    for missing in path[i + depth:]:
                        node[missing] = tomlkit.inline_table()
                        node = node[missing]
                    return block, node
                break
            else:
                return block, node
        if not create:
            return None
        block = _Block(header="[" + ".".join(_quoted(path, n) for n in range(len(path))) + "]\n", new=True)
        self.blocks.append(block)
        return block, block.doc

    def drop_empty(self, path):
        found = self.locate(path)
        if not found or len(found[1]):
            return
        block, _node = found
        if block.path == path and block is not self.root:
            self.blocks.remove(block)
            return
        node = block.doc
        for part in path[len(block.path):-1]:
            node = node[part]
        del node[path[-1]]
        if len(path) - 1 > len(block.path):
            self.drop_empty(path[:-1])

    def table(self, path, old, new):
        """Apply to the table `path` what changed between the values `old` and `new`."""
        if _same(old, new):
            return
        for k in dict.fromkeys([*old, *new]):
            a, b = old.get(k), new.get(k)
            if k == "proposed":
                continue
            if (isinstance(a, dict) or isinstance(b, dict)) and self.locate(path + (k,)):
                if all(v is None or isinstance(v, dict) for v in (a, b)):
                    self.table(path + (k,), a or {}, b or {})
                    continue
                if isinstance(a, dict):             # a table that becomes a number: the table goes first
                    self.table(path + (k,), a, {})
            if k in old and k in new and _same(a, b):
                continue
            if k in new:
                _set(self.locate(path, create=True)[1], k, b)
            else:
                found = self.locate(path)
                if found and k in found[1]:
                    del found[1][k]
        # the marks follow the values, also ones left in the file for keys that were not there
        found = self.locate(path)
        if found:
            marks = new.get("proposed")
            node = found[1]
            if marks and not ("proposed" in node and _same(node["proposed"].unwrap(), marks)):
                _set(node, "proposed", marks)
            elif not marks and "proposed" in node:
                del node["proposed"]
        if not new:
            self.drop_empty(path)

    # ---- arrays of tables ----
    def entries(self, name, old, new, key):
        """[[name]]: the entries are matched with `key`, edited in place and put in the order of `new`."""
        if _same(old, new):
            return
        groups = []
        for b in self.blocks:
            if b.path == (name,) and b.array:
                groups.append([b])
            elif b.path[:1] == (name,) and groups:
                groups[-1].append(b)
        if name in self.root.doc:                   # written as name = [...]
            if new:
                _set(self.root.doc, name, new)
            else:
                del self.root.doc[name]
            return
        owned = {id(b) for g in groups for b in g}      # before an entry drops some of its blocks
        starts = {id(g[0]) for g in groups}
        free = list(range(len(old)))
        ordered = []
        for entry in new:
            i = next((i for i in free if i < len(groups) and key(old[i]) == key(entry)), None)
            if i is None:
                group = [_Block(header=f"[[{_key(name)}]]\n", new=True)]
                for k, v in entry.items():
                    _set(group[0].doc, k, v)
            else:
                free.remove(i)
                group = groups[i]
                self._entry(group, old[i], entry)
            ordered.append(group)
        out, slot = [], 0
        for b in self.blocks:
            if id(b) not in owned:
                out.append(b)
            elif id(b) in starts:
                if slot < len(ordered):
                    out += ordered[slot]
                slot += 1
        rest = [b for g in ordered[slot:] for b in g]
        at = max((i + 1 for i, b in enumerate(out) if b.path[:1] == (name,)), default=len(out))
        out[at:at] = rest
        self.blocks = out

    @staticmethod
    def _entry(group, old, new):
        doc = group[0].doc
        for k in dict.fromkeys([*old, *new]):
            if k in old and k in new and _same(old[k], new[k]):
                continue
            if k == "injections" and k not in doc:     # written as [[currents.injections]]
                group[1:] = [b for b in group[1:] if b.path[1:2] != (k,)]
            if k not in new:
                if k in doc:
                    del doc[k]
            elif k == "injections" and k in doc:
                _set_injections(doc, new[k])
            else:
                _set(doc, k, new[k])


def _quoted(path, n):
    """Part n of a table header; net names are always quoted."""
    return tomlkit.string(path[n]).as_string() if n == 1 and path[0] == "nets" else _key(path[n])


def _set(node, key, value):
    node[key] = _item(value)


def _point(i):
    return (i.get("pad"),) if "pad" in i else (i.get("x"), i.get("y"), i.get("layer"))


def _set_injections(doc, new):
    """Change the points that changed, keeping the layout and the comments of a list written over several lines."""
    array = doc["injections"]
    was = [dict(i) for i in array.unwrap()]
    merged = []
    for i in new:                                   # a key Cuprum does not know stays with its point
        extra = next((o for o in was if _point(o) == _point(i)), {})
        merged.append({**{k: v for k, v in extra.items() if k not in ("pad", "x", "y", "layer", "amps")}, **i})
    if "\n" in array.as_string():
        points = [_point(i) for i in new]
        for n in range(len(array) - 1, -1, -1):
            if _point(was[n]) not in points:
                del array[n]
                del was[n]
        kept = [_point(i) for i in was]
        if kept == points[:len(kept)]:
            for n, i in enumerate(new[:len(kept)]):
                if not _same(was[n].get("amps"), i["amps"]):
                    array[n]["amps"] = _item(i["amps"])
            for i in merged[len(kept):]:
                array.append(tomlkit.parse(f"v = {_render(i)}\n")["v"])
            return
    _set(doc, "injections", merged)


def edit(text, declared) -> str:
    """The text of the file with the values of `declared`."""
    newline = "\r\n" if "\r\n" in text else "\n"
    flat = text.replace("\r\n", "\n")
    old, new = _view(declared_from_dict(parse(flat))), _view(declared)
    file = _File(flat)
    if version(tomllib.loads(flat)) != SCHEMA:
        file.set_schema()
    elif _same(old, new):
        return text
    for name in ("environment", "corners", "insulation", "mounting"):
        file.table((name,), old[name], new[name])
    for group in ("nets",):
        for n in dict.fromkeys([*old[group], *new[group]]):
            file.table((group, n), old[group].get(n, {}), new[group].get(n, {}))
    file.entries("currents", old["currents"], new["currents"], lambda c: c.get("name"))
    for group in ("parts", "heatsinks", *TREE, "barriers", "filters", "measurements", "enclosure", "holes"):
        for n in dict.fromkeys([*old[group], *new[group]]):
            file.table((group, n), old[group].get(n, {}), new[group].get(n, {}))
    file.entries("accept", old["accept"], new["accept"], lambda a: sorted((k, repr(v)) for k, v in a.items()))
    file.table(("run",), old["run"], new["run"])
    file.table(("what_if",), old["what_if"], new["what_if"])
    out = file.text()
    try:
        written = _view(declared_from_dict(tomllib.loads(out)))
    except (ValueError, TypeError, AttributeError):
        written = None
    if written is None or not _same(written, new):       # never write something else than what was asked
        raise SettingsError("cuprum.toml is written in a way Cuprum cannot change safely; it was not saved. "
                            "Write its tables as [name] blocks, or move the file away and save again.")
    return out.replace("\n", newline)


def annotate(text, keys, comment) -> str:
    """`text` with `# comment` after each of `keys` ({table path: [key]}); a table written inline is left as it is."""
    newline = "\r\n" if "\r\n" in text else "\n"
    file = _File(text.replace("\r\n", "\n"))
    for path, names in keys.items():
        found = file.locate(path)
        if not found or isinstance(found[1], tomlkit.items.InlineTable):
            continue
        for k in names:
            if k in found[1] and not found[1].item(k).trivia.comment:
                found[1].item(k).comment(comment)
    return file.text().replace("\n", newline)


def new_text(declared, project_name="") -> str:
    return edit(HEADER.format(project_name), declared)


# ---- migrations ----
def _v0_to_v1(text):
    newline = "\r\n" if "\r\n" in text else "\n"
    file = _File(text.replace("\r\n", "\n"))
    file.set_schema()
    return file.text().replace("\n", newline)


MIGRATIONS = [_v0_to_v1]        # MIGRATIONS[n] takes a file of schema n to n + 1


def migrate(text) -> str:
    for step in MIGRATIONS[version(parse(text)):]:
        text = step(text)
    return text


def open_text(path) -> str:
    """The text of the file, up to date. An older file is rewritten, after keeping a copy of the original
    (<name>.v<N>.bak, never overwritten); where that cannot be written the file stays and only what is read changes."""
    path = Path(path)
    with LOCK:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        was = version(parse(text, path.name))
        if was == SCHEMA:
            return text
        new = migrate(text)
        try:
            try:
                with open(path.with_name(f"{path.name}.v{was}.bak"), "xb") as f:
                    f.write(raw)
            except FileExistsError:
                pass
            write_atomic(path, new)
        except OSError:
            pass
        return new
