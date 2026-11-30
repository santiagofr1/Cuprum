"""stdlib HTTP server: static web/ files and the board API. Bound to 127.0.0.1 only."""
import gzip
import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .board import load_board
from .board_json import board_to_json

WEB = (Path(__file__).parent / "web").resolve()
mimetypes.add_type("text/javascript", ".js")


class BoardStore:
    """Holds the loaded board JSON. All pcbnew work happens under one lock."""

    def __init__(self, project):
        self.project = project
        self.lock = threading.Lock()
        self.json_bytes = b""
        self.mtime = None

    def load(self):
        with self.lock:
            self._load()

    def _load(self):
        mtime = self.project.pcb.stat().st_mtime
        board = load_board(self.project.pcb)
        self.json_bytes = json.dumps(board_to_json(self.project, board), separators=(",", ":")).encode()
        self.gzip_bytes = gzip.compress(self.json_bytes, 5)
        self.mtime = mtime

    def reload_if_changed(self):
        with self.lock:
            if self.project.pcb.stat().st_mtime != self.mtime:
                self._load()


class Handler(BaseHTTPRequestHandler):
    store = None
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def log_error(self, fmt, *args):
        super().log_message(fmt, *args)

    def _send(self, status, body, ctype, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status, msg):
        self._send(status, json.dumps({"error": msg}).encode(), "application/json")

    def _board(self):
        if "gzip" in self.headers.get("Accept-Encoding", ""):
            self._send(200, self.store.gzip_bytes, "application/json", {"Content-Encoding": "gzip"})
        else:
            self._send(200, self.store.json_bytes, "application/json")

    def _static(self, rel):
        target = (WEB / rel).resolve()
        if ".." in rel.split("/") or WEB not in target.parents or not target.is_file():
            return self._error(404 if ".." not in rel else 403, "no encontrado")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/json":
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/":
                self._static("index.html")
            elif path.startswith("/static/"):
                self._static(path[len("/static/"):])
            elif path == "/api/board":
                self._board()
            else:
                self._error(404, "no encontrado")
        except Exception as e:
            self._error(500, str(e))

    do_HEAD = do_GET

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        try:
            if path == "/api/reload":
                self.store.reload_if_changed()
                self._board()
            else:
                self._error(404, "no encontrado")
        except Exception as e:
            self._error(500, str(e))


def make_server(store, port, tries=21):
    handler = type("BoundHandler", (Handler,), {"store": store})
    for p in range(port, port + tries):
        try:
            return ThreadingHTTPServer(("127.0.0.1", p), handler)
        except OSError:
            continue
    raise OSError(f"No hay puertos libres entre {port} y {port + tries - 1}")
