"""Where results are kept between runs: one file per key in `cuprum-results/.cache`."""
import os
import re
from pathlib import Path

from ..files import write_atomic
from . import codec

FOLDER = ".cache"
MAX_BYTES = 500_000_000                 # the oldest files go first
MISS = object()
KEY = re.compile(r"[0-9a-f]{64}")


class Store:
    """`folder` None keeps nothing; with create=False nothing is kept until a run makes the results folder around it. A folder that cannot
    be written, or a damaged file, is as if there was no result."""

    def __init__(self, folder=None, create=True):
        self.folder = Path(folder) if folder else None
        self.create = create

    def _path(self, key):
        if not KEY.fullmatch(key):
            raise ValueError(f"not a key: {key}")
        return self.folder / key[:2] / key

    def has(self, key):
        return self.folder is not None and self._path(key).is_file()

    def get(self, key):
        """The value, or MISS."""
        if self.folder is None:
            return MISS
        path = self._path(key)
        try:
            value = codec.loads(path.read_bytes())
            os.utime(path)                                  # in use: the last to go
            return value
        except FileNotFoundError:
            return MISS
        except Exception:                                   # whatever is wrong with the file, the result can be worked out again
            path.unlink(missing_ok=True)
            return MISS

    def put(self, key, value):
        """True when it is stored."""
        if self.folder is None or not (self.create or self.folder.parent.is_dir()):
            return False
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(path, codec.dumps(value))
            return True
        except OSError:
            return False

    def prune(self, limit=MAX_BYTES):
        if self.folder is None:
            return
        found = []
        for p in self.folder.glob("*/*"):
            try:
                info = p.stat()
                found.append((info.st_mtime, info.st_size, p))
            except OSError:
                pass
        total = sum(size for _, size, _ in found)
        for _when, size, p in sorted(found, key=lambda f: f[0]):
            if total <= limit:
                break
            p.unlink(missing_ok=True)
            total -= size
