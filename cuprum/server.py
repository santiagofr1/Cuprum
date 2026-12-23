"""stdlib HTTP server: static web/ files and the board API, a translation of requests into Session calls. Bound to
127.0.0.1 only."""
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, picker
from .project import ProjectError
from .roots import OutsideRoots
from .session import Busy, Conflict, Invalid, NoResults
from .version import git_commit

WEB = (Path(__file__).parent / "web").resolve()
mimetypes.add_type("text/javascript", ".js")


class Handler(BaseHTTPRequestHandler):
    session = None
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

    def _error(self, status, msg, extra=None):
        self._send(status, json.dumps({"error": msg}).encode(), "application/json", extra)

    def _refuse(self, status, msg):
        """Refuse a request before reading its body: the connection is closed so the unread body is not taken as a request."""
        self.close_connection = True
        self._error(status, msg, {"Connection": "close"})
        return False

    def _allowed(self):
        """Host and Origin must be this server on loopback (a page of another site, or a rebound DNS name, is refused); a
        body must be JSON. Sends the refusal and returns False when the request is not allowed."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if (self.headers.get("Host") or "").lower() not in hosts:
            return self._refuse(403, "Host not allowed")
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() not in {"http://" + h for h in hosts}:
            return self._refuse(403, "Origin not allowed")
        if self.command in ("POST", "PUT"):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0:
                return self._refuse(400, "Invalid Content-Length")
            if n > 0 and self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                return self._refuse(415, "Content-Type must be application/json")
        return True

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, separators=(",", ":")).encode(), "application/json")

    def _query(self):
        return {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}

    def _board(self):
        if self.session.state is None:
            return self._error(409, "No project loaded")
        if "gzip" in self.headers.get("Accept-Encoding", ""):
            self._send(200, self.session.board_json(compressed=True), "application/json", {"Content-Encoding": "gzip"})
        else:
            self._send(200, self.session.board_json(), "application/json")

    def _static(self, rel):
        target = (WEB / rel).resolve()
        if ".." in rel.split("/") or WEB not in target.parents or not target.is_file():
            return self._error(404 if ".." not in rel else 403, "not found")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/json":
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def do_GET(self):
        if not self._allowed():
            return
        path = self.path.split("?", 1)[0]
        try:
            if path == "/":
                self._static("index.html")
            elif path.startswith("/static/"):
                self._static(path[len("/static/"):])
            elif path == "/api/state":
                self._json(200, {"project": self.session.project_info(), "version": __version__, "commit": git_commit()})
            elif path == "/api/recent":
                self._json(200, picker.recent_list())
            elif path in ("/api/browse", "/api/search"):
                self._picker(path)
            elif path == "/api/board":
                self._board()
            elif path.startswith(("/api/config", "/api/infer", "/api/checks", "/api/results", "/api/report")) and self.session.state is None:
                self._error(409, "No project loaded")
            elif path == "/api/config":
                self._json(200, self.session.settings().to_dict())
            elif path == "/api/infer":
                self._json(200, self.session.inference())
            elif path == "/api/checks":
                self._json(200, self.session.plan().checks)
            elif path == "/api/results/latest":
                data = self.session.latest_json()
                if data is None:
                    self._error(404, "no results yet")
                else:
                    self._send(200, data, "application/json")
            elif path == "/api/results" or path.startswith("/api/results/"):
                self._results([unquote(p) for p in path.split("/")[3:]])
            elif path == "/api/report":
                self._report()
            elif path.startswith("/api/run/") and path.endswith("/events"):
                self._events(path.split("/")[3])
            else:
                self._error(404, "not found")
        except Exception as e:
            self._error(500, str(e))

    do_HEAD = do_GET

    def _report(self):
        if self.session.latest_json() is None:
            return self._error(404, "no results yet: run the checks first")
        text = self.session.report()
        name = self.session.project.name
        extra = {"Content-Disposition": f'attachment; filename="{name}-cuprum-report.html"'} \
            if self._query().get("download") else None
        self._send(200, text.encode(), "text/html; charset=utf-8", extra)

    def _results(self, parts):
        """/api/results: the runs kept; /<id or latest>: one of them whole; /<id>/summary, /findings (filters and pages), /maps/<map id>."""
        q = self._query()
        try:
            if not parts:
                return self._json(200, self.session.history())
            run_id, what = parts[0], parts[1:]
            if not what:
                return self._json(200, self.session.results(run_id).read())
            if what == ["summary"]:
                return self._json(200, self.session.results(run_id).summary())
            if what == ["findings"]:
                try:
                    offset, limit = int(q.get("offset", 0)), int(q.get("limit", 100))
                except ValueError:
                    offset = limit = -1
                if offset < 0 or limit < 0:
                    return self._error(400, "offset and limit must be 0 or more")
                where = {k: q.get(k) for k in ("check", "group", "severity", "net", "ref")}
                where["new"] = True if q.get("new") == "1" else None
                return self._json(200, self.session.results(run_id).findings(where, offset, limit))
            if len(what) == 2 and what[0] == "maps":
                return self._send(200, self.session.results(run_id).map_png(what[1]), "image/png")
            self._error(404, "not found")
        except NoResults as e:
            self._error(404, str(e))

    def _picker(self, path):
        q = self._query()
        try:
            if path == "/api/browse":
                self._json(200, picker.browse(q.get("dir"), q.get("hidden") == "1"))
            else:
                self._json(200, picker.search(q.get("q", ""), q.get("root")))
        except picker.PickerError as e:
            self._error(e.status, str(e))

    def do_DELETE(self):
        if not self._allowed():
            return
        if urlsplit(self.path).path != "/api/recent":
            return self._error(404, "not found")
        try:
            self._json(200, picker.recent_remove(self._query().get("pro", "")))
        except Exception as e:
            self._error(500, str(e))

    def _resistance(self, body):
        """POST /api/resistance {a, b}. Works on the State it starts with and holds no lock while it solves."""
        try:
            raw = json.loads(body or b"{}")
            a, b = raw.get("a"), raw.get("b")
        except (ValueError, AttributeError):
            a = b = None
        if not all(isinstance(e, str) and e.strip() for e in (a, b)):
            return self._error(400, "Give the two ends as 'a' and 'b': a pad REF.NUM or a point x,y,layer")
        try:
            self._json(200, self.session.resistance(a, b))
        except ValueError as e:
            self._error(400, str(e))

    def _open(self, body):
        try:
            path = json.loads(body or b"{}").get("path")
        except (ValueError, AttributeError):
            path = None
        if not isinstance(path, str) or not path:
            return self._error(400, "Missing 'path'")
        try:
            self.session.open_project(path, remember=True)
        except Busy as e:
            return self._error(409, str(e))
        except OutsideRoots as e:
            return self._error(403, str(e))
        except ProjectError as e:
            return self._error(400, str(e))
        except Exception as e:  # a board that cannot be read
            return self._error(400, f"Could not load {path}: {e}")
        self._send(200, self.session.board_payload(), "application/json")

    def _events(self, run_id):
        job = self.session.job
        if job is None or job.id != run_id:
            return self._error(404, "unknown run")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        try:
            for kind, data in job.events():
                if kind == "ping":
                    self.wfile.write(b": ping\n\n")
                else:
                    self.wfile.write(f"event: {kind}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_PUT(self):
        if not self._allowed():
            return
        path = self.path.split("?", 1)[0]
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        try:
            if self.session.state is None:
                return self._error(409, "No project loaded")
            if path == "/api/run-selection":
                return self._put_selection(body)
            if path != "/api/config":
                return self._error(404, "not found")
            try:
                raw = json.loads(body or b"{}")
            except ValueError:
                return self._json(400, {"errors": [{"path": "", "message": "Invalid JSON"}]})
            base = raw.pop("base_revision", None) if isinstance(raw, dict) else None
            try:
                view = self.session.update_settings(raw, base)
            except Invalid as e:
                return self._json(400, {"errors": e.errors})
            except Conflict as e:
                return self._json(409, {"error": str(e), "conflict": True})
            self._json(200, view.to_dict())
        except Exception as e:
            self._error(500, str(e))

    def _put_selection(self, body):
        try:
            raw = json.loads(body or b"{}")
        except ValueError:
            return self._error(400, "Invalid JSON")
        if not isinstance(raw, dict) or "checks" not in raw:
            return self._error(400, 'The body must be {"checks": [ids] or null}')
        try:
            saved = self.session.set_selection(raw["checks"])
            self._json(200, saved._asdict())
        except ValueError as e:
            self._error(400, str(e))
        except Busy as e:
            self._error(409, str(e))

    def do_POST(self):
        if not self._allowed():
            return
        path = self.path.split("?", 1)[0]
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        try:
            if path == "/api/open":
                self._open(body)
            elif self.session.state is None and path.startswith("/api/"):
                self._error(409, "No project loaded")
            elif path == "/api/reload":
                self.session.reload()
                self._board()
            elif path == "/api/resistance":
                self._resistance(body)
            elif path.startswith("/api/run/") and path.endswith("/cancel"):
                run_id = path.split("/")[3]
                state = self.session.cancel_run(run_id)
                if state is None:
                    self._error(404, "unknown run")
                elif state is False:
                    self._error(409, "the run already finished")
                else:
                    self._json(200, {"id": run_id, "cancelling": True})
            elif path == "/api/run":
                try:
                    mode = json.loads(body or b"{}").get("mode", "full")
                    job = self.session.run(mode=mode)
                except ValueError as e:
                    return self._error(400, str(e))
                except Busy as e:
                    return self._error(409, str(e))
                self._json(200, {"id": job.id})
            else:
                self._error(404, "not found")
        except Exception as e:
            self._error(500, str(e))


def make_server(session, port, tries=21, host=None):
    """Bind on `host`, else CUPRUM_BIND, else 127.0.0.1. In a container (CUPRUM_BIND) the port is the published one: no other is tried."""
    host = host or os.environ.get("CUPRUM_BIND") or "127.0.0.1"
    if os.environ.get("CUPRUM_BIND"):
        tries = 1
    handler = type("BoundHandler", (Handler,), {"session": session})
    for p in range(port, port + tries):
        try:
            return ThreadingHTTPServer((host, p), handler)
        except OSError:
            continue
    raise OSError(f"No free port between {port} and {port + tries - 1}")
