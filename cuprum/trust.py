"""The rule files of a project and which of them this user trusts.

`cuprum_rules/*.py` next to a project is a program, and projects are downloaded and shared. So the files are read as bytes,
never imported from disk, and only run when their hash is the one the user trusted for that folder. What is trusted is kept in
Cuprum's data folder of the user, never in the project (docs/DECISIONS.md, D24)."""
import hashlib
import json
import os
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from .files import write_atomic
from .log import data_dir

FOLDER = "cuprum_rules"
STORE = "trusted_rules.json"
MAX_FILES = 50
MAX_BYTES = 262_144                     # of all the files together: more than anybody reads before trusting


class Changed(ValueError):
    """The files are not the ones that were shown."""


@dataclass(frozen=True)
class Bundle:
    names: Tuple[str, ...]              # every .py of the folder
    files: Dict[str, bytes]             # those that could be read
    problem: Optional[str] = None       # why the whole folder cannot be trusted

    @property
    def digest(self):
        """Of exactly what would run; None when it cannot be trusted."""
        if self.problem:
            return None
        found = hashlib.sha256()
        for name in sorted(self.files):
            for part in (name.encode(), self.files[name]):
                found.update(len(part).to_bytes(8, "big") + part)
        return found.hexdigest()


def read(project_dir):
    """The Bundle of a project, None when it has no rule files. Never follows a symbolic link."""
    folder = Path(project_dir) / FOLDER
    try:
        info = folder.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode):
        return Bundle((), {}, f"{FOLDER} is a symbolic link")
    if not stat.S_ISDIR(info.st_mode):
        return None
    try:
        names = tuple(sorted(n for n in os.listdir(folder) if n.endswith(".py")))
    except OSError:
        return Bundle((), {}, f"{FOLDER} cannot be listed")
    if not names:
        return None
    if len(names) > MAX_FILES:
        return Bundle(names[:MAX_FILES], {}, f"more than {MAX_FILES} files")
    files, problem, left = {}, None, MAX_BYTES
    for name in names:
        data = _plain_file(folder / name, left + 1)
        if data is None:
            problem = f"{visible(name)} is a symbolic link, not a plain file, or cannot be read"
            continue
        left -= len(data)
        if left < 0:
            return Bundle(names, files, f"the files are larger than {MAX_BYTES // 1024} KiB")
        try:
            data.decode("utf-8")
            name.encode("utf-8")
        except UnicodeError:
            problem = f"{visible(name)} is not UTF-8 text"
        files[name] = data
    return Bundle(names, files, problem)


def _plain_file(path, most):
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        # NONBLOCK: a pipe put there meanwhile must not hang the open
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as f:
            return f.read(most) if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else None
    except OSError:
        return None


def visible(text):
    """`text` with nothing that hides from a reader: control and formatting characters (terminal escapes, right to left
    overrides) are written as \\uXXXX. Line ends stay as Python reads them."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp")
                   else f"\\u{ord(c):04x}" for c in text)


# ---------------------------------------------------------------- what the user trusts
def _store(project_dir):
    """The trust file, or None when it would be inside the project: a project never says what is trusted."""
    path = (data_dir() / STORE).resolve()
    return None if path.is_relative_to(Path(project_dir).resolve()) else path


def _trusted(path):
    try:
        found = json.loads(path.read_text(encoding="utf-8"))["projects"]
        return dict(found)
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def is_trusted(project_dir, bundle):
    path = _store(project_dir)
    digest = bundle and bundle.digest
    return bool(path and digest) and _trusted(path).get(str(Path(project_dir).resolve())) == digest


def trust(project_dir, digest):
    """Trust the rules of this project as they were shown (`digest`). Raises Changed when they are others by now, ValueError
    when they cannot be trusted. Only for an explicit action of the user."""
    bundle = read(project_dir)
    if bundle is None:
        raise ValueError(f"There are no rules in {FOLDER}/")
    if bundle.problem:
        raise ValueError(f"These rules cannot be trusted: {bundle.problem}")
    if digest != bundle.digest:
        raise Changed("The rule files changed since they were shown: look at them again")
    path = _store(project_dir)
    if path is None:
        raise ValueError("Cuprum's data folder is inside the project: nothing can be trusted there")
    _save(path, dict(_trusted(path), **{str(Path(project_dir).resolve()): digest}))


def revoke(project_dir):
    path = _store(project_dir)
    if path is None:
        return
    found = _trusted(path)
    if found.pop(str(Path(project_dir).resolve()), None):
        _save(path, found)


def _save(path, projects):
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps({"projects": projects}, indent=1) + "\n")
    os.chmod(path, 0o600)
