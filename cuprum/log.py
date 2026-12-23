"""The log of a session: one file per process in Cuprum's data folder, for bug reports (bug_report.py).

It holds the version, the commands, how long things took and the tracebacks of what failed. Every line is redacted as it
is written: no session token, no name of the person or the computer, and no folder of theirs (see redact)."""
import getpass
import logging
import logging.handlers
import os
import platform
import re
import socket
import sys
import time
from pathlib import Path

from .version import version_line

MAX_BYTES = 1_000_000           # of a log file; BACKUPS more of the same session are kept
BACKUPS = 2
SESSIONS = 10                   # sessions whose log is kept

root = logging.getLogger("cuprum")
root.setLevel(logging.INFO)
root.propagate = False          # the log is a file: nothing of it goes to stderr, nor to stdout
root.addHandler(logging.NullHandler())
log = logging.getLogger("cuprum.session")

_secrets = set()
_folders = {}                   # a folder of the person -> what is written instead
_handler = None


def data_dir():
    """Cuprum's data folder of the user; CUPRUM_DATA_DIR replaces it."""
    given = os.environ.get("CUPRUM_DATA_DIR")
    if given:
        return Path(given)
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Cuprum"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Cuprum"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "cuprum"


def logs_dir():
    return data_dir() / "logs"


# ---------------------------------------------------------------- redaction
TOKEN = re.compile(r"(token=|token |cuprum_token_\d+=)[A-Za-z0-9._~-]{16,}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
HOME = re.compile(r"(?:(?<![A-Za-z])[A-Za-z]:)?[\\/]+(?:home|Users)[\\/]+[^\\/\s\"':,;)]+|(?<![\w.~/])/root(?![\w-])")
# where people keep their files (their home, mounted disks, any Windows path): of such a path only the file name stays
TAIL = r"(?:(?![A-Za-z]:[\\/]|\s/)[^\"'\n:*?<>|])*"            # spaces belong to a path; the next path does not
ELSEWHERE = re.compile(r"(?:~[\\/]|(?<![\w.~/>-])/(?:media|mnt|run/media|srv|Volumes|data|projects)[\\/]|(?<![A-Za-z])[A-Za-z]:[\\/]+)" + TAIL)
NOT_NAMES = {"root", "cuprum", "user", "localhost"}     # they say nothing about anybody, and are words of the log


def secret(value):
    """Never write `value`."""
    if value:
        _secrets.add(str(value))


def private(folder, name="<project>"):
    """Write `name` instead of the path of `folder`."""
    for path in {str(folder), os.path.realpath(folder)}:
        if len(Path(path).parts) > 1:           # not "/" nor ".": that would replace every separator
            _folders[path] = name


def _names():
    """[(a name of the person or the computer, what is written instead)]."""
    out = []
    try:
        out.append((getpass.getuser(), "<user>"))
    except (OSError, KeyError, ImportError):
        pass
    try:
        import pwd
        out.append((pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip(), "<user>"))
    except (ImportError, KeyError, AttributeError):
        pass
    out.append((socket.gethostname(), "<host>"))
    return [(n, instead) for n, instead in out if len(n) >= 2 and n.lower() not in NOT_NAMES]


def redact(text):
    """`text` without the session token, e-mail addresses, the names of the person and the computer, and their folders."""
    for value in (*_secrets, os.environ.get("CUPRUM_TOKEN")):
        if value:
            text = text.replace(value, "<token>")
    text = TOKEN.sub(r"\1<token>", text)
    folders = dict(_folders)
    for path, name in ((str(Path(__file__).resolve().parent.parent), "<cuprum>"), (str(Path.home()), "~"),
                       (os.path.realpath(Path.home()), "~")):
        if len(Path(path).parts) > 1:
            folders.setdefault(path, name)
    for path in sorted(folders, key=len, reverse=True):
        for spelled in {path, path.replace("\\", "\\\\"), path.replace("\\", "/")}:
            text = re.sub(re.escape(spelled) + r"(?![\w.-])", lambda m, name=folders[path]: name, text)
    text = HOME.sub("~", text)
    text = ELSEWHERE.sub(_short, text)
    text = EMAIL.sub("<email>", text)
    for name, instead in _names():
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", instead, text, flags=re.IGNORECASE)
    return text


def _short(match):
    """A path as it is kept: the file name, or from site-packages on, which tells the library."""
    parts = re.split(r"[\\/]+", match.group().rstrip("\\/ "))
    start = parts.index("site-packages") if "site-packages" in parts else len(parts) - 1
    return "<path>/" + "/".join(parts[start:])


class _Redacted(logging.Formatter):
    def format(self, record):
        return redact(super().format(record))


# ---------------------------------------------------------------- the file
def sessions(folder=None):
    """[[files of one session, oldest first]], the oldest session first."""
    found = {}
    for path in Path(folder or logs_dir()).glob("*.log*"):
        found.setdefault(path.name.split(".log")[0], []).append(path)
    return [sorted(found[k], key=lambda p: p.suffix == ".log") for k in sorted(found)]


def _prune(folder):
    for files in sessions(folder)[:-(SESSIONS - 1)]:
        for path in files:
            try:
                path.unlink()
            except OSError:
                pass


def start():
    """Open the log of this process (once; again when the data folder is another). Without a folder to write to, there is
    no log and nothing else changes."""
    global _handler
    folder = logs_dir()
    if _handler and Path(_handler.baseFilename).parent == folder.resolve():
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _prune(folder)
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
        handler = logging.handlers.RotatingFileHandler(folder.resolve() / name, maxBytes=MAX_BYTES, backupCount=BACKUPS,
                                                       encoding="utf-8", delay=True)
    except OSError:
        return
    handler.setFormatter(_Redacted("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    if _handler:
        root.removeHandler(_handler)
        _handler.close()
    _handler = handler
    root.addHandler(handler)
    log.info("%s, Python %s, %s %s", version_line(), platform.python_version(), platform.system(), platform.machine())
