"""Own reader of KiCad 10 board files: text in, BoardModel out, with kicad-cli only to fill the zones."""
import dataclasses
import json
import re
from fnmatch import fnmatchcase
from pathlib import Path

from .kicad_cli import sources, with_zones_filled
from .pcb import read_board


MIN_SPOKES = 2                          # KiCad's own default


def min_spokes(path):
    """min_resolved_spokes of the project of a board: fewer spokes than that and KiCad calls a thermal relief starved."""
    try:
        data = json.loads(Path(path).with_suffix(".kicad_pro").read_text(encoding="utf-8"))
        return int(data["board"]["design_settings"]["rules"]["min_resolved_spokes"])
    except (OSError, ValueError, KeyError, TypeError):
        return MIN_SPOKES


def _pattern(pattern, name):
    """A net class pattern of KiCad: a wildcard or a regular expression."""
    if pattern == name or fnmatchcase(name, pattern):
        return True
    try:
        return re.fullmatch(pattern, name) is not None
    except re.error:
        return False


def net_classes(path, nets):
    """{net: (class, ...)} of the nets the project of a board puts in a class (net_settings of the .kicad_pro)."""
    try:
        data = json.loads(Path(path).with_suffix(".kicad_pro").read_text(encoding="utf-8"))["net_settings"]
        given = data.get("netclass_assignments") or {}
        patterns = [(p["pattern"], p["netclass"]) for p in data.get("netclass_patterns") or []]
        out = {}
        for net in nets:
            own = given.get(net) or []
            found = [own] if isinstance(own, str) else list(own)
            found += [cls for pattern, cls in patterns if _pattern(pattern, net)]
            if found:
                out[net] = tuple(dict.fromkeys(map(str, found)))
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def load(path):
    board = read_board(with_zones_filled(Path(path)), min_spokes(path))
    return dataclasses.replace(board, net_classes=net_classes(path, board.nets))
