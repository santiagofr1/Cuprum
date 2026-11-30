"""stdlib HTTP server: static web/ files and the board API. Bound to 127.0.0.1 only."""
import gzip
import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from shapely.geometry import Point

from .board import board_facts, load_board
from .board_json import board_to_json
from .config import TOML_NAME, Ctx, inferred_json, load_toml, merged, save_toml, validate
from .geometry import net_copper
from .infer import infer
from .runner import RunInput, RunState, check_plan, latest
from .schematic import _stamp, load_netlist

WEB = (Path(__file__).parent / "web").resolve()
mimetypes.add_type("text/javascript", ".js")


class BoardStore:
    """Holds the loaded board JSON, facts and inference. All pcbnew work happens under one lock."""

    def __init__(self, project):
        self.project = project
        self.lock = threading.Lock()
        self.json_bytes = b""
        self.mtime = None
        self.sch_stamp = None
        self.board = None
        self.facts = None
        self.netlist = None
        self.inferred = None
        self._copper = {}
        self.run = None

    def load(self):
        with self.lock:
            self._load()

    def _load(self):
        mtime = self.project.pcb.stat().st_mtime
        board = load_board(self.project.pcb)
        self.board = board
        self._copper = {}
        self.json_bytes = json.dumps(board_to_json(self.project, board), separators=(",", ":")).encode()
        self.gzip_bytes = gzip.compress(self.json_bytes, 5)
        self.facts = board_facts(self.project, board)
        self.mtime = mtime
        self._infer()

    def _infer(self):
        self.sch_stamp = _stamp(self.project)
        self.netlist = load_netlist(self.project)
        self.inferred = infer(self.project, self.facts, self.netlist)

    def reload_if_changed(self):
        with self.lock:
            if self.project.pcb.stat().st_mtime != self.mtime:
                self._load()
            elif _stamp(self.project) != self.sch_stamp:
                self._infer()

    # ---- runs ----
    def start_run(self):
        """Start a run in a worker thread; None when one is already active."""
        if self.run and not self.run.finished:
            return None
        self.run = RunState(self)  # the worker takes the board lock; a changed file is reloaded by the next request
        self.run.start()
        return self.run

    def plan_json(self):
        self.reload_if_changed()
        with self.lock:
            return check_plan(self.project, RunInput(self.board, self.facts, self.netlist, self.inferred))

    # ---- configuration ----
    def config_json(self):
        self.reload_if_changed()
        with self.lock:
            return merged(self.project, self.facts, self.netlist, self.inferred)

    def infer_json(self):
        self.reload_if_changed()
        with self.lock:
            return inferred_json(self.inferred)

    def _point_in_net(self, x, y, layer, net):
        key = (net, layer)
        if key not in self._copper:
            self._copper[key] = net_copper(self.board, net, self.board.GetLayerID(layer))
        return self._copper[key].buffer(1e-6).contains(Point(x, y))

    def put_config(self, raw):
        """Validate and save declared values. Returns (merged or None, errors)."""
        self.reload_if_changed()
        with self.lock:
            pads = {p["id"]: p["net"] for p in self.facts["pads"]}
            ctx = Ctx(self.facts["nets"], self.facts["layers"], pads.get, self._point_in_net)
            declared, errors = validate(raw, ctx)
            if errors:
                return None, errors
            save_toml(self.project.dir / TOML_NAME, declared, self.project.name)
            return merged(self.project, self.facts, self.netlist, self.inferred), []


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

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, separators=(",", ":")).encode(), "application/json")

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
            elif path == "/api/config":
                self._json(200, self.store.config_json())
            elif path == "/api/infer":
                self._json(200, self.store.infer_json())
            elif path == "/api/checks":
                self._json(200, self.store.plan_json())
            elif path == "/api/results/latest":
                data = latest(self.store.project)
                if data is None:
                    self._error(404, "no results yet")
                else:
                    self._send(200, data, "application/json")
            elif path.startswith("/api/run/") and path.endswith("/events"):
                self._events(path.split("/")[3])
            else:
                self._error(404, "no encontrado")
        except Exception as e:
            self._error(500, str(e))

    do_HEAD = do_GET

    def _events(self, run_id):
        run = self.store.run
        if run is None or run.id != run_id:
            return self._error(404, "unknown run")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def write(kind, data):
            if kind == "ping":
                self.wfile.write(b": ping\n\n")
            else:
                self.wfile.write(f"event: {kind}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode())
            self.wfile.flush()
        try:
            run.stream(write)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_PUT(self):
        path = self.path.split("?", 1)[0]
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        try:
            if path != "/api/config":
                return self._error(404, "no encontrado")
            try:
                raw = json.loads(body or b"{}")
            except ValueError:
                return self._json(400, {"errors": [{"path": "", "message": "JSON inválido"}]})
            result, errors = self.store.put_config(raw)
            if errors:
                self._json(400, {"errors": errors})
            else:
                self._json(200, result)
        except Exception as e:
            self._error(500, str(e))

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        try:
            if path == "/api/reload":
                self.store.reload_if_changed()
                self._board()
            elif path == "/api/run":
                run = self.store.start_run()
                if run is None:
                    self._error(409, "a run is already active")
                else:
                    self._json(200, {"id": run.id})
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
