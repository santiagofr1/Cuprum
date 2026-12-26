"""A snapshot: what Cuprum reads from a project, in one file that opens and runs without KiCad.

A zip with `snapshot.json` (format version), `model.json` and `geometry.bin` (the board, see model/encode.py) and `netlist.json`.
The declared values stay in the cuprum.toml next to it."""
import dataclasses
import json
import zipfile
from pathlib import Path

from shapely.errors import ShapelyError

from ..model.encode import pack, unpack
from ..schematic import netlist_from

FORMAT = 3                              # 2: how pads join zones (thermal reliefs); 3: pad-to-die length of the pads
READS = (1, 2, FORMAT)                     # an older one opens: what it lacks is left unknown
MAX_BYTES = 1 << 30                     # of one entry once decompressed: a broken or hostile file must not fill the memory
ENTRIES = ("snapshot.json", "model.json", "geometry.bin", "netlist.json")


def save(path, board, netlist):
    text, geometry = pack(board)
    data = (json.dumps({"format": FORMAT}).encode(), text, geometry, json.dumps(dataclasses.asdict(netlist), ensure_ascii=False).encode())
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in zip(ENTRIES, data):
            z.writestr(zipfile.ZipInfo(name), content, zipfile.ZIP_DEFLATED)     # no dates: same board, same file


def _entry(z, name):
    if z.getinfo(name).file_size > MAX_BYTES:
        raise ValueError(f"{name} is too large")
    return z.read(name)


def _read(path, build, *names):
    """build(*entries) of the snapshot. Raises RuntimeError with a message for the user when the file is not a good one."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as z:
            version = json.loads(_entry(z, ENTRIES[0]))["format"]
            if version not in READS:
                raise RuntimeError(f"{path.name} was saved by another version of Cuprum (format {version}, this one reads "
                                   f"{', '.join(map(str, READS))})")
            return build(*(_entry(z, n) for n in names))
    except (zipfile.BadZipFile, ShapelyError, KeyError, ValueError, TypeError, IndexError, AttributeError) as e:
        raise RuntimeError(f"{path.name} is not a Cuprum snapshot, or it is damaged ({e})") from e


def load_model(path):
    return _read(path, unpack, "model.json", "geometry.bin")


def load_netlist(path):
    return _read(path, lambda text: netlist_from(json.loads(text)), "netlist.json")
