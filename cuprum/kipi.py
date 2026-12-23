"""Import of a KiPI setup (<board>.kipi-setup.yml, format_version 2 as KiPI 1.0.3 writes it) into cuprum.toml.

`translate` turns the parsed YAML into the values of the power tree tables; `merge` keeps what cuprum.toml already says;
`import_setup` writes the rest, marked as proposed. Nothing is guessed: what has no equivalent is named in the report.
The mapping is in docs/DESIGN.md."""
import math
import tomllib
from pathlib import Path

import yaml

from . import agents, config
from .files import write_atomic
from .model import settings_file
from .model.settings import TREE_TABLES, Environment, declared_from_dict, problem

FORMAT_VERSION = 2
MARK = "from KiPI"

# The keys of each kind of entry that are translated, and those that are not, with what KiPI writes when nobody set them.
VRM_USED = {"name", "kind", "voltage", "output", "input", "ground", "input_ground", "sense", "ground_sense", "phases",
            "efficiency", "quiescent_a", "acc_min", "acc_max", "acc_pct", "acc_dv"}
VRM_UNUSED = {"current_limit_a": None, "dropout_v": 0, "vin_min": None, "vin_max": None, "vin_pct": False, "vin_dv": False,
              "load_line_mohm": 0, "bandwidth_khz": 50, "mesh_sense": False, "sense_points": []}
LOAD_USED = {"name", "supply", "ground", "current", "groups", "tol_min", "tol_max", "tol_pct", "tol_dv", "tolerance_pct"}
LOAD_UNUSED = {**{f"{p}_tol_{k}": v for p in ("dc", "ac") for k, v in (("min", None), ("max", None), ("pct", True), ("dv", False))},
               "sources": False}
LINK_USED = {"name", "side_a", "side_b", "resistance", "spice", "diode_vf"}
LINK_UNUSED = {"esl_h": None, "more_sides": []}

SOLVER_SECTIONS = ("settings", "ac", "noise", "report_format", "html_report")
AC_SECTIONS = ("caps", "probes", "packages", "aggressors", "victims")
TOP = {"format_version", "vrms", "loads", "links", "nets", "excluded_nets", "stackup", "via_current_limit_a", "thermal",
       *SOLVER_SECTIONS, *AC_SECTIONS}


class KipiError(ValueError):
    """The setup, or cuprum.toml, cannot be used."""


class _Skip(Exception):
    """An entry that is not translated, with why."""


def read_setup(path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError, yaml.YAMLError) as e:
        raise KipiError(f"could not read {path}: {e}") from None
    if not isinstance(data, dict) or not any(k in data for k in ("vrms", "loads", "links")):
        raise KipiError(f"{path} is not a KiPI setup: it has no vrms, loads or links")
    version = _number(data.get("format_version", 1))
    if version is None or version > FORMAT_VERSION:
        raise KipiError(f"{path} has format_version {data.get('format_version')}; this Cuprum reads up to {FORMAT_VERSION}")
    return data


def _number(value):
    """A finite number, or None. PyYAML reads `1e-6` as text, KiPI as a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        out = float(value)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(out):
        return None
    return value if isinstance(value, (int, float)) else out


def _round(value):
    return float(f"{value:.9g}")


def _symmetric(lo, hi, pct, dv, nominal):
    """± % of a range given in %, in volts from nominal or in volts; None when it is not symmetric or cannot be told."""
    if lo is None or hi is None:
        return None
    if not pct:
        if not nominal:
            return None
        if not dv:
            lo, hi = lo - nominal, hi - nominal
        lo, hi = lo / nominal * 100, hi / nominal * 100
    return _round(hi) if hi >= 0 and math.isclose(-lo, hi, rel_tol=1e-6, abs_tol=1e-9) else None


class _Translation:
    """What the setup says, in the terms of cuprum.toml: {(table, name): {key: value}}, and what was left out."""

    def __init__(self, data, facts, inferred, existing):
        self.data, self.existing = data, existing
        self.nets = {n for n in facts["nets"] if n}
        self.pad_net = {p["id"]: p["net"] for p in facts["pads"]}
        self.pads = {}                  # (ref, net) -> [pad number]
        for p in facts["pads"]:
            number = p["id"][len(p["ref"]) + 1:]
            if number and number not in self.pads.setdefault((p["ref"], p["net"]), []):
                self.pads[p["ref"], p["net"]].append(number)
        self.inferred = inferred.regulators
        self.tables, self.left = {}, []
        self.supply_nets, self.ground_nets, self.joins, self.volts = set(), set(), [], {}

    # ---- pieces ----
    def note(self, where, text):
        self.left.append(f"{where}: {text}")

    def pin_list(self, ref, where, what):
        """The pads of a PinRef as REF.NUM, or None with the reason noted."""
        if ref is None:
            return None
        if not isinstance(ref, dict) or not isinstance(ref.get("pins") or [], list):
            return self.note(where, f"{what} is not a pin reference")
        part, net = str(ref.get("ref")), str(ref.get("net"))
        on_net = self.pads.get((part, net), [])
        pins = [str(p) for p in ref.get("pins") or []] or on_net
        wrong = [p for p in pins if p not in on_net]
        if not pins or wrong:
            return self.note(where, f"{what}: {part} has no pad {', '.join(wrong) + ' ' if wrong else ''}on net {net} of the board")
        return [f"{part}.{p}" for p in dict.fromkeys(pins)]

    def value(self, table, key, value, where, out):
        """Set out[key] if the value fits the schema of cuprum.toml."""
        msg = problem(TREE_TABLES[table], key, value)
        if msg:
            self.note(where, f"{key} = {value!r} is not accepted by Cuprum: {msg}")
        else:
            out[key] = value

    def unused(self, entry, where, used, unused):
        for k, v in entry.items():
            if k in unused:
                if v != unused[k] and v not in (None, []):
                    self.note(where, f"{k} = {v!r} has no equivalent in Cuprum")
            elif k not in used:
                self.note(where, f"unknown key {k!r}")

    def entries(self, section, label):
        found = self.data.get(section) or []
        if not isinstance(found, list):
            return self.note(section, "is not a list") or []
        seen, out = set(), []
        for n, entry in enumerate(found, 1):
            name = str(entry.get("name") or "").strip() if isinstance(entry, dict) else ""
            if not name or name in seen:
                self.note(f"{label} {name or f'#{n}'}", "not imported: it needs a name of its own")
                continue
            seen.add(name)
            out.append((f"{label} {name}", name, entry))
        return out

    def add(self, table, name, values, where):
        if (table, name) in self.tables:
            raise _Skip(f"[{table}.{name}] is already taken by another entry of the setup")
        self.tables[table, name] = values

    # ---- series links ----
    def link(self, where, _name, k):
        sides = [k.get("side_a"), k.get("side_b")]
        if k.get("more_sides"):
            raise _Skip("a part with more than two sides; Cuprum's links join two nets")
        refs = {str(s.get("ref")) for s in sides if isinstance(s, dict)}
        if len(refs) != 1 or not all(isinstance(s, dict) for s in sides):
            raise _Skip("its two sides must be pads of one part")
        a, b = self.pin_list(sides[0], where, "side_a"), self.pin_list(sides[1], where, "side_b")
        if not a or not b:
            raise _Skip("not imported")
        if self.pad_net[a[0]] == self.pad_net[b[0]]:
            raise _Skip("both sides are on the same net")
        out = {"a": a, "b": b}
        spice = k.get("spice") if isinstance(k.get("spice"), dict) and k["spice"].get("use", True) else None
        netlist = str(spice.get("netlist", "")) if spice else ""
        diode = (_number(k.get("diode_vf")) or 0) > 0 or any(
            line.lstrip().upper().startswith(("D", ".MODEL")) for line in netlist.splitlines())
        if diode:
            self.note(where, "diode model: Cuprum does not model a forward voltage, so no `ohms` is written")
        else:
            ohms = _number(k.get("resistance"))
            if ohms is None:
                self.note(where, "no resistance")
            else:
                self.value("links", "ohms", ohms, where, out)
            if spice:
                self.note(where, "its SPICE model is not imported, only the resistance")
        self.add("links", refs.pop(), out, where)
        self.joins.append((self.pad_net[a[0]], self.pad_net[b[0]]))
        self.unused(k, where, LINK_USED, LINK_UNUSED)

    def group(self, net):
        found = {net}
        while True:
            more = {b for x, y in self.joins for a, b in ((x, y), (y, x)) if a in found and b not in found}
            if not more:
                return found
            found |= more

    # ---- VRMs ----
    def phases(self, v, where):
        """{output, input, ground: pads} of all the phases together."""
        phases = v.get("phases") or []
        if not isinstance(phases, list) or not all(isinstance(p, dict) for p in phases):
            raise _Skip("its phases are not a list")
        out = {}
        for key in ("output", "input", "ground"):
            lists = [self.pin_list(p.get(key), where, key) for p in (v, *phases)]
            pads = list(dict.fromkeys(pad for found in lists if found for pad in found))
            if len({self.pad_net[p] for p in pads}) > 1:
                raise _Skip(f"its phases have their {key} on different nets")
            if pads:
                out[key] = pads
        if phases:
            self.note(where, f"{len(phases) + 1} phases merged into one regulator; Cuprum shares the current by pad, not by phase")
        return out

    def regulator_ref(self, v, out_net):
        """The part the regulator is filed under: the one cuprum.toml or the schematic already feeds that net with, else
        the part of its input pins (of its ground, else of its output)."""
        near = [str(v[k]["ref"]) for k in ("input", "ground", "output") if isinstance(v.get(k), dict) and "ref" in v[k]]
        for ref, table in self.existing.get("regulators", {}).items():
            if any(self.pad_net.get(p) == out_net for p in table.get("output") or []):
                return ref
        found = [ref for ref, r in self.inferred.items() if r.vout_net == out_net]
        best = [ref for ref in near if ref in found] or (found if len(found) == 1 else []) or near
        return best[0]

    def vrm(self, where, name, v):
        kind = v.get("kind", "source")
        if kind not in ("source", "ldo", "smps", "isolated"):
            raise _Skip(f"unknown kind {kind!r}")
        volts = _number(v.get("voltage"))
        if volts is None or volts <= 0:
            raise _Skip(f"voltage {v.get('voltage')!r}: Cuprum's power tree takes positive voltages")
        pins = self.phases(v, where)
        if "output" not in pins:
            raise _Skip("without its output pins")
        out_net = self.pad_net[pins["output"][0]]
        acc = [_number(v.get(k)) for k in ("acc_min", "acc_max")]
        table = "sources" if kind == "source" else "regulators"
        out = {}
        if table == "sources":
            out["supply"] = pins["output"]
            if "ground" in pins:
                out["ground"] = pins["ground"]
        else:
            linear = kind == "ldo"
            out["type"] = {"ldo": "linear", "smps": "switching", "isolated": "isolated"}[kind]
            if "input" in pins:
                out["input"] = pins["input"]
            out["output"] = pins["output"]
            if kind == "isolated":          # KiPI's `ground` of an isolated converter is that of its output
                if "ground" in pins:
                    out["output_ground"] = pins["ground"]
                if found := self.pin_list(v.get("input_ground"), where, "input_ground"):
                    out["ground"] = found
            elif "ground" in pins:
                out["ground"] = pins["ground"]
        self.value(table, "volts", volts, where, out)
        if any(a is not None for a in acc):
            pct = _symmetric(*acc, v.get("acc_pct", True), v.get("acc_dv", False), volts)
            if pct is None:
                self.note(where, "accuracy not imported: Cuprum takes one that is the same above and below")
            else:
                self.value(table, "accuracy_pct", pct, where, out)
        quiescent = _number(v.get("quiescent_a")) or 0
        if table == "regulators":
            if not linear and v.get("efficiency") is not None:
                self.value(table, "efficiency", _number(v["efficiency"]), where, out)
            if quiescent and linear:
                self.value(table, "quiescent_a", quiescent, where, out)
            for key, kipi in (("sense", "sense"), ("sense_ground", "ground_sense")):
                if not v.get("mesh_sense") and (found := self.pin_list(v.get(kipi), where, kipi)):
                    out[key] = found
        elif v.get("sense") or v.get("ground_sense"):
            self.note(where, "remote sense of a source has no equivalent in Cuprum")
        if quiescent and not (table == "regulators" and linear):
            self.note(where, f"quiescent_a = {quiescent}: Cuprum only counts it for a linear regulator")
        self.add(table, name if table == "sources" else self.regulator_ref(v, out_net), out, where)
        self.volts[out_net] = volts
        self.supply_nets |= {self.pad_net[p] for k in ("supply", "input", "output") for p in out.get(k, [])}
        grounds = ("ground", "output_ground")
        self.ground_nets |= {self.pad_net[p] for k in grounds for p in out.get(k, [])}
        self.unused(v, where, VRM_USED, VRM_UNUSED)

    # ---- loads ----
    def tolerance(self, load, net, where):
        """tolerance_pct when the range is the same above and below, else v_min from its lower end."""
        if "tol_min" in load or "tol_max" in load:
            lo, hi = _number(load.get("tol_min")), _number(load.get("tol_max"))
            pct, dv = load.get("tol_pct", True), load.get("tol_dv", False)
        elif (old := _number(load.get("tolerance_pct"))) is not None:         # before KiPI had two ends
            lo, hi, pct, dv = -old, old, True, False
        else:
            return {}
        if lo is None and hi is None:
            return {}
        group = self.group(net)
        nominal = next((v for n, v in self.volts.items() if n in group), None)
        out = {}
        if (both := _symmetric(lo, hi, pct, dv, nominal)) is not None and both <= 50:
            self.value("loads", "tolerance_pct", both, where, out)
        elif (pct or dv) and not nominal:
            self.note(where, "tolerance not imported: it is relative and no VRM of the setup drives its rail")
        else:
            if lo is not None:
                volts = nominal * (1 + lo / 100) if pct else nominal + lo if dv else lo
                self.value("loads", "v_min", _round(volts), where, out)
            if hi is not None:
                self.note(where, "upper end of the tolerance not imported: Cuprum only has ± % or a lowest voltage")
        return out

    def load(self, where, name, load):
        if load.get("sources"):
            raise _Skip("it feeds current into the rail; Cuprum has no such load")
        groups = load.get("groups") or []
        if not isinstance(groups, list) or not all(isinstance(g, dict) and isinstance(g.get("pins"), list) for g in groups):
            raise _Skip("its pin groups cannot be read")
        supply = load.get("supply")
        if not isinstance(supply, dict):
            raise _Skip("without supply pins")
        parts = ([(f"{name} {g.get('name') or n}", supply | {"pins": g["pins"]}, g.get("current")) for n, g in enumerate(groups, 1)]
                 if groups else [(name, supply, load.get("current"))])
        ground = self.pin_list(load.get("ground"), where, "ground")
        for part, pins, current in parts:
            pads, amps = self.pin_list(pins, where, "supply"), _number(current)
            if not pads or amps is None or amps < 0:
                self.note(where, f"{part} not imported: it needs supply pads and a current of 0 A or more")
                continue
            net = self.pad_net[pads[0]]
            out = {"supply": pads, "amps": amps}
            if ground:
                out["ground"] = ground
                self.ground_nets.add(self.pad_net[ground[0]])
            out |= self.tolerance(load, net, where)
            self.add("loads", part, out, where)
            self.supply_nets.add(net)
        self.unused(load, where, LOAD_USED, LOAD_UNUSED)

    # ---- the rest ----
    def net_kinds(self):
        """kind of the nets the imported elements and the links that join them use."""
        supply = {n for s in self.supply_nets for n in self.group(s)}
        ground = {n for s in self.ground_nets for n in self.group(s)}
        for net in sorted(supply | ground):
            if net in supply and net in ground:
                self.note(f"net {net}", "used both as supply and as ground: its kind is not written")
            else:
                self.tables["nets", net] = {"kind": "power" if net in supply else "ground"}
        listed = self.data.get("nets")
        if isinstance(listed, list):
            rest = [str(n) for n in listed if str(n) not in supply | ground]
            if rest:
                self.note("nets", f"in KiPI's scope but used by nothing imported: {', '.join(rest)}")

    def environment(self):
        thermal = self.data.get("thermal") or {}
        if not isinstance(thermal, dict):
            return self.note("thermal", "cannot be read")
        ambient, speed = _number(thermal.get("ambient_c")), _number(thermal.get("airflow_m_s"))
        if not thermal.get("enabled"):
            if ambient not in (None, 25) or speed:
                self.note("thermal", "not enabled in KiPI: its ambient and airflow are not imported")
            return
        out = {}
        if ambient is not None:
            out["ambient_c"] = ambient
        if speed is not None and speed >= 0:
            out |= {"airflow": "forced", "air_speed_ms": speed} if speed else {"airflow": "natural"}
        out = {k: v for k, v in out.items() if not problem(Environment, k, v)}
        if out:
            self.tables["environment",] = out
        rest = [k for k in ("max_temp_c", "max_rise_c", "edges", "component_heat", "load_power")
                if thermal.get(k) not in (None, False, [])]
        if rest:
            self.note("thermal", f"{', '.join(rest)} not imported")

    def other_sections(self):
        for key in self.data:
            if key not in TOP:
                self.note(str(key), "unknown section")
        for key in AC_SECTIONS:
            if found := self.data.get(key):
                count = f"{len(found)} " if isinstance(found, list) else ""
                self.note(key, f"{count}not imported: AC and noise analysis have no equivalent")
        solver = [k for k in SOLVER_SECTIONS if self.data.get(k) not in (None, False, {}, "html")]
        if solver:
            self.note(", ".join(solver), "KiPI's solver and report settings are not imported")
        if self.data.get("stackup"):
            self.note("stackup", "not imported: check the copper thickness of the board or set environment.copper_um")
        if self.data.get("via_current_limit_a", 1.0) != 1.0:
            self.note("via_current_limit_a", "not imported: Cuprum has its own via limits")
        if self.data.get("excluded_nets"):
            self.note("excluded_nets", "Cuprum has no excluded nets: what is on them is imported and computed like the rest")

    def run(self):
        for section, label, handler in (("links", "link", self.link), ("vrms", "VRM", self.vrm), ("loads", "load", self.load)):
            for where, name, entry in self.entries(section, label):
                try:
                    handler(where, name, entry)
                except _Skip as e:
                    self.note(where, str(e))
        self.net_kinds()
        self.environment()
        self.other_sections()
        return self


def _clash(path, values, existing, pad_net):
    """Why a table of the setup must not be mixed with what cuprum.toml declares, or None."""
    if path[0] not in TREE_TABLES:
        return None
    group, name = path
    tables = existing.get(group, {})
    mine = tables.get(name)
    nets = lambda pads: {pad_net.get(p) for p in pads or []}
    if group == "links" and mine is not None and mine.get("enabled") is False:
        return "cuprum.toml says it is not a link"
    main = {"sources": "supply", "loads": "supply", "regulators": "output", "links": "a"}[group]
    if mine is not None:
        same = (nets if group in ("regulators", "links") else lambda p: set(p or []))
        if main in mine and same(mine[main]) != same(values.get(main)):
            return f"cuprum.toml has a [{group}.{name}] with another `{main}`"
        return None
    if group in ("sources", "loads"):
        other = next((n for n, t in tables.items() if set(t.get(main) or []) & set(values[main])), None)
        if other is not None:
            return f"[{group}.{other}] of cuprum.toml already takes pads of its supply"
    return None


def merge(tables, existing, pad_net):
    """(to write {path: {key: value}}, skipped [str], how many values were already there)."""
    write, skipped, same = {}, [], 0
    for path, values in tables.items():
        label = ".".join(path)
        if why := _clash(path, values, existing, pad_net):
            skipped.append(f"[{label}]: {why}; nothing of it is imported")
            continue
        mine = existing
        for part in path:
            mine = mine.get(part, {})
        for key, value in values.items():
            if key not in mine:
                write.setdefault(path, {})[key] = value
            elif mine[key] == value or (isinstance(value, list) and isinstance(mine[key], list) and set(map(str, mine[key])) == set(value)):
                same += 1
            else:
                skipped.append(f"[{label}] {key}: kept {mine[key]!r}, KiPI says {value!r}")
    return write, skipped, same


def _apply(data, write):
    """The Declared of `data` (the parsed file) with the values of `write`, each marked as proposed."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in data.items()}
    for path, values in write.items():
        node = out
        for part in path:
            node[part] = dict(node.get(part) or {})
            node = node[part]
        node.update(values)
        node["proposed"] = list(dict.fromkeys([*(node.get("proposed") or []), *values]))
    return declared_from_dict(out)


def import_setup(project, source) -> dict:
    """Write what the setup says and cuprum.toml does not. Returns {file, written, skipped, same, left}; KipiError when
    one of the two files cannot be used."""
    setup = read_setup(source)
    path, current = config.toml_path(project), config.read_path(project)
    with settings_file.LOCK:
        try:
            text = settings_file.open_text(current) if current.exists() else settings_file.HEADER.format(project.name)
            data = settings_file.parse(text, current.name)
            declared_from_dict(data)
        except (OSError, tomllib.TOMLDecodeError, ValueError, TypeError, AttributeError) as e:
            raise KipiError(f"{current.name} cannot be used, run `cuprum validate`: {e}") from None
        _board, facts, _netlist, inferred = agents.read_board(project)
        found = _Translation(setup, facts, inferred, data).run()
        write, skipped, same = merge(found.tables, data, found.pad_net)
        if write:
            try:
                new = settings_file.edit(text, _apply(data, write))
                new = settings_file.annotate(new, {p: list(v) for p, v in write.items()}, MARK)
            except settings_file.SettingsError as e:
                raise KipiError(str(e)) from None
            write_atomic(path, new)
    hand = {c.get("net") for c in data.get("currents", [])}
    for net in sorted(hand & (found.supply_nets | found.ground_nets)):
        found.note(f"[[currents]] on {net}", "it adds to what the power tree computes: remove it if it is the same current")
    return {"file": path.name, "written": write, "skipped": skipped, "same": same, "left": found.left}


def report(result) -> str:
    total = sum(len(v) for v in result["written"].values())
    lines = [f"{result['file']}: {total} values imported, marked as proposed"]
    lines += [f"  [{'.'.join(path)}] {', '.join(values)}" for path, values in result["written"].items()]
    if result["same"]:
        lines.append(f"Already declared with the same value: {result['same']}")
    for key, title in (("skipped", "Kept as declared"), ("left", "Not imported or to check")):
        if result[key]:
            lines += [f"{title}:", *(f"  {t}" for t in result[key])]
    return "\n".join(lines)
