"""Readers that fill the BoardModel. Nothing outside this package sees a KiCad object."""
from ..project import SNAPSHOT


def load_board(path):
    """BoardModel of a .kicad_pcb file, with its zones filled, or of a snapshot."""
    if str(path).endswith(SNAPSHOT):
        from .snapshot import load_model
        return load_model(path)
    from .pcbnew_adapter import load
    return load(path)
