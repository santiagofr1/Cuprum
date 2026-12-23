"""The servers of this user that are running, so that one that has a project open is used again (`cuprum open --reuse`).

Each writes run/<pid>.json in Cuprum's data folder, readable by its owner only: its port, its session token and a key of its
own. Before the token is sent to that port, whoever listens there must prove that it holds the key: a file left behind by a
server that died could name a port another user of the computer has taken since.
"""
import contextlib
import hashlib
import hmac
import json
import os
import secrets
import urllib.request
from pathlib import Path

from .log import data_dir
from .version import version_line

TIMEOUT_S = 2.0
# never through a proxy of the environment: the server is on loopback and the request carries the token
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def folder():
    return data_dir() / "run"


def proof(key, nonce):
    return hmac.new(key.encode(), nonce.encode("utf-8", "replace"), hashlib.sha256).hexdigest()


@contextlib.contextmanager
def registered(port, token, key):
    """While this is open, the server on `port` can be found. Without a folder to write to, it just cannot."""
    path = folder() / f"{os.getpid()}-{port}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        path.unlink(missing_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "port": port, "token": token, "key": key}, f)
    except OSError:
        yield None
        return
    try:
        yield path
    finally:
        with contextlib.suppress(OSError):
            path.unlink()


def _alive(pid):
    if os.name == "nt":                             # os.kill would end it there
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def _get(url, headers=None):
    with _opener.open(urllib.request.Request(url, headers=headers or {}), timeout=TIMEOUT_S) as r:
        return json.loads(r.read())


def find(project):
    """The address (with the token) of a running server of this user that has `project` open, or None. A server of another
    version of Cuprum is not used."""
    wanted = Path(project.pro or project.pcb).resolve()
    for path in sorted(folder().glob("*.json"), reverse=True):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            pid, port, token, key = int(entry["pid"]), int(entry["port"]), str(entry["token"]), str(entry["key"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not _alive(pid):
            with contextlib.suppress(OSError):
                path.unlink()
            continue
        base = f"http://127.0.0.1:{port}"
        try:
            nonce = secrets.token_hex(16)
            hello = _get(f"{base}/api/hello?nonce={nonce}")
            if not hmac.compare_digest(str(hello.get("proof")), proof(key, nonce)) or hello.get("version") != version_line():
                continue
            open_now = _get(f"{base}/api/state", {"Authorization": f"token {token}"})["project"]
            if open_now and Path(open_now["pro"]).resolve() == wanted:
                return f"{base}/?token={token}"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return None
