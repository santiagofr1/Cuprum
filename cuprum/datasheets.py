"""Part data from datasheets (#88): read what the kicad-happy `datasheets` skill extracted into
`<project>/datasheets/extracted/<part number>.json` (its schema 1.0: `source`, `base.absolute_max`, `base.thermal` and the
`transistor`, `diode` and `regulator` blocks, every number a list of {min, typ, max, unit, condition, evidence}) and write
ratings to cuprum.toml, marked as proposed and each with a citation. Nothing is downloaded or extracted here, a key the
file or a symbol field already has is left alone, and what cannot be read safely is said and left out.

SOA is not part of that format, so it is never imported."""
import hashlib
import json
import re
import tomllib
from pathlib import Path

from . import agents, config
from .files import write_atomic
from .model import settings_file
from .model.settings import declared_from_dict

MARK = "imported from a datasheet extraction, proposed"
MAX_BYTES = 10 * 1024 * 1024
MPN_FIELDS = ("mpn", "manufacturerpartnumber", "mfrpartnumber", "mfgpartnumber", "partnumber", "mfrpn")
CASE_RATED = re.compile(r"\b(T_?C|T_?case|T_?mb|case|heat ?sink)\b", re.I)    # a power that holds only on a heatsink
KEYS = ("v_rated", "p_rated_w", "t_max_c", "theta_jc", "theta_jb")
UNITS = {"v_rated": {"V"}, "p_rated_w": {"W"}, "t_max_c": {"°C", "C"}, "theta_jc": {"K/W", "°C/W"}, "theta_jb": {"K/W", "°C/W"}}


class DatasheetError(Exception):
    pass


def extracted_dir(project) -> Path:
    return project.dir / "datasheets" / "extracted"


def part_number(comp):
    """(part number, True when a field names it; else it is the value and only an exact match of the file counts)."""
    for name, text in comp.fields.items():
        if re.sub(r"[\s_./-]", "", name).lower() in MPN_FIELDS and text.strip() not in ("", "~", "-"):
            return text.strip(), True
    return comp.value.strip(), False


def _file_of(folder, mpn):
    return folder / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', mpn)}.json"


def _read(path, mpn):
    """The extraction of `mpn` in `path`; None without a file; raises ValueError when it cannot be used."""
    if not path.is_file():
        return None
    if path.is_symlink() or path.stat().st_size > MAX_BYTES:
        raise ValueError("is a link or too large")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("source"), dict) or not isinstance(data.get("base"), dict):
        raise ValueError("is not a datasheet extraction (no source and base blocks)")
    said = str(data["source"].get("mpn") or "")
    if said.casefold() != mpn.casefold():
        raise ValueError(f"is of '{said}', not of '{mpn}'")
    return data


def _pdf_state(folder, source):
    """'ok', 'stale' (the PDF changed since it was read) or 'missing'."""
    name = Path(str(source.get("local_path") or "")).name
    pdf = folder.parent / name
    if not name or not pdf.is_file():
        return "missing"
    return "ok" if f"sha256:{hashlib.sha256(pdf.read_bytes()).hexdigest()}" == source.get("sha256") else "stale"


# ---- the values of one extraction ----
def _entries(block, *names):
    """[(parameter, SpecValue)] of the lists `names` of a block."""
    if not isinstance(block, dict):
        return []
    return [(n, e) for n in names if isinstance(block.get(n), list) for e in block[n] if isinstance(e, dict)]


def _number(v):
    return float(v) if type(v) in (int, float) and v == v and abs(v) != float("inf") else None


def _candidates(data, key, heatsinked):
    """[(parameter, SpecValue)] that may give `key`."""
    base, absolute = data["base"], data["base"].get("absolute_max")
    transistor, diode, regulator = (data.get(k) if isinstance(data.get(k), dict) else None
                                    for k in ("transistor", "diode", "regulator"))
    semi = transistor or diode
    if key == "v_rated":
        if transistor is not None:
            if str(transistor.get("transistor_type", "")).startswith("bjt"):
                return _entries(transistor, "vceo_max") + _entries(absolute, "VCEO", "VCEO_max")
            return _entries(transistor, "vds_max") + _entries(absolute, "VDS", "VDS_max")
        if diode is not None:
            kind = diode.get("diode_type")
            found = _entries(diode, "vr_max")
            if kind == "tvs":           # the check compares a TVS with its stand-off voltage and nothing else
                return [(n, e) for n, e in found if "VRWM" in f"{e.get('condition')} {e.get('notes')}".upper()]
            return [] if kind in (None, "zener") else found
        return _entries(absolute, "VIN", "VIN_max") if regulator is not None else []
    if key == "p_rated_w":
        found = _entries(semi, "power_dissipation") + _entries(absolute, "PD", "PD_max", "Ptot")
        return [(n, e) for n, e in found if not CASE_RATED.search(f"{e.get('condition')} {e.get('notes')}")]
    if key == "t_max_c":
        return _entries(semi, "tj_max") + _entries(absolute, "TJ", "TJ_max")
    if heatsinked != (key == "theta_jc"):
        return []
    resistances = (semi or {}).get("thermal_resistance")
    short = key.removeprefix("theta_")
    return _entries(resistances, f"rtheta_{short}") + _entries(base.get("thermal"), key, f"rtheta_{short}")


def _value_of(key, entry):
    """The number of a SpecValue that stands for `key`, or None. A typical value is never a rating."""
    low, typ, high = (_number(entry.get(k)) for k in ("min", "typ", "max"))
    if key == "v_rated":            # a breakdown voltage is published as a minimum, a rating as a maximum; P types are negative
        return min((abs(v) for v in (low, high) if v is not None), default=None)
    if key.startswith("theta"):
        return high if high is not None else typ
    return high


# ---- the package a thermal resistance is of ----
FAMILIES = {"SO": "SOIC", "DPAK": "TO252", "D2PAK": "TO263", "DDPAK": "TO263", "MSOP": "VSSOP"}
PACKAGE = re.compile(r"""(?<![A-Z0-9])(?:
    (?P<dpak>D2-?PAK|DDPAK|DPAK)
  | (?P<outline>SOT|TO|SC)-?\ ?(?P<number>\d+)(?P<full>FP|F)?(?:(?:-|\ ?\()(?P<pins>\d+)(?![\d.])\)?)?
  | (?P<ic>SOIC|SOP|SO|HTSSOP|TSSOP|HVSSOP|VSSOP|MSOP|SSOP|WSON|VSON|SON|WQFN|VQFN|QFN|DFN|LQFP|TQFP|HTQFP)
    (?:(?:-|\ ?\()(?P<leads>\d+)(?![\d.])\)?)?
)(?![A-Z0-9])""", re.X)


def packages(text):
    """{(family, pins or None)} of the packages a text names."""
    found = set()
    for m in PACKAGE.finditer(str(text or "").upper().replace("_", " ")):
        pins = m["leads"]
        if m["dpak"]:
            family = m["dpak"].replace("-", "")
        elif m["ic"]:
            family = m["ic"]
        else:
            family = m["outline"] + m["number"] + ("F" if m["full"] else "")
            # of a part with a tab, documents and footprints count the pins differently; of a SOT-23 they tell packages apart
            pins = (m["pins"] or "3") if family == "SOT23" else None
        found.add((FAMILIES.get(family, family), pins and int(pins)))
    return found


def _same(a, b):
    return a[0] == b[0] and (a[1] is None or b[1] is None or a[1] == b[1])


def _of_package(found, footprint):
    """(the entries of the package of the footprint, note). All of them, with a note that says why, when it cannot be told."""
    named = [(packages(f"{f[2].get('condition')} {f[2].get('notes')}"), f) for f in found]
    part = packages(str(footprint).split(":")[-1])
    mine = [f for said, f in named if any(_same(a, b) for a in said for b in part)]
    if mine:
        return mine, ""
    if not any(said for said, _ in named) and len({f[0] for f in found}) < 2:
        return found, ""
    return found, "package of the part not matched in the datasheet, the highest value is taken: check it"


def pick(data, key, heatsinked, footprint=""):
    """(value, parameter, SpecValue, note) of the most conservative entry, or None; and whether low confidence ones were left
    out. Of a thermal resistance only the entries of the package of `footprint` count; the note says when they cannot be told."""
    found, doubtful = [], False
    for name, entry in _candidates(data, key, heatsinked):
        value = _value_of(key, entry)
        if value is None or entry.get("unit") not in UNITS[key] or value < 0 and key != "t_max_c":
            continue
        if (entry.get("evidence") or {}).get("confidence") not in ("high", "medium"):
            doubtful = True
            continue
        found.append((value, name, entry))
    if not found:
        return None, doubtful
    note = ""
    if key.startswith("theta"):
        found, note = _of_package(found, footprint)
    worst = max if key.startswith("theta") else min
    return (*worst(found, key=lambda f: f[0]), note), doubtful


def citation(path, data, name, entry, pdf):
    source, evidence = data["source"], entry.get("evidence") or {}
    revision = source.get("datasheet_revision") or source.get("datasheet_date")
    out = f"{source.get('manufacturer') or ''} {source.get('mpn')} datasheet".strip()
    out += f" rev {revision}" if revision else ""
    out += f", page {evidence.get('page', '?')}" + (f", {evidence['section']}" if evidence.get("section") else "")
    out += f", {name}" + (f" at {entry['condition']}" if entry.get("condition") else "")
    out += f" ({evidence.get('confidence')} confidence, {evidence.get('method', '?')}; {path.name}"
    out += "; PDF not found, not checked against it" if pdf == "missing" else ""
    return " ".join((out + ")").split())


def _schematic_has(part, key):
    """The value the symbol already gives for `key`, or None."""
    value = {"v_rated": part.rated_volts, "p_rated_w": part.rated_watts, "t_max_c": part.t_max_c,
             "theta_jb": part.theta_jb,
             "theta_jc": part.theta_jc}.get(key)
    if value is None:
        return None
    return value.value if value.source in ("field", "inferred") else None


def collect(folder, netlist, inferred, declared):
    """({ref: {key: value, "cite": {key: text}}}, skipped [str], left [str], how many parts had a file)."""
    write, skipped, left, seen = {}, [], [], 0
    for ref, comp in sorted(netlist.components.items()):
        part = inferred.parts.get(ref)
        mpn, named = part_number(comp)
        if part is None or comp.dnp or not mpn:
            continue
        path = _file_of(folder, mpn)
        try:
            data = _read(path, mpn)
        except (OSError, ValueError) as e:
            left.append(f"{ref}: {path.name} {e}")
            continue
        if data is None:
            if named:
                left.append(f"{ref}: no extraction of {mpn}")
            continue
        seen += 1
        pdf = _pdf_state(folder, data["source"])
        if pdf == "stale":
            left.append(f"{ref}: {path.name} was read from another version of the PDF; extract it again")
            continue
        mine = declared.parts.get(ref)
        heatsinked = config.is_heatsinked(declared, ref, part)
        found_any = False
        for key in KEYS:
            found, doubtful = pick(data, key, heatsinked, part.footprint)
            if found is None:
                if doubtful:
                    left.append(f"{ref} {key}: only low confidence values, check the datasheet")
                continue
            value, name, entry, note = found
            found_any = True
            kept = getattr(mine, key) if mine is not None else None
            where = "cuprum.toml"
            if kept is None:
                kept, where = _schematic_has(part, key), "the schematic"
            if kept is not None:
                if kept != value:
                    skipped.append(f"[parts.{ref}] {key}: kept {kept:g} of {where}, the datasheet says {value:g}")
                continue
            table = write.setdefault(ref, {"cite": {}})
            table[key] = value
            table["cite"][key] = citation(path, data, name, entry, pdf) + (f"; {note}" if note else "")
            if note:
                left.append(f"{ref} {key}: {note}")
        if not found_any:
            left.append(f"{ref}: {path.name} has no rating that can be used")
        if isinstance(data.get("transistor"), dict) and not (mine is not None and mine.soa):
            left.append(f"{ref}: the SOA is not in the extraction; type its points from the figure of the datasheet")
    return write, skipped, left, seen


def _apply(data, write):
    out = dict(data)
    parts = out["parts"] = dict(data.get("parts") or {})
    for ref, values in write.items():
        table = parts[ref] = dict(parts.get(ref) or {})
        keys = [k for k in values if k != "cite"]
        table.update({k: values[k] for k in keys})
        table["cite"] = {**(table.get("cite") or {}), **values["cite"]}
        table["proposed"] = list(dict.fromkeys([*(table.get("proposed") or []), *keys]))
    return declared_from_dict(out)


def import_datasheets(project, folder=None) -> dict:
    """Write to cuprum.toml what the extractions say and nothing else says. Returns {file, written, skipped, left, parts};
    DatasheetError when there is nothing to read or cuprum.toml cannot be used."""
    folder = Path(folder) if folder else extracted_dir(project)
    if not folder.is_dir():
        raise DatasheetError(f"no datasheet extractions in {folder}; make them with the datasheets skill of kicad-happy, "
                             "which writes datasheets/extracted/<part number>.json")
    path, current = config.toml_path(project), config.read_path(project)
    _board, _facts, netlist, inferred = agents.read_board(project)
    with settings_file.LOCK:
        try:
            text = settings_file.open_text(current) if current.exists() else settings_file.HEADER.format(project.name)
            data = settings_file.parse(text, current.name)
            declared = declared_from_dict(data)
        except (OSError, tomllib.TOMLDecodeError, ValueError, TypeError, AttributeError) as e:
            raise DatasheetError(f"{current.name} cannot be used, run `cuprum validate`: {e}") from None
        write, skipped, left, seen = collect(folder, netlist, inferred, declared)
        if write:
            try:
                new = settings_file.edit(text, _apply(data, write))
                new = settings_file.annotate(new, {("parts", r): [k for k in v if k != "cite"] for r, v in write.items()}, MARK)
            except settings_file.SettingsError as e:
                raise DatasheetError(str(e)) from None
            write_atomic(path, new)
    return {"file": path.name, "written": write, "skipped": skipped, "left": left, "parts": seen}


def report(result) -> str:
    total = sum(len(v) - 1 for v in result["written"].values())
    lines = [f"{result['file']}: {total} values imported from {result['parts']} extractions, marked as proposed"]
    for ref, values in result["written"].items():
        lines += [f"  [parts.{ref}] {k} = {values[k]:g}: {values['cite'][k]}" for k in values if k != "cite"]
    for key, title in (("skipped", "Kept as they are"), ("left", "Not imported or to check")):
        if result[key]:
            lines += [f"{title}:", *(f"  {t}" for t in result[key])]
    return "\n".join(lines)
