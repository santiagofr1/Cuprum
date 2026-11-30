"""Project picker backend: recent projects (~/.config/cuprum/recent.json), folder browsing and project search."""
import json
import os
import time
from pathlib import Path

MAX_RECENT = 15
MAX_DEPTH = 8
MAX_RESULTS = 200
SEARCH_SECONDS = 3.0
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".cache", "snap"}


class PickerError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _recent_file():
    return Path.home() / ".config" / "cuprum" / "recent.json"


def _read():
    try:
        data = json.loads(_recent_file().read_text(encoding="utf-8"))
        return [e for e in data if isinstance(e, dict) and e.get("pro")]
    except (OSError, ValueError, TypeError):
        return []


def _write(items):
    f = _recent_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[:MAX_RECENT], indent=1), encoding="utf-8")
    os.replace(tmp, f)


def recent_list():
    """[{name, pro, dir, opened_at, exists}] newest first."""
    out = [{"name": e.get("name", ""), "pro": e["pro"], "dir": e.get("dir", ""), "opened_at": e.get("opened_at", 0),
            "exists": Path(e["pro"]).exists()} for e in _read()]
    return sorted(out, key=lambda e: -e["opened_at"])[:MAX_RECENT]


def recent_add(name, pro, directory):
    items = [e for e in _read() if e["pro"] != str(pro)]
    items.insert(0, {"name": name, "pro": str(pro), "dir": str(directory), "opened_at": time.time()})
    _write(items)


def recent_remove(pro):
    _write([e for e in _read() if e["pro"] != pro])
    return recent_list()


def _has_project(path):
    try:
        with os.scandir(path) as it:
            return any(e.name.endswith(".kicad_pro") and e.is_file() for e in it)
    except OSError:
        return False


def browse(directory=None, hidden=False):
    """Folders (with a flag when they hold a .kicad_pro) and project files of one folder."""
    d = Path(directory).expanduser() if directory else Path.home()
    try:
        d = d.resolve()
        if not d.is_dir():
            raise PickerError(404, f"Not a folder: {d}")
        scan = list(os.scandir(d))
    except PermissionError:
        raise PickerError(403, f"Cannot read {d}: permission denied")
    except OSError as e:
        raise PickerError(404, f"Cannot read {d}: {e.strerror or e}")
    dirs, pros = [], []
    for e in scan:
        try:
            if e.is_dir():
                if e.name.startswith(".") and not hidden:
                    continue
                p = str(Path(e.path).resolve())
                dirs.append({"name": e.name, "path": p, "kind": "dir", "has_project": _has_project(p)})
            elif e.name.endswith(".kicad_pro") and e.is_file():
                pros.append({"name": e.name, "path": str(Path(e.path).resolve()), "kind": "project", "has_project": False})
        except OSError:
            continue
    dirs.sort(key=lambda x: x["name"].lower())
    pros.sort(key=lambda x: x["name"].lower())
    return {"dir": str(d), "parent": str(d.parent) if d.parent != d else None, "entries": dirs + pros}


def search(q, root=None):
    """.kicad_pro files under root whose file name or parent folder contains q. Stops at 200 results or 3 s."""
    start = Path(root).expanduser() if root else Path.home()
    try:
        start = start.resolve()
    except OSError:
        raise PickerError(404, f"Cannot read {start}")
    if not start.is_dir():
        raise PickerError(404, f"Not a folder: {start}")
    needle = q.strip().lower()
    out, truncated = [], False
    if not needle:
        return {"root": str(start), "results": [], "truncated": False}
    deadline = time.monotonic() + SEARCH_SECONDS
    stack = [(str(start), 0)]
    while stack and not truncated:
        path, depth = stack.pop()
        if time.monotonic() > deadline:
            truncated = True
            break
        try:
            with os.scandir(path) as it:
                entries = list(it)
        except OSError:
            continue
        parent = os.path.basename(path).lower()
        for e in entries:
            try:
                if e.is_dir():
                    n = e.name
                    if depth < MAX_DEPTH and not n.startswith(".") and n not in SKIP_DIRS and not n.endswith("-backups"):
                        stack.append((e.path, depth + 1))
                elif e.name.endswith(".kicad_pro") and (needle in e.name[:-len(".kicad_pro")].lower() or needle in parent):
                    out.append({"name": e.name[:-len(".kicad_pro")], "pro": e.path, "dir": path})
                    if len(out) >= MAX_RESULTS:
                        truncated = True
                        break
            except OSError:
                continue
    out.sort(key=lambda r: (r["name"].lower(), r["pro"]))
    return {"root": str(start), "results": out, "truncated": truncated}
