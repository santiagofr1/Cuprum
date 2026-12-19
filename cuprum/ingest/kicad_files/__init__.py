"""Own reader of KiCad 10 board files: text in, BoardModel out, with kicad-cli only to fill the zones."""
from pathlib import Path

from .kicad_cli import sources, with_zones_filled
from .pcb import read_board


def load(path):
    return read_board(with_zones_filled(Path(path)))
