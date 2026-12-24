"""Own reader of KiCad 10 board files: text in, BoardModel out, with kicad-cli only to fill the zones."""
import json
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


def load(path):
    return read_board(with_zones_filled(Path(path)), min_spokes(path))
