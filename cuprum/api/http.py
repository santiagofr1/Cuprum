"""The web server: the files of the interface and the API, a translation of requests into Session calls (FastAPI on
uvicorn). Bound to 127.0.0.1 only; security.py says who may talk to it."""
import asyncio
import json
import logging
import mimetypes
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import Response, StreamingResponse, RedirectResponse
from pydantic.json_schema import models_json_schema
from starlette.exceptions import HTTPException

from .. import __version__, bug_report, datasheets, instances, picker
from .. import log as session_log
from ..export import NoTable
from ..kicad import KiCadError
from ..model.settings import json_schema
from ..project import ProjectError
from ..results import is_what_if
from ..roots import OutsideRoots
from ..session import KEEPALIVE_S, Busy, Conflict, Invalid, NoResults
from ..version import git_commit, version_line
from . import models as m
from .security import Guard, cookie_name, session_token

WEB = (Path(__file__).parent.parent / "web").resolve()
POLL_S = 0.05                       # how often a stream of events looks for new ones
REF = "#/components/schemas/"
log = logging.getLogger("cuprum.web")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/woff2", ".woff2")


def _dumps(obj):
    return json.dumps(obj, separators=(",", ":"))


def reply(obj, status=200):
    return Response(_dumps(obj).encode(), status, media_type="application/json")


def raw_reply(body, headers=None):
    """JSON that is serialised already."""
    return Response(body, media_type="application/json", headers=headers)


def error(status, message):
    return reply({"error": message}, status)


async def raw_body(request: Request):
    return await request.body()


def _parsed(body):
    """The JSON of a body ({} when empty); None when it is not a JSON object."""
    try:
        value = json.loads(body or b"{}")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _gives(model, *errors, **content):
    """`responses` of a route for the OpenAPI: what 200 holds and which errors it answers with."""
    out = {200: {"model": model, **content} if model else content}
    out.update({status: {"model": m.Errors if status == 400 and model in (m.Settings, m.PowerTree) else m.Error} for status in (401, 403, *errors)})
    return out


def _takes(name, required=True):
    return {"requestBody": {"required": required, "content": {"application/json": {"schema": {"$ref": REF + name}}}}}


def _suffix(session, run):
    """Of the name of a download: a what-if run says so."""
    return "-what-if" if run != "latest" and is_what_if(session.results(run).folder) else ""


def create_app(session, token, port, stopping=lambda: False, key=None):
    """The application for `session`, served on 127.0.0.1:`port`. `stopping()`: the server is closing.
    `key`: what /api/hello proves to hold (instances.py)."""
    app = FastAPI(title="Cuprum", version=__version__, docs_url=None, redoc_url=None,     # no pages that load from a CDN
                  redirect_slashes=False, generate_unique_id_function=lambda route: route.name)
    app.add_middleware(Guard, token=token, port=port)
    app.add_middleware(Logged)                          # outside Guard: what it refuses is noted too
    session_log.secret(token)

    def loaded():
        if session.state is None:
            raise HTTPException(409, "No project loaded")
    project = [Depends(loaded)]

    @app.exception_handler(HTTPException)
    def http_error(request, e):
        return error(e.status_code, "not found" if e.status_code == 404 and e.detail == "Not Found" else e.detail)

    @app.exception_handler(RequestValidationError)
    def bad_request(request, e):
        where = e.errors()[0]["loc"][-1]
        if where in ("offset", "limit"):
            return error(400, "offset and limit must be 0 or more")
        return error(400, f"{where}: {e.errors()[0]['msg']}")

    @app.exception_handler(NoResults)
    def no_results(request, e):
        return error(404, str(e))

    @app.exception_handler(picker.PickerError)
    def picker_error(request, e):
        return error(e.status, str(e))

    @app.exception_handler(KiCadError)
    def kicad_error(request, e):
        return error(409, str(e))

    # ---- the interface ----
    def static(rel):
        target = (WEB / rel).resolve()
        if ".." in rel.split("/") or WEB not in target.parents or not target.is_file():
            return error(404 if ".." not in rel else 403, "not found")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/json":
            ctype += "; charset=utf-8"
        return Response(target.read_bytes(), headers={"Content-Type": ctype})

    @app.get("/", include_in_schema=False)
    def index():
        return static("dist/index.html")            # frontend/, built

    @app.get("/new", include_in_schema=False)
    def old_address():
        return RedirectResponse("/", 303)           # where the interface was while the classic one was at "/"

    @app.get("/static/{rel:path}", include_in_schema=False)
    def static_file(rel: str):
        return static(rel)

    @app.post("/api/bug-report", response_class=Response, openapi_extra=_takes("BugReportRequest", required=False),
              responses=_gives(None, 400, 409, description="The zip to attach to a bug report", content={"application/zip": {}}))
    def make_bug_report(body: bytes = Depends(raw_body)):
        raw = _parsed(body)
        if raw is None or not isinstance(raw.get("board", False), bool):
            return error(400, 'The body must be {"board": true or false}')
        if raw.get("board") and session.project is None:
            return error(409, "No project loaded")
        name = bug_report.file_name()
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / name
            try:
                session.bug_report(file, raw.get("board", False))
            except Exception as e:
                log.exception("bug report")
                return error(400, f"Could not make the report: {e}")
            data = file.read_bytes()
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/hello", include_in_schema=False)
    def hello(nonce: str = ""):
        if not key:
            return error(404, "not found")
        return reply({"proof": instances.proof(key, nonce[:128]), "version": version_line()})

    # ---- projects ----
    @app.get("/api/state", responses=_gives(m.AppState))
    def get_state():
        return reply({"project": session.project_info(), "version": __version__, "commit": git_commit()})

    @app.get("/api/recent", responses=_gives(list[m.Recent]))
    def get_recent():
        return reply(picker.recent_list())

    @app.delete("/api/recent", responses=_gives(list[m.Recent]))
    def remove_recent(pro: str = ""):
        return reply(picker.recent_remove(pro))

    @app.get("/api/browse", responses=_gives(m.Folder, 404))
    def browse(directory: Optional[str] = Query(None, alias="dir"), hidden: str = ""):
        return reply(picker.browse(directory or None, hidden == "1"))

    @app.get("/api/search", responses=_gives(m.Search, 404))
    def search(q: str = "", root: Optional[str] = None):
        return reply(picker.search(q, root or None))

    @app.post("/api/open", responses=_gives(m.Opened, 400, 409), openapi_extra=_takes("OpenRequest"))
    def open_project(body: bytes = Depends(raw_body)):
        path = (_parsed(body) or {}).get("path")
        if not isinstance(path, str) or not path:
            return error(400, "Missing 'path'")
        try:
            session.open_project(path, remember=True)
        except Busy as e:
            return error(409, str(e))
        except OutsideRoots as e:
            return error(403, str(e))
        except ProjectError as e:
            return error(400, str(e))
        except Exception as e:  # a board that cannot be read
            return error(400, f"Could not load {path}: {e}")
        return raw_reply(session.board_payload())

    # ---- the board ----
    def board(request):
        if "gzip" in request.headers.get("Accept-Encoding", ""):
            return raw_reply(session.board_json(compressed=True), {"Content-Encoding": "gzip"})
        return raw_reply(session.board_json())

    @app.get("/api/board", dependencies=project, responses=_gives(m.Board, 409))
    def get_board(request: Request):
        return board(request)

    @app.post("/api/reload", dependencies=project, responses=_gives(m.Board, 409))
    def reload(request: Request):
        session.reload()
        return board(request)

    @app.post("/api/resistance", dependencies=project, responses=_gives(m.Resistance, 400, 409),
              openapi_extra=_takes("ResistanceRequest"))
    def resistance(body: bytes = Depends(raw_body)):
        """Works on the State it starts with and holds no lock while it solves."""
        raw = _parsed(body) or {}
        a, b = raw.get("a"), raw.get("b")
        if not all(isinstance(e, str) and e.strip() for e in (a, b)):
            return error(400, "Give the two ends as 'a' and 'b': a pad REF.NUM or a point x,y,layer")
        try:
            return reply(session.resistance(a, b))
        except ValueError as e:
            return error(400, str(e))

    # ---- settings ----
    @app.get("/api/config", dependencies=project, responses=_gives(m.Settings, 409))
    def get_config():
        return reply(session.settings().to_dict())

    @app.put("/api/config", dependencies=project, responses=_gives(m.Settings, 400, 409),
             openapi_extra=_takes("DeclaredSettings"))
    def put_config(body: bytes = Depends(raw_body)):
        try:
            raw = json.loads(body or b"{}")
        except ValueError:
            return reply({"errors": [{"path": "", "message": "Invalid JSON"}]}, 400)
        base = raw.pop("base_revision", None) if isinstance(raw, dict) else None
        try:
            view = session.update_settings(raw, base)
        except Invalid as e:
            return reply({"errors": e.errors}, 400)
        except Conflict as e:
            return reply({"error": str(e), "conflict": True}, 409)
        return reply(view.to_dict())

    @app.post("/api/import-datasheets", dependencies=project, responses=_gives(m.DatasheetImport, 400, 409))
    def import_datasheets():
        """Write to cuprum.toml the ratings of <project>/datasheets/extracted, marked as proposed; the folder is not chosen
        by the client."""
        try:
            result = session.import_datasheets()
        except datasheets.DatasheetError as e:
            return error(400, str(e))
        return reply({"imported": sum(len(v) - 1 for v in result["written"].values()),
                      "report": datasheets.report(result)})

    @app.post("/api/tree", dependencies=project, responses=_gives(m.PowerTree, 400, 409),
              openapi_extra=_takes("DeclaredSettings"))
    def preview_tree(body: bytes = Depends(raw_body)):
        """The power tree of settings that are not saved: the body of PUT /api/config without base_revision. Writes
        nothing and holds no lock while it solves."""
        try:
            raw = json.loads(body or b"{}")
        except ValueError:
            return reply({"errors": [{"path": "", "message": "Invalid JSON"}]}, 400)
        try:
            return reply(session.preview_tree(raw))
        except Invalid as e:
            return reply({"errors": e.errors}, 400)

    @app.get("/api/infer", dependencies=project, responses=_gives(m.Inference, 409))
    def get_inference():
        return reply(session.inference())

    # ---- checks and runs ----
    @app.get("/api/checks", dependencies=project, responses=_gives(list[m.PlannedCheck], 409))
    def get_checks():
        return reply(session.plan().checks)

    @app.put("/api/run-selection", dependencies=project, responses=_gives(m.SavedSelection, 400, 409),
             openapi_extra=_takes("SelectionRequest"))
    def set_selection(body: bytes = Depends(raw_body)):
        raw = _parsed(body)
        if raw is None or "checks" not in raw:
            return error(400, 'The body must be {"checks": [ids] or null}')
        try:
            return reply(session.set_selection(raw["checks"])._asdict())
        except ValueError as e:
            return error(400, str(e))
        except Busy as e:
            return error(409, str(e))

    @app.post("/api/run", dependencies=project, responses=_gives(m.Started, 400, 409),
              openapi_extra=_takes("RunRequest", required=False))
    def start_run(body: bytes = Depends(raw_body)):
        raw = _parsed(body)
        if raw is None:
            return error(400, "The body must be a JSON object")
        try:
            what_if = raw.get("what_if", False)
            if not isinstance(what_if, bool):
                return error(400, "what_if must be true or false")
            return reply({"id": session.run(mode=raw.get("mode", "full"), what_if=what_if).id})
        except ValueError as e:
            return error(400, str(e))
        except Busy as e:
            return error(409, str(e))

    @app.post("/api/run/{run_id}/cancel", dependencies=project, responses=_gives(m.Cancelling, 404, 409))
    def cancel_run(run_id: str):
        state = session.cancel_run(run_id)
        if state is None:
            return error(404, "unknown run")
        if state is False:
            return error(409, "the run already finished")
        return reply({"id": run_id, "cancelling": True})

    @app.get("/api/run/{run_id}/events", response_class=StreamingResponse, responses=_gives(
        None, 404, description="Server-Sent Events: `progress` (ProgressEvent), `check` (CheckEvent) and `done` (DoneEvent)",
        content={"text/event-stream": {"schema": {"type": "string"}}}))
    async def run_events(run_id: str):
        job = session.job
        if job is None or job.id != run_id:
            return error(404, "unknown run")
        return StreamingResponse(_events(job, stopping), headers={"Content-Type": "text/event-stream", "Connection": "close"})

    @app.get("/api/watch", dependencies=project, responses=_gives(m.Watch, 409))
    def get_watch():
        return reply(session.watch_status())

    @app.put("/api/watch", dependencies=project, responses=_gives(m.Watch, 400, 409), openapi_extra=_takes("WatchRequest"))
    def set_watch(body: bytes = Depends(raw_body)):
        raw = _parsed(body)
        if raw is None or not isinstance(raw.get("enabled"), bool):
            return error(400, 'The body must be {"enabled": true or false, "mode": "quick" or "full"}')
        if not raw["enabled"]:
            session.unwatch()
        else:
            try:
                session.watch(raw.get("mode", "quick"))
            except ValueError as e:
                return error(400, str(e))
        return reply(session.watch_status())

    # ---- user rules: trusting them is the person's action, shown the files first ----
    @app.get("/api/rules", dependencies=project, responses=_gives(m.Rules, 409))
    def get_rules():
        return reply(session.rules())

    @app.post("/api/rules/trust", dependencies=project, responses=_gives(m.Rules, 400, 409),
              openapi_extra=_takes("TrustRequest"))
    def trust_rules(body: bytes = Depends(raw_body)):
        digest = (_parsed(body) or {}).get("digest")
        if not isinstance(digest, str):
            return error(400, 'The body must be {"digest": that of the files shown}')
        try:
            return reply(session.trust_rules(digest))
        except Conflict as e:
            return reply({"error": str(e), "conflict": True}, 409)
        except (ValueError, OSError) as e:
            return error(400, str(e))

    @app.delete("/api/rules/trust", dependencies=project, responses=_gives(m.Rules, 409))
    def untrust_rules():
        return reply(session.untrust_rules())

    # ---- results ----
    @app.get("/api/results", dependencies=project, responses=_gives(list[m.RunInfo], 409))
    def get_history():
        return reply(session.history())

    @app.get("/api/results/latest", dependencies=project, responses=_gives(m.Run, 404, 409))
    def get_latest():
        data = session.latest_json()
        return error(404, "no results yet") if data is None else raw_reply(data)

    @app.get("/api/results/{run_id}", dependencies=project, responses=_gives(m.Run, 404, 409))
    def get_results(run_id: str):
        return reply(session.results(run_id).read())

    @app.get("/api/results/{run_id}/summary", dependencies=project, responses=_gives(m.RunSummary, 404, 409))
    def get_summary(run_id: str):
        return reply(session.results(run_id).summary())

    @app.get("/api/results/{run_id}/findings", dependencies=project, responses=_gives(m.Findings, 400, 404, 409))
    def get_findings(run_id: str, check: Optional[str] = None, group: Optional[str] = None, severity: Optional[str] = None,
                     net: Optional[str] = None, ref: Optional[str] = None, new: Optional[str] = None,
                     offset: int = Query(0, ge=0), limit: int = Query(100, ge=0)):
        where = {"check": check, "group": group, "severity": severity, "net": net, "ref": ref}
        where = {k: v or None for k, v in where.items()}
        where["new"] = True if new == "1" else None
        return reply(session.results(run_id).findings(where, offset, limit))

    @app.get("/api/results/{run_id}/maps/{map_id:path}", dependencies=project, response_class=Response,
             responses=_gives(None, 400, 404, 409, description="The map as a picture", content={"image/png": {}}))
    def get_map(run_id: str, map_id: str, lowest: Optional[float] = Query(None, alias="min", allow_inf_nan=False),
                highest: Optional[float] = Query(None, alias="max", allow_inf_nan=False),
                scale: Optional[m.ScaleKind] = None, palette: Optional[m.Palette] = None, outside: Optional[m.Outside] = None):
        """Coloured again from the stored values: over `min` to `max` (two maps shown side by side share one scale), on a
        linear or log scale, with a palette, and out of range saturated or hidden."""
        if (lowest is None) != (highest is None):
            return error(400, "Give min and max together")
        if lowest is not None and lowest > highest:
            return error(400, "min must not be above max")
        look = {"min": lowest, "max": highest, "scale": scale, "palette": palette, "outside": outside}
        look = {k: v for k, v in look.items() if v is not None}
        try:
            picture = session.results(run_id).map_png(map_id, look or None)
        except ValueError as e:
            return error(400, str(e))
        return Response(picture, media_type="image/png")

    @app.get("/api/results/{run_id}/export/{table}.csv", dependencies=project, response_class=Response,
             responses=_gives(None, 404, 409, description="findings, vias, drops or temperatures as CSV",
                              content={"text/csv": {}}))
    def get_table(run_id: str, table: str):
        run = session.results(run_id)
        try:
            text = run.table(table)
        except NoTable as e:
            return error(404, str(e))
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", session.project.name)
        return Response(text.encode(), headers={"Content-Type": "text/csv; charset=utf-8",
                                                "Content-Disposition": f'attachment; filename="{name}-{run.id}-{table}{_suffix(session, run.id)}.csv"'})

    @app.get("/api/results/{run_id}/probe", dependencies=project, responses=_gives(m.Probe, 400, 404, 409))
    def get_probe(run_id: str, x: float = Query(..., allow_inf_nan=False), y: float = Query(..., allow_inf_nan=False),
                  layer: str = Query(...)):
        """The net and the values of the maps of a run at a point (mm) of a copper layer."""
        try:
            return reply(session.probe(run_id, x, y, layer))
        except Invalid as e:
            return error(400, str(e))

    @app.get("/api/compare", dependencies=project, responses=_gives(m.Comparison, 404, 409))
    def get_comparison(before: str = "", after: str = ""):
        """What is new, fixed and still there from run `before` to run `after`, by default the previous and the latest."""
        return reply(session.comparison(before or None, after or None))

    @app.get("/api/report", dependencies=project, response_class=Response,
             responses=_gives(None, 400, 404, 409, description="The report of the last run", content={"text/html": {}}))
    def get_report(download: str = "", scales: str = "", run: str = "latest"):
        """`run`: by default the last one of the real board. `scales`: {map id: {min, max, scale, palette, outside}} as JSON, the colour scales to draw the maps with."""
        if run == "latest" and session.latest_json() is None:
            return error(404, "no results yet: run the checks first")
        try:
            looks = {k: v.model_dump(exclude_none=True) for k, v in m.Looks.validate_json(scales).items()} if scales else None
            text = session.report(looks, run)
        except ValueError as e:                          # a scales that is not one, or a log scale that cannot be
            return error(400, f"Bad scales: {e}")
        headers = {}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="{session.project.name}-cuprum-report{_suffix(session, run)}.html"'
        return Response(text.encode(), media_type="text/html", headers=headers)

    @app.post("/api/results/{run_id}/accept", dependencies=project, responses=_gives(m.Settings, 400, 404, 409),
              openapi_extra=_takes("AcceptRequest"))
    def accept_finding(run_id: str, body: bytes = Depends(raw_body)):
        """Accept a finding of a run with a reason ([[accept]] in cuprum.toml); it counts from the next run on."""
        raw = _parsed(body)
        if raw is None or not isinstance(raw.get("id"), str) or not isinstance(raw.get("reason"), str):
            return reply({"errors": [{"path": "", "message": 'The body must be {"id": finding id, "reason": text}'}]}, 400)
        finding = raw["id"]
        if all(f.get("id") != finding for f in session.results(run_id).findings()["findings"]):
            return error(404, f"No finding {finding} in that run")
        try:
            session.accept(finding, raw["reason"], raw.get("base_revision"), run_id)
        except Invalid as e:
            return reply({"errors": e.errors}, 400)
        except Conflict as e:
            return reply({"error": str(e), "conflict": True}, 409)
        return reply(session.settings().to_dict())

    # ---- KiCad ----
    @app.get("/api/kicad", dependencies=project, responses=_gives(m.KiCadStatus, 409))
    def get_kicad():
        return reply(session.kicad_status())

    @app.post("/api/kicad/show", dependencies=project, responses=_gives(m.KiCadShown, 400, 404, 409),
              openapi_extra=_takes("KiCadShowRequest"))
    def show_in_kicad(body: bytes = Depends(raw_body)):
        raw = _parsed(body) or {}
        finding, run = raw.get("id"), raw.get("run", "latest")
        if not isinstance(finding, str) or not isinstance(run, str):
            return error(400, 'The body must be {"id": finding id, "run": run id}')
        try:
            return reply(session.show_in_kicad(finding, run))
        except Invalid as e:
            return error(400, str(e))

    @app.post("/api/kicad/markers", dependencies=project, responses=_gives(m.KiCadMarked, 400, 404, 409),
              openapi_extra=_takes("KiCadMarkRequest", required=False))
    def mark_in_kicad(body: bytes = Depends(raw_body)):
        raw = _parsed(body)
        if raw is None or not isinstance(raw.get("run", "latest"), str):
            return error(400, 'The body must be {"run": run id}')
        return reply(session.mark_in_kicad(raw.get("run", "latest")))

    @app.delete("/api/kicad/markers", dependencies=project, responses=_gives(m.KiCadCleared, 409))
    def clear_kicad_markers():
        return reply(session.clear_kicad_markers())

    app.openapi = lambda: _openapi(app, port)
    return app


class Logged:
    """Notes what changes something or fails: method, path (never the query, which may carry the token), status and time."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method, path, started, status = scope["method"], scope["path"], time.monotonic(), []

        async def noted(message):
            if message["type"] == "http.response.start":
                status.append(message["status"])
            await send(message)
        try:
            await self.app(scope, receive, noted)
        except Exception:
            log.exception("%s %s failed", method, path)
            raise
        if method not in ("GET", "HEAD") or status and status[0] >= 500:
            log.info("%s %s: %s in %.2f s", method, path, status[0] if status else "no answer", time.monotonic() - started)


async def _events(job, stopping):
    """The events of a run from the first one until "done", as Server-Sent Events. No thread waits for them; the stream
    ends when the server closes, which would otherwise wait for it."""
    sent, quiet = 0, time.monotonic()
    while not stopping():
        batch, finished = job.since(sent)
        sent += len(batch)
        for kind, data in batch:
            yield f"event: {kind}\ndata: {_dumps(data)}\n\n"
        if finished:
            return
        if batch:
            quiet = time.monotonic()
        elif time.monotonic() - quiet >= KEEPALIVE_S:
            yield ": ping\n\n"
            quiet = time.monotonic()
        await asyncio.sleep(POLL_S)


def _openapi(app, port):
    """The schema of the routes, plus the bodies and events no route names, and the two ways to give the token."""
    if app.openapi_schema:
        return app.openapi_schema
    spec = get_openapi(title=app.title, version=app.version, routes=app.routes)
    schemas = spec.setdefault("components", {}).setdefault("schemas", {})
    _keys, extra = models_json_schema([(model, "validation") for model in m.EXTRA], ref_template=REF + "{model}")
    schemas.update(extra["$defs"])
    # the body of PUT /api/config is the structure of cuprum.toml (model/settings.py) and the revision it was read at
    settings = json.loads(json.dumps(json_schema()).replace('"#/$defs/', f'"{REF}Toml'))
    schemas.update({"Toml" + name: node for name, node in settings.pop("$defs", {}).items()})
    settings.setdefault("properties", {})["base_revision"] = {"type": "string", "description": "toml_revision it was read at"}
    schemas["DeclaredSettings"] = dict(settings, title="DeclaredSettings")
    for path in spec["paths"].values():
        for operation in path.values():
            operation["responses"].pop("422", None)          # a bad parameter is a 400 here
    spec["components"]["securitySchemes"] = {
        "header": {"type": "apiKey", "in": "header", "name": "Authorization", "description": "token <session token>"},
        "cookie": {"type": "apiKey", "in": "cookie", "name": cookie_name(port)}}
    spec["security"] = [{"header": []}, {"cookie": []}]
    app.openapi_schema = spec
    return spec


class Server:
    """uvicorn on a socket that is bound already, so the port is known, and connections wait, before it runs."""

    def __init__(self, session, sock, token):
        self.socket, self.token = sock, token
        self.server_address = sock.getsockname()
        self.key = secrets.token_hex(32)
        self.app = create_app(session, token, self.server_address[1], lambda: self._uvicorn.should_exit, self.key)
        # no access log: an address may carry the token
        self._uvicorn = uvicorn.Server(uvicorn.Config(
            self.app, http="h11", ws="none", loop="asyncio", lifespan="off", log_config=None, access_log=False,
            server_header=False, proxy_headers=False, timeout_graceful_shutdown=1))
        self._stopped = threading.Event()

    @property
    def url(self):
        """What the browser opens."""
        return f"http://127.0.0.1:{self.server_address[1]}/?token={self.token}"

    def serve_forever(self):
        try:
            self._uvicorn.run(sockets=[self.socket])
        finally:
            self._stopped.set()

    def shutdown(self):
        """Stop serve_forever, running in another thread, and wait for it."""
        self._uvicorn.should_exit = True
        self._stopped.wait()

    def server_close(self):
        self.socket.close()


def make_server(session, port, tries=21, host=None, token=None):
    """Bind on `host`, else CUPRUM_BIND, else 127.0.0.1. In a container (CUPRUM_BIND) the port is the published one: no other
    is tried. `token`: else CUPRUM_TOKEN, else a random one."""
    token = session_token(token)
    host = host or os.environ.get("CUPRUM_BIND") or "127.0.0.1"
    if os.environ.get("CUPRUM_BIND"):
        tries = 1
    for p in range(port, port + tries):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":                 # a port left in TIME_WAIT is free; on Windows the option would steal a busy one
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, p))
            sock.listen(128)
        except OSError:
            sock.close()
            continue
        return Server(session, sock, token)
    raise OSError(f"No free port between {port} and {port + tries - 1}")
