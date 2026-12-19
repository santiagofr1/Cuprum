"""Readers that fill the BoardModel: KiCad board files and snapshots. Nothing outside this package knows how either is written."""
from ..project import SNAPSHOT


def load_board(path):
    """BoardModel of a .kicad_pcb file, with its zones filled, or of a snapshot. Raises RuntimeError when it cannot be read."""
    if str(path).endswith(SNAPSHOT):
        from .snapshot import load_model as load
    else:
        from .kicad_files import load
    return load(path)
