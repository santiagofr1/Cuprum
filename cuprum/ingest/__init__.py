"""Readers that fill the BoardModel: KiCad board files and snapshots. Nothing outside this package knows how either is written."""
import hashlib

from ..engine import keys
from ..engine.store import MISS
from ..model.encode import pack, unpack
from ..project import SNAPSHOT


def load_board(path, store=None):
    """BoardModel of a .kicad_pcb file, with its zones filled, or of a snapshot. Raises RuntimeError when it cannot be read. With `store`
    (engine/store.py) a board read before does not need KiCad again."""
    if str(path).endswith(SNAPSHOT):
        from .snapshot import load_model
        return load_model(path)
    from .kicad_files import load, sources
    if store is None:
        return load(path)
    files = [hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "" for p in sources(path)]
    key = keys.fingerprint("board file", keys.code_version(), keys.tool("kicad-cli"), files)
    kept = store.get(key)
    if kept is not MISS:
        return unpack(*kept)
    board = load(path)
    store.put(key, pack(board))
    return board
