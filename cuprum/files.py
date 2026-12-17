"""Writing files so that a crash or a full disk never leaves a half-written one."""
import os
import tempfile
from pathlib import Path


def write_atomic(path, data):
    """Replace `path` with `data` (str: utf-8 without newline translation, or bytes) through a temp file in the same folder.
    A symlink stays a link (its target is replaced); the mode of an existing file is kept. Raises what the write raises
    after removing the temp file."""
    path = Path(os.path.realpath(path))
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    try:
        mode = path.stat().st_mode & 0o7777
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
