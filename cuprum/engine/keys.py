"""Keys of results: a hash of what they were worked out from and of the code that did it. Equal keys, equal results."""
import dataclasses
import hashlib
import json
import os
import re
import shutil
from functools import lru_cache
from pathlib import Path

import numpy as np

PACKAGE = Path(__file__).resolve().parent.parent


def fingerprint(*parts):
    """Hash of plain values, dataclasses, arrays and shapes, in a fixed spelling."""
    blocks = []

    def spell(v):
        if dataclasses.is_dataclass(v):
            return {f.name: getattr(v, f.name) for f in dataclasses.fields(v)}
        if isinstance(v, (set, frozenset)):
            return sorted(v, key=str)
        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            blocks.append(v.tobytes())
            return [v.dtype.str, v.shape]
        if hasattr(v, "wkb"):
            blocks.append(v.wkb)
            return "shape"
        if isinstance(v, Path):
            return str(v)
        raise TypeError(f"no fingerprint for {type(v)}")

    def keyed(v):
        """JSON only takes text as a key."""
        if isinstance(v, dict) and not all(type(k) is str for k in v):
            return [[repr(k), x] for k, x in v.items()]
        return v
    digest = hashlib.sha256(json.dumps([keyed(p) for p in parts], default=spell, separators=(",", ":")).encode())
    for b in blocks:
        digest.update(len(b).to_bytes(8, "big") + b)
    return digest.hexdigest()


@lru_cache(maxsize=1)
def code_version():
    """Hash of the program itself and of the numeric libraries: an update never reads what the version before left."""
    import scipy
    import shapely
    digest = hashlib.sha256(f"{np.__version__} {scipy.__version__} {shapely.__version__}".encode())
    for path in sorted(PACKAGE.rglob("*")):
        if path.suffix in (".py", ".kicad_dru") and "web" not in path.relative_to(PACKAGE).parts:
            digest.update(str(path.relative_to(PACKAGE)).encode() + path.read_bytes())
    return digest.hexdigest()


def tool(name):
    """Identifies an installed program without starting it: its path, size and date. Empty when it is not there."""
    path = shutil.which(name)
    if not path:
        return ""
    path = os.path.realpath(path)
    info = os.stat(path)
    return f"{path} {info.st_size} {info.st_mtime_ns}"


# ---- files of the project ----
SKIP_DIRS = re.compile(r"-backups$|^cuprum-results$|^\.git$|^\.venv$|^node_modules$|^__pycache__$")
SKIP_FILES = re.compile(r"\.lck$|\.kicad_prl$|^fp-info-cache$|cuprum\.toml(\.v\d+\.bak)?$|\.cuprum$|^~|\.(step|stp|wrl|pdf|png|jpg|html|zip)$", re.I)
TEXT = re.compile(r"\.kicad_\w+$|-lib-table$")
TABLE_URI = re.compile(r'\(uri\s+(?:"((?:[^"\\]|\\.)*)"|([^\s()"]+))')
SHEET_URI = re.compile(r'\(property\s+"Sheet ?file"\s+"((?:[^"\\]|\\.)*)"')


def _files(folder):
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not SKIP_DIRS.search(d))
        for n in sorted(names):
            if not SKIP_FILES.search(n):
                yield Path(root) / n


def _stamp(path):
    try:
        info = path.stat()
        return [str(path), info.st_size, info.st_mtime_ns]
    except OSError:
        return [str(path), None, None]


def _outside(path, text, folder):
    """Files and libraries a library table or a schematic names that are not in the project folder."""
    found = [a or b for a, b in TABLE_URI.findall(text)] if path.name.endswith("-lib-table") else \
        SHEET_URI.findall(text) if path.suffix == ".kicad_sch" else []
    for uri in found:
        if "${" in uri.replace("${KIPRJMOD}", ""):
            continue                    # KiCad's own libraries come and go with KiCad
        target = Path(os.path.normpath(path.parent / uri.replace("${KIPRJMOD}", str(folder))))
        if not target.is_relative_to(folder):
            yield target


def project_files(project):
    """Hash of every file of the project KiCad reads, wherever it is, plus the library tables of the user."""
    folder, rows, outside = project.dir, [], set()
    for path in _files(folder):
        if not TEXT.search(path.name):
            rows.append(_stamp(path))
            continue
        data = path.read_bytes()
        rows.append([str(path.relative_to(folder)), hashlib.sha256(data).hexdigest()])
        outside.update(_outside(path, data.decode("utf-8", "replace"), folder))
    config = Path(os.environ.get("KICAD_CONFIG_HOME") or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kicad"
    outside.update(config.glob("*/*-lib-table"))
    seen = set()
    while outside:
        target = outside.pop()
        if target in seen:
            continue
        seen.add(target)
        rows += [_stamp(p) for p in (_files(target) if target.is_dir() else [target])]
        if target.suffix == ".kicad_sch" and target.is_file():
            outside.update(_outside(target, target.read_text(encoding="utf-8", errors="replace"), folder))
    return fingerprint(sorted(rows, key=str), {k: v for k, v in sorted(os.environ.items()) if k.startswith("KICAD")})
