"""Schematic netlist through kicad-cli (kicadxml) and parsing of component values."""
import dataclasses
import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .engine import keys
from .engine.store import MISS

PREFIX = {"R": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "m": 1e-3, "u": 1e-6, "µ": 1e-6,
          "n": 1e-9, "p": 1e-12, "f": 1e-15}
_VALUE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*([RkKMGmuµnpf])?(\d*)\s?(Ω|ohm|F|A|V|W|H)?(?![A-Za-z0-9])")
_FRACTION_W = re.compile(r"(\d+)\s*/\s*(\d+)\s*W\b")


def parse_value(text) -> Optional[float]:
    """'4k7' -> 4700, '0R02' -> 0.02, '20m' -> 0.02, '100nF' -> 1e-7, '500mA' -> 0.5, '2A' -> 2."""
    if text is None:
        return None
    m = _VALUE.match(str(text).replace(",", "."))
    if not m:
        return None
    num, pre, frac, _unit = m.groups()
    if frac and not pre:
        return None
    base = float(num + ("." + frac if frac else ""))
    return float(f"{base * PREFIX.get(pre, 1.0):.12g}") if pre else base


def _unit_of(token):
    m = _VALUE.match(token.replace(",", "."))
    return m.group(4) if m else None


def parse_rating(text) -> dict:
    """{'value', 'volts', 'amps', 'watts'} from texts such as '10uF/50V', '2.2k 3W', '2A', '1/4W'."""
    out = {"value": None, "volts": None, "amps": None, "watts": None}
    if text is None:
        return out
    s = str(text)
    fr = _FRACTION_W.search(s)
    if fr and int(fr.group(2)):
        out["watts"] = int(fr.group(1)) / int(fr.group(2))
        s = _FRACTION_W.sub(" ", s)
    tokens = [t for t in re.split(r"[\s/]+", s) if t]
    for i, t in enumerate(tokens):
        v, unit = parse_value(t), _unit_of(t)
        if v is None:
            continue
        if unit == "V":
            out["volts"] = v
        elif unit == "A":
            out["amps"] = v
        elif unit == "W":
            out["watts"] = v
        if i == 0 and (unit not in ("V", "A", "W") or out["value"] is None):
            out["value"] = v
    return out


@dataclass
class Component:
    ref: str
    value: str
    footprint: str
    lib: str
    part: str
    description: str
    fields: Dict[str, str] = field(default_factory=dict)
    datasheet: str = ""
    dnp: bool = False    # not fitted


@dataclass
class Node:
    ref: str
    pin: str
    pinfunction: str  # normalised: the '_<pin>' suffix KiCad appends is removed
    pintype: str


@dataclass
class Netlist:
    components: Dict[str, Component] = field(default_factory=dict)
    nets: Dict[str, List[Node]] = field(default_factory=dict)

    def pins_of(self, ref) -> Dict[str, Tuple[str, str, str]]:
        out = {}
        for net, nodes in self.nets.items():
            for n in nodes:
                if n.ref == ref:
                    out[n.pin] = (net, n.pinfunction, n.pintype)
        return out


_cache: dict = {}
_sheets: dict = {}          # root sheet -> (stamp of the sheets found, their paths)


def _mtimes(files):
    out = []
    for f in files:
        try:
            out.append((str(f), f.stat().st_mtime_ns))
        except OSError:
            out.append((str(f), None))
    return tuple(out)


def sheet_files(project):
    """The root sheet and every sheet it uses, in any folder ([] without a schematic). A missing one is listed too."""
    if project.sch is None:
        return []
    kept = _sheets.get(str(project.sch))
    if kept and _mtimes(kept[1]) == kept[0]:
        return list(kept[1])
    found, todo = set(), [project.sch]
    while todo:
        sheet = todo.pop()
        if sheet in found:
            continue
        found.add(sheet)
        try:
            text = sheet.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for name in keys.SHEET_URI.findall(text):
            name = name.replace("${KIPRJMOD}", str(project.dir))
            if "${" not in name:
                todo.append(Path(os.path.normpath(sheet.parent / name)))
    files = sorted(found)
    _sheets[str(project.sch)] = (_mtimes(files), files)
    return list(files)


def _stamp(project):
    beside = {f for f in project.dir.glob("*.kicad_sch") if not f.name.startswith(("_autosave-", "~"))}
    return _mtimes(sorted(beside | set(sheet_files(project))))


def netlist_from(d) -> Netlist:
    """The Netlist of dataclasses.asdict()."""
    return Netlist({k: Component(**c) for k, c in d["components"].items()}, {k: [Node(**n) for n in v] for k, v in d["nets"].items()})


def load_netlist(project, store=None) -> Netlist:
    """Netlist of the project schematic; empty when there is no schematic or kicad-cli fails. With `store` (engine/store.py) one read
    before does not need KiCad again."""
    if project.is_snapshot:
        from .ingest.snapshot import load_netlist as from_snapshot
        return from_snapshot(project.pcb)
    if project.sch is None or not project.sch.exists():
        return Netlist()
    key = str(project.sch)
    stamp = _stamp(project)
    hit = _cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    kept = store and keys.fingerprint("netlist", keys.code_version(), keys.tool("kicad-cli"), keys.project_files(project))
    found = store.get(kept) if store else MISS
    if found is not MISS:
        netlist = netlist_from(found)
        _cache[key] = (stamp, netlist)
        return netlist
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "netlist.xml"
        try:
            subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml",
                            "-o", str(out), str(project.sch)], check=True, capture_output=True, timeout=120)
            netlist = parse_netlist_xml(out)
            if store:
                store.put(kept, dataclasses.asdict(netlist))
        except (subprocess.SubprocessError, OSError, ET.ParseError):
            netlist = Netlist()
    _cache[key] = (stamp, netlist)
    return netlist


def parse_netlist_xml(path) -> Netlist:
    root = ET.parse(path).getroot()
    nl = Netlist()
    for c in root.iter("comp"):
        ref = c.get("ref")
        ls = c.find("libsource")
        fields = {f.get("name"): (f.text or "") for f in c.iter("field")}
        nl.components[ref] = Component(
            ref=ref, value=c.findtext("value") or "", footprint=c.findtext("footprint") or "",
            lib=ls.get("lib", "") if ls is not None else "", part=ls.get("part", "") if ls is not None else "",
            description=c.findtext("description") or "", fields=fields, datasheet=fields.get("Datasheet", ""),
            dnp=any(p.get("name") == "dnp" for p in c.findall("property")))
    nets_el = root.find("nets")
    for net in (nets_el if nets_el is not None else []):
        nodes = []
        for nd in net.findall("node"):
            pin, pf = nd.get("pin", ""), nd.get("pinfunction", "")
            pf = re.sub(r"_" + re.escape(pin) + r"$", "", pf)
            nodes.append(Node(nd.get("ref"), pin, pf, nd.get("pintype", "")))
        nl.nets[net.get("name")] = nodes
    return nl
