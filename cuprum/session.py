"""Session: the one entry point of every client (command line, web server, later MCP and the KiCad plugin). No HTTP here.

A session holds one loaded project, a State replaced as a whole, and at most one active run (a Job). Three locks: `lock`
(loading and reloading the State), `toml_lock` (writes of cuprum.toml and the start of a run; never held while a run
works) and `report_lock` (the report is built from JSON only: it never waits for a run). A run works on the State and
the declared values it started with, so settings can be read and saved meanwhile.
"""
import base64
import gzip
import json
import logging
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple, Optional

from shapely.geometry import Point

from . import agents, bug_report, compare, datasheets, export, kicad, kipi, picker, power_tree, resistance, results, settings_patch, trust
from . import log as session_log
from .board import board_facts
from .board_json import board_to_json
from .checks import checks_of, selection
from .checks.mechanics import field_height
from .config import (dielectric_names, inferred_json, load_declared, merged, migrate_project, save_declared, toml_path,
                     toml_revision, what_if_run)
from .config_validate import Ctx, validate, validate_selection
from .files import write_atomic
from .infer import infer
from .ingest import load_board
from .ingest.snapshot import save as save_snapshot
from .model.settings import TREE, declared_from_dict
from .project import SNAPSHOT, Project, ProjectError, find_project
from .results import PROBLEM, REPORT, NoResults, results_dir, run_folder  # noqa: F401  (NoResults: part of the API)
from .runner import NOTHING_SELECTED, RunInput, check_plan, new_run_id, run_all, store_of
from .schematic import _stamp, load_netlist, parse_value
from .settings_patch import Refused  # noqa: F401  (part of the API)
from .watch import INTERVAL_S, SETTLE_S, Watcher, watched

MODES = ("full", "quick")
KEEPALIVE_S = 15
log = logging.getLogger("cuprum.session")
NO_WHAT_IF = "There is no what-if stackup: change a thickness in Setup, Stackup, and save it."
OF_WHAT_IF = "This run is of the what-if stackup, not of the board"
CONFLICT = "cuprum.toml changed outside this page. Reload it to see the changes; what you have not saved is lost."


class NoProject(Exception):
    """No project has been opened."""


class Busy(Exception):
    """A run is in progress: no other can start, nor the project be switched or its check selection changed."""


class Conflict(Exception):
    """cuprum.toml changed since the revision the client read."""


class Invalid(ValueError):
    """What the client sent does not pass validation; `errors` is [{path, message}]."""

    def __init__(self, errors):
        super().__init__("; ".join(f"{e['path']}: {e['message']}" if e["path"] else e["message"] for e in errors))
        self.errors = errors


@dataclass
class State:
    project: Any
    board: Any
    facts: dict
    json_bytes: bytes
    gzip_bytes: bytes
    mtime: float
    netlist: Any = None
    inferred: Any = None
    sch_stamp: Any = None
    results: Any = None                 # bytes of the last results JSON

    @classmethod
    def load(cls, project, cache=False):
        """`cache`: keep what was read in the results folder even when there is none yet."""
        mtime, started = project.pcb.stat().st_mtime, time.monotonic()
        session_log.private(project.dir)
        board = load_board(project.pcb, store_of(project, create=cache))
        raw = json.dumps(board_to_json(project, board), separators=(",", ":")).encode()
        st = cls(project, board, board_facts(board), raw, gzip.compress(raw, 5), mtime)
        st.reinfer()
        st.results = results.latest(project)
        log.info("read %s in %.2f s: %d layers, %d nets", project.pcb.name, time.monotonic() - started,
                 len(board.layer_names), len(board.nets))
        return st

    def reinfer(self):
        self.sch_stamp = _stamp(self.project)
        self.netlist = load_netlist(self.project, store_of(self.project, create=False))
        self.inferred = infer(self.project, self.facts, self.netlist)

    def run_input(self):
        return RunInput(self.board, self.facts, self.netlist, self.inferred, self.json_bytes)

    def ident(self):
        p = self.project
        return {"name": p.name, "dir": str(p.dir), "pro": str(p.pro or p.pcb)}

    def field_values(self):
        """{(table, name, key)} of the values of cuprum.toml that the person gave in a Cuprum_* symbol field."""
        given = {("parts", ref, key) for ref, part in self.inferred.parts.items()
                 for key in ("power_w", "heatsink", "theta_jb", "theta_jc", "t_max_c") if getattr(part, key).source == "field"}
        given |= {("parts", ref, "v_rated") for ref, part in self.inferred.parts.items()
                  if part.rated_volts.source == "field" and "Cuprum_Vmax" in part.fields}
        given |= {("parts", ref, "height_mm") for ref, c in self.netlist.components.items() if field_height(c.fields)[0] is not None}
        given |= {("links", ref, "ohms") for ref, c in self.netlist.components.items()
                  if parse_value(c.fields.get("Cuprum_R")) is not None}
        return given

    def point_in_net(self, x, y, layer, net):
        return self.board.copper(net, layer).buffer(1e-6).contains(Point(x, y))

    def validation_context(self):
        pads = {p["id"]: p["net"] for p in self.facts["pads"]}
        return Ctx(self.facts["nets"], self.facts["layers"], pads.get, self.point_in_net, {p["ref"] for p in self.facts["pads"]},
                   dielectric_names(self.facts), checks_of(self.project))


@dataclass(frozen=True)
class SettingsView:
    """The merged settings (every value with its provenance) and the file they were read from."""
    values: dict            # config.merged()
    path: str               # the file a save writes
    revision: str           # of the file that was read, "" when there is none: pass it back to change the settings

    def to_dict(self):
        return dict(self.values, toml_path=self.path, toml_revision=self.revision)


@dataclass(frozen=True)
class Plan:
    checks: list            # [{id, group, title, needs, missing, has_fallback, selectable, selected, quick, last_elapsed_s}]
    missing: list           # [{need, message, tab, checks: [ids]}] of the selected checks
    estimated_s: float      # sum of the times the selected checks took the last time they ran
    untimed: list           # selected checks that never ran, so are not in the sum


class Selection(NamedTuple):
    checks: Optional[list]      # what is stored; None when everything is selected
    previous_revision: str
    revision: str


class Job:
    """One run in a thread. Its events are kept, so a late subscriber sees them all."""

    def __init__(self, session, selected, mode="full", jobs=None, what_if=False):
        self.selected, self.mode, self.jobs, self.what_if = selected, mode, jobs, what_if
        self.project = session.project
        self.id = new_run_id(results_dir(self.project))
        self.result = None              # the results dict; None until it ends, and when cancelled
        self.error = None
        self.finished = False           # the "done" event was emitted
        self._session = session
        self._events = []
        self._cond = threading.Condition()
        self._cancel = threading.Event()
        self._ended = threading.Event()

    def start(self):
        threading.Thread(target=self._work, daemon=True).start()

    def _emit(self, kind, data):
        if kind == "check" and data["status"] != "notrun":
            log.info("check %s: %s in %.2f s%s", data["id"], data["status"], data["elapsed_s"], " (kept)" if data["kept"] else "")
        elif kind == "done":
            log.info("run %s ended%s", self.id, ": cancelled" if data.get("cancelled") else
                     f" with an error" if data.get("error") else f" in {data.get('elapsed_s')} s: {data.get('counts')}")
        with self._cond:
            self._events.append((kind, data))
            if kind == "done":
                self.finished = True
            self._cond.notify_all()

    def _work(self):
        try:
            self._session.reload_if_changed()
            st = self._session.state        # the run works on this one, whatever is reloaded or saved meanwhile

            def emit(kind, data):
                if kind == "done":          # results are on disk by now; cache them before announcing
                    st.results = self._session.state.results = results.latest(st.project)
                self._emit(kind, data)
            self.result = run_all(st.project, st.run_input(), emit, self._cancel, self.selected, self.id, self.jobs, self.mode,
                                  self.what_if)
        except Exception as e:
            self.error = e
            log.exception("run %s failed", self.id)
            self._emit("done", {"id": self.id, "error": str(e)})
        finally:
            if not self.finished:
                self._emit("done", {"id": self.id})
            self._ended.set()

    def since(self, i):
        """(events from the i-th on, whether "done" was emitted), without waiting."""
        with self._cond:
            return self._events[i:], self.finished

    def events(self, keepalive=KEEPALIVE_S) -> Iterator:
        """(kind, data) of every event from the first one until "done"; ("ping", {}) after `keepalive` seconds of silence."""
        i = 0
        while True:
            with self._cond:
                if i >= len(self._events) and not self.finished:
                    self._cond.wait(keepalive)
                batch, i = self._events[i:], len(self._events)
                end = self.finished
            yield from batch
            if end:
                return
            if not batch:
                yield "ping", {}

    def cancel(self):
        """Ask the run to stop. False when it already finished."""
        if self.finished:
            return False
        self._cancel.set()
        return True

    def wait(self, timeout=None):
        """The results dict once the run ended, None when it was cancelled. Raises what the run raised, or TimeoutError."""
        if not self._ended.wait(timeout):
            raise TimeoutError("the run has not finished")
        if self.error:
            raise self.error
        return self.result


class Results:
    """One run that was kept."""

    def __init__(self, project, run="latest"):
        self.project = project
        self.id = run_folder(project, run).name

    @property
    def folder(self):
        return results_dir(self.project) / self.id

    @property
    def report_path(self):
        return self.folder / REPORT

    def summary(self):
        return results.summary(self.project, self.id)

    def read(self, maps=True):
        return results.read(self.project, self.id, maps)

    def findings(self, filter=None, offset=0, limit=None):
        """{total, offset, findings}; `filter` may hold check, group, severity, net, ref and new."""
        return results.findings(self.project, self.id, offset, limit, **(filter or {}))

    def map_png(self, map_id, look=None):
        return results.map_png(self.project, self.id, map_id, look)

    def export(self, fmt):
        """The run as text in one of export.FORMATS."""
        return export.export(self.read(maps=False), fmt, self.project)

    def table(self, name):
        """One of export.TABLES as CSV text; raises export.NoTable."""
        return export.table(self.read(maps=False), name)


class Session:
    """Session() holds nothing until a project is opened; Session.open(path) starts with one."""

    def __init__(self):
        self.state = None
        self.job = None             # the current or last run
        self.watcher = None         # run on save, while it is on
        self.watch_lock = threading.Lock()
        self._project = None
        self.lock = threading.RLock()
        self.report_lock = threading.Lock()
        self.toml_lock = threading.Lock()
        self.kicad_lock = threading.Lock()      # one conversation with KiCad at a time
        self.kicad_client = None                # tests replace it (see kicad.connect)
        self.kicad_markers = []                 # ids of the DRC markers put in KiCad, to replace or remove them

    @classmethod
    def open(cls, path, load=True):
        """A session on a folder, .kicad_pro, .kicad_pcb or snapshot. load=False only finds the project; the board is
        read by load() or by the first call that needs it."""
        session = cls()
        session.open_project(path, load=load)
        return session

    # ---- the project ----
    project = property(lambda s: s.state.project if s.state else s._project)

    def _need_project(self):
        if self.project is None:
            raise NoProject("No project loaded")
        return self.project

    def _need_state(self):
        if self.state is None:
            self.load()
        return self.state

    def _running(self):
        return self.job is not None and not self.job.finished

    def _check_idle(self, what="opening another project"):
        if self._running():
            raise Busy(f"A run is in progress; wait for it to finish before {what}")

    def open_project(self, path, load=True, remember=False):
        """Make a project (a path or a Project) current and return it; `remember` puts it in the recent list.
        Raises ProjectError, Busy while a run is active, or what reading the board raises."""
        self._check_idle()
        try:
            project = path if isinstance(path, Project) else find_project(path)
        except ProjectError:
            session_log.private(os.path.abspath(path))     # the message names it
            raise
        session_log.private(project.dir)
        with self.lock:
            self._check_idle()
            try:
                self.state = State.load(project) if load else None
            except Exception:
                log.exception("could not read %s", project.pcb.name)
                raise
            self._project = project
        self.unwatch()              # run on save was asked for the project before
        if remember:
            picker.recent_add(project.name, project.pro or project.pcb, project.dir)
        return project

    def load(self, cache=False):
        """Read the board of the project, when it was opened without."""
        project = self._need_project()
        with self.lock:
            if self.state is None:
                self.state = State.load(project, cache)

    def reload_if_changed(self, wait=True):
        """Reload the board or re-infer when files changed. With wait=False it does nothing while the lock is busy."""
        if not self.lock.acquire(blocking=wait):
            return
        try:
            st = self.state
            if st is None:
                return
            if st.project.pcb.stat().st_mtime != st.mtime:
                self.state = State.load(st.project)
            elif _stamp(st.project) != st.sch_stamp:
                st.reinfer()
        finally:
            self.lock.release()

    def reload(self):
        self._need_state()
        self.reload_if_changed()

    def project_info(self):
        """{name, dir, pro} of the loaded project, None without one."""
        st = self.state
        return st.ident() if st else None

    def info(self):
        """{name, dir, pro, board: summary, missing: what the selected checks lack}."""
        st = self._need_state()
        x0, y0, x1, y1 = st.board.bbox
        board = {"width_mm": round(x1 - x0, 3), "height_mm": round(y1 - y0, 3), "layers": list(st.board.layer_names),
                 "nets": len([n for n in st.board.nets if n]), "footprints": len(st.board.footprints), "pads": len(st.facts["pads"])}
        return dict(st.ident(), board=board, missing=self.plan().missing)

    def board_json(self, compressed=False):
        """The board as the viewer draws it, JSON bytes (gzip with `compressed`)."""
        st = self._need_state()
        return st.gzip_bytes if compressed else st.json_bytes

    def board_payload(self):
        """{project, board} as bytes without parsing the cached board JSON again."""
        st = self._need_state()
        return b'{"project":' + json.dumps(st.ident()).encode() + b',"board":' + st.json_bytes + b"}"

    # ---- settings ----
    def settings(self):
        """Files that changed are read first, except during a run: then the merge comes from cached state."""
        self._need_state()
        self.reload_if_changed(wait=not self._running())
        return self._view(self.state)

    @staticmethod
    def _view(st):
        """The revision is taken before the merge: a file that changes meanwhile then reads as changed, never as unchanged."""
        migrate_project(st.project)
        revision = toml_revision(st.project)
        return SettingsView(merged(st.project, st.facts, st.netlist, st.inferred), str(toml_path(st.project)), revision)

    def inference(self):
        """Everything that was inferred, with provenance."""
        self._need_state()
        self.reload_if_changed(wait=not self._running())
        return inferred_json(self.state.inferred)

    def _editable(self, base_rev):
        if base_rev is not None and not isinstance(base_rev, str):
            raise Invalid([{"path": "base_revision", "message": "Must be a string"}])
        self._need_state()
        self.reload_if_changed(wait=not self._running())
        return self.state

    def _check_revision(self, base_rev):
        if base_rev is not None and toml_revision(self.project) != base_rev:
            raise Conflict(CONFLICT)

    def update_settings(self, body, base_rev=None):
        """Replace the declared values with `body` (the structure of the file). [run], [[accept]] and, when the body has
        no table of it, the power tree, [what_if], [insulation], [barriers], [filters], [measurements], [enclosure],
        [mounting] and [holes] are kept. Raises Invalid, or Conflict when the file is not at `base_rev`."""
        st = self._editable(base_rev)
        declared, errors = validate(body, st.validation_context())
        if errors:
            raise Invalid(errors)
        with self.toml_lock:
            self._check_revision(base_rev)
            old = load_declared(st.project)
            declared.checks, declared.accepted, declared.run = old.checks, old.accepted, old.run
            for key in (*TREE, "what_if", "insulation", "barriers", "filters", "measurements", "enclosure", "mounting", "holes"):
                if key not in body:
                    setattr(declared, key, getattr(old, key))
            save_declared(st.project, declared)
        return self._view(st)

    def preview_tree(self, body):
        """The power tree with the declared values of `body` (the structure of the file), without writing anything; the
        tables of the tree the body has none of are the saved ones. Raises Invalid."""
        st = self._need_state()
        declared, errors = validate(body, st.validation_context())
        if errors:
            raise Invalid(errors)
        old = load_declared(st.project)
        for key in ("currents", *TREE):              # the currents only for the names of the cases
            if key not in body:
                setattr(declared, key, getattr(old, key))
        return power_tree.build(declared, st.facts, st.netlist, st.inferred)

    def patch_settings(self, patch, base_rev=None, proposed=False):
        """Change only what `patch` names (see settings_patch.merge). With `proposed` the values are marked as proposed and
        nothing a person declared (in cuprum.toml or in a Cuprum_* symbol field) is changed or overridden: Refused names it
        and nothing is written. Raises Invalid and Conflict too."""
        st = self._editable(base_rev)
        with self.toml_lock:
            self._check_revision(base_rev)
            old = load_declared(st.project)
            before = old.to_dict()
            body, errors = settings_patch.merge(before, patch, proposed, st.field_values() if proposed else None)
            if not errors:
                ctx = st.validation_context()
                known = validate(before, ctx)[1]          # what was already wrong in the file is not the patch's fault
                errors = [e for e in validate(body, ctx)[1] if e not in known]
                errors += settings_patch.unknown_names(patch, ctx.net_names, ctx.refs | set(st.netlist.components))
            if errors:
                raise Invalid(errors)
            declared = declared_from_dict(body)
            declared.checks, declared.accepted, declared.run = old.checks, old.accepted, old.run
            save_declared(st.project, declared)
        return self._view(st)

    def accept(self, finding_id, reason, base_rev=None, run="latest"):
        """Accept a finding of a run with a reason: an [[accept]] in cuprum.toml, the rest of the file as it was.
        Returns the new revision. It counts from the next run on."""
        project = self._need_project()
        self._real(run)
        if not isinstance(reason, str) or not reason.strip():
            raise Invalid([{"path": "reason", "message": "A reason is needed"}])
        found = next((f for f in self.results(run).findings()["findings"] if f.get("id") == finding_id), None)
        if found is None:
            raise Invalid([{"path": "id", "message": f"No finding {finding_id} in that run"}])
        if found["severity"] not in PROBLEM and "accepted" not in (found.get("data") or {}):
            raise Invalid([{"path": "id", "message": f"Finding {finding_id} is a note: there is nothing to accept"}])
        with self.toml_lock:
            self._check_revision(base_rev)
            declared = load_declared(project)
            entry = {"id": finding_id, "reason": reason.strip()}
            same = [n for n, a in enumerate(declared.accepted) if str(a.get("id")) == finding_id]
            if same:
                declared.accepted[same[0]] = dict(declared.accepted[same[0]], **entry)
            else:
                declared.accepted.append(entry)
            save_declared(project, declared)
            return toml_revision(project)

    # ---- selection, plan and runs ----
    def select(self, only=None, skip=None):
        """Ids to run: `only` (or the stored selection) minus `skip`, both lists of comma separated group names (any case)
        or check ids. Raises ValueError on an unknown token or when nothing is left."""
        project = self._need_project()
        checks = [c for c in checks_of(project) if c.selectable]

        def ids(values):
            out = set()
            for token in (t.strip() for v in values or [] for t in v.split(",")):
                if not token:
                    continue
                match = [c.id for c in checks if token == c.id or token.lower() == c.group.lower()]
                if not match:
                    raise ValueError(f"unknown check or group '{token}'.\nGroups: {', '.join(dict.fromkeys(c.group for c in checks))}\n"
                                     f"Checks: {', '.join(c.id for c in checks)}")
                out.update(match)
            return out
        chosen = ids(only) if only is not None else set(selection(load_declared(project).checks, checks))
        chosen -= ids(skip)
        if not chosen:
            raise ValueError("no checks selected")
        return [c.id for c in checks if c.id in chosen]

    def set_selection(self, ids):
        """Save which checks to run (None = all), keeping every other declared value. Needs no board, so it never waits
        for one; raises Busy during a run and ValueError for unknown ids. It merges into the file it has just read, so an
        outside change is no conflict, but the client must know the file changed: hence both revisions."""
        project = self._need_project()
        found = checks_of(project)
        _ids, error = validate_selection({"checks": ids}, {c.id for c in found})
        if error:
            raise ValueError(error)
        with self.toml_lock:
            self._check_idle("changing the selection")
            every = selection(None, found)
            checks = None if ids is None or set(every) <= set(ids) else selection(ids, found)
            before = toml_revision(project)
            declared = load_declared(project)
            if checks != declared.checks:
                declared.checks = checks
                save_declared(project, declared)
            return Selection(checks, before, toml_revision(project))

    def plan(self, selection=None, mode="full"):
        """What a run would do, from cached state: it never waits for a run."""
        _check_mode(mode)
        self._need_state()
        self.reload_if_changed(wait=False)
        st = self.state
        checks = check_plan(st.project, st.run_input(), selection, mode)
        chosen = [c for c in checks if c["selected"] and not c["blocked"]]
        missing = {}
        for c in chosen:
            for m in c["missing"]:
                missing.setdefault(m["need"], dict(m, checks=[]))["checks"].append(c["id"])
        return Plan(checks, list(missing.values()), round(sum(c["last_elapsed_s"] or 0 for c in chosen), 2),
                    [c["id"] for c in chosen if c["selectable"] and c["last_elapsed_s"] is None])

    def run(self, selection=None, mode="full", jobs=None, what_if=False):
        """Start a run of `selection` (ids; None = the stored one) and return its Job. `what_if`: with the [what_if] stackup. Raises Busy while one is active
        and ValueError when nothing is selected."""
        _check_mode(mode)
        self._need_state()
        with self.toml_lock:
            if self._running():
                raise Busy("a run is already active")
            chosen = _selectable(load_declared(self.project).checks if selection is None else selection, self.project)
            if not chosen:
                raise ValueError(NOTHING_SELECTED)
            if what_if and not load_declared(self.project).what_if:
                raise ValueError(NO_WHAT_IF)
            self.job = Job(self, chosen, mode, jobs, what_if)
            log.info("run %s started: %s%s, %d checks", self.job.id, mode, " with the what-if" if what_if else "", len(chosen))
            self.job.start()
            return self.job

    def cancel_run(self, run_id):
        """Ask the run `run_id` to stop. True when asked, False when it already finished, None when it is not the current run."""
        job = self.job
        if job is None or job.id != run_id:
            return None
        return job.cancel()

    # ---- run on save ----
    def watch(self, mode="quick", selection=None, jobs=None, run_now=False, on_run=None, on_error=None,
              interval=INTERVAL_S, settle=SETTLE_S):
        """Run again whenever the board or a schematic sheet is saved with changes (see watch.Watcher), replacing a watch
        that is on. `selection` None = the stored one at the time of each run."""
        _check_mode(mode)
        self._need_project()
        with self.watch_lock:
            if self.watcher:
                self.watcher.stop()
            self.watcher = Watcher(self, mode, selection, jobs, run_now, on_run, on_error, interval, settle)
            self.watcher.start()
            return self.watcher

    def unwatch(self):
        with self.watch_lock:
            if self.watcher:
                self.watcher.stop()
                self.watcher = None

    def watch_status(self):
        """{enabled, mode, run_id, running, board, error, modified}. `run_id` is the last run of this project, started by
        anyone; `board` changes when the board was read again; `modified`: when a file a run reads was last written."""
        watcher, job, st = self.watcher, self.job, self.state
        if job is not None and job.project is not self.project:
            job = None
        error = watcher and watcher.error or (job and job.finished and job.error and str(job.error)) or None
        return {"enabled": watcher is not None, "mode": watcher.mode if watcher else "quick",
                "run_id": job.id if job else None, "running": bool(job and not job.finished),
                "what_if": bool(job and job.what_if),
                "board": str(st.mtime) if st else None, "error": error,
                "modified": _modified(self.project) if self.project else None}

    # ---- results ----
    def _real(self, run):
        """Refuse to take to the real board what a what-if run found."""
        if run != "latest" and results.is_what_if(self.results(run).folder):
            raise Invalid([{"path": "id", "message": OF_WHAT_IF}])

    def results(self, run="latest"):
        """A kept run; raises NoResults."""
        return Results(self._need_project(), run)

    def history(self):
        """The runs kept, newest first, without their checks."""
        project = self._need_project()
        return [{k: v for k, v in results.summary(project, i).items() if k != "checks"} for i in results.runs(project)]

    def latest_json(self):
        """The newest run as JSON bytes as this session last saw it, or None."""
        return self._need_state().results

    def compare(self, run_a, run_b):
        """What changed from run `run_a` to run `run_b`: {a, b, new, fixed, still, not_compared}, by finding id, of the
        errors and warnings. A check that did not run in both (not selected or skipped) is in `not_compared`."""
        a, b = self.results(run_a), self.results(run_b)
        added, still, fixed, _ran, left_out = compare.matched(*(x.read(maps=False)["checks"] for x in (a, b)))
        plain = lambda pairs: [dict(f, check=r["id"], group=r["group"]) for r, f in pairs]
        return {"a": a.id, "b": b.id, "new": plain(added), "fixed": plain(fixed), "still": plain(still),
                "not_compared": left_out}

    def comparison(self, before=None, after=None):
        """compare.runs() of two runs; by default `after` is the newest and `before` the one older than it."""
        kept = results.real_runs(self._need_project())
        b = self.results(after or "latest")
        if not before:
            before = next((i for i in kept if i < b.id), None)
            if before is None:
                raise NoResults(f"no run older than {b.id}: run the checks twice to compare")
        return compare.runs(self.results(before).read(maps=False), b.read(maps=False))

    def probe(self, run, x, y, layer):
        """{net, layer, values} at a point of a copper layer: the net of the board's copper there (None outside it) and
        the values the maps of the run have there. Raises NoResults and Invalid (no such layer)."""
        st = self._need_state()
        if layer not in st.board.layer_names:
            raise Invalid([{"path": "layer", "message": f"No copper layer {layer}"}])
        values = results.probe(st.project, self.results(run).id, x, y, layer)
        at = Point(x, y)
        net = next((n for n, g in st.board.copper_by_net(layer).items() if g.intersects(at)), None)
        return {"net": net, "layer": layer, "values": values}

    def report(self, looks=None, run="latest"):
        """The HTML report of a run, by default the last one: the file the run wrote, or built now when it is missing or stale. With
        `looks` {map id: look, see results.drawn_scale} it is built with those colour scales, and not kept."""
        from . import report
        with self.report_lock:
            st = self._need_state()
            folder = run_folder(st.project, run)            # on disk: a run that is ending may be ahead of st
            path = folder / REPORT
            if not looks and not report.stale(path, folder / "summary.json"):
                return path.read_text(encoding="utf-8")
            read = results.read(st.project, folder.name, looks=looks)
            declared = what_if_run(load_declared(st.project), read["what_if"]) if read.get("what_if") else None
            text = report.build(st.project.name, read, json.loads(st.json_bytes),
                                merged(st.project, st.facts, st.netlist, st.inferred, declared),
                                store=None if looks else store_of(st.project))
            if folder.is_dir() and not looks:
                write_atomic(path, text)
            return text

    def maps(self, run="latest"):
        """The maps of a run: [{id, check, title, layer, case, min, max, unit, label, colors: [[value, colour]]}]."""
        out = []
        for row in self.results(run).summary()["checks"]:
            for o in row.get("overlays", []):
                bar = o.get("colorbar") or {}
                entry = {"id": o["id"], "check": row["id"], "title": o.get("title") or row["title"]}
                entry.update({k: o[k] for k in ("layer", "case") if o.get(k)})
                if bar:
                    lo, hi = bar["min"], bar["max"]
                    entry.update(min=lo, max=hi, unit=bar.get("unit", ""), label=bar.get("label", ""),
                                 colors=[[round(lo + p * (hi - lo), 6), c] for p, c in bar.get("stops", [])])
                out.append(entry)
        return out

    def map_picture(self, map_id, run="latest"):
        """PNG bytes of a map drawn over the board; raises NoResults."""
        from . import report_static
        st = self._need_state()
        found = next((o for row in self.results(run).summary()["checks"] for o in row.get("overlays", [])
                      if o["id"] == map_id), None)
        if found is None:
            raise NoResults(f"no map {map_id} in that run")
        if found.get("kind") != "svg":
            png = self.results(run).map_png(map_id)
            found = dict(found, png_base64=base64.b64encode(png).decode())
        return report_static.map_picture(json.loads(st.json_bytes), found)

    # ---- user rules ----
    def rules(self):
        """The rule files of the project and whether the user trusts them: {folder, digest, trusted, problem, files:
        [{name, check, text}]}. `text` is what would run, with nothing hidden. Runs nothing."""
        project = self._need_project()
        bundle = trust.read(project.dir)
        found = bundle or trust.Bundle((), {})
        ids = {c.id for c in checks_of(project)}
        files = [{"name": trust.visible(n), "check": f"user.{n[:-3]}" if f"user.{n[:-3]}" in ids else None,
                  "text": trust.visible(found.files[n].decode("utf-8", "replace")) if n in found.files else ""}
                 for n in found.names]
        return {"folder": trust.FOLDER, "digest": bundle and bundle.digest, "trusted": trust.is_trusted(project.dir, bundle),
                "problem": found.problem, "files": files}

    def trust_rules(self, digest):
        """The user trusts the rule files that rules() showed with `digest`. Raises Conflict when they changed since,
        ValueError when they cannot be trusted."""
        project = self._need_project()
        try:
            trust.trust(project.dir, digest)
        except trust.Changed as e:
            raise Conflict(str(e)) from None
        return self.rules()

    def untrust_rules(self):
        trust.revoke(self._need_project().dir)
        return self.rules()

    # ---- KiCad ----
    def kicad_status(self):
        """{available, reason}: is the board of this project open in a KiCad that can be reached?"""
        project = self._need_project()
        try:
            with self.kicad_lock:
                kicad.connect(project.pcb, self.kicad_client)
        except kicad.KiCadError as e:
            return {"available": False, "reason": str(e)}
        return {"available": True, "reason": None}

    def show_in_kicad(self, finding_id, run="latest"):
        """Select the objects of a finding in KiCad and zoom to them: {selected}. Raises NoResults, Invalid (no such
        finding) and kicad.KiCadError."""
        found = next((f for f in self.results(run).findings()["findings"] if f.get("id") == finding_id), None)
        if found is None:
            raise Invalid([{"path": "id", "message": f"No finding {finding_id} in that run"}])
        layers = {layer.name: layer.std for layer in self._need_state().board.layers}
        with self.kicad_lock:
            editor, board = kicad.connect(self.project.pcb, self.kicad_client)
            return {"selected": kicad.show(editor, board, found, layers)}

    def mark_in_kicad(self, run="latest"):
        """Put the errors and warnings of a run in KiCad's DRC markers, replacing those put before: {added, without_place,
        left_out}. Raises NoResults, Invalid (a what-if run) and kicad.KiCadError."""
        self._real(run)
        findings = self.results(run).findings()["findings"]
        layers = {layer.name: layer.std for layer in self._need_state().board.layers}
        with self.kicad_lock:
            editor, board = kicad.connect(self.project.pcb, self.kicad_client)
            added = []
            try:
                return kicad.mark(editor, board, findings, layers, self.kicad_markers, added)
            finally:
                self.kicad_markers = added

    def clear_kicad_markers(self):
        """Remove the markers put by mark_in_kicad: {removed}. Raises kicad.KiCadError."""
        self._need_project()
        with self.kicad_lock:
            _editor, board = kicad.connect(self.project.pcb, self.kicad_client)
            removed = kicad.unmark(board, self.kicad_markers)
            self.kicad_markers = []
        return {"removed": removed}

    # ---- other actions ----
    def resistance(self, a, b, maps=True):
        """Point to point resistance between two ends: {net, a, b, ohms, maps}. Nothing is saved; no lock is held while
        it solves. Raises ValueError with a message for the user."""
        self._need_state()
        self.reload_if_changed(wait=False)
        st = self.state
        found = resistance.of_project(st.project, st.board, st.facts, st.netlist, st.inferred, a, b)
        return resistance.answer(*found, maps_too=maps)

    def snapshot(self, path):
        """Save what Cuprum reads from the project in one file, which opens without KiCad."""
        project = self._need_project()
        if not str(path).endswith(SNAPSHOT):
            raise ValueError(f"A snapshot file name ends in {SNAPSHOT}")
        save_snapshot(path, load_board(project.pcb), load_netlist(project))

    def bug_report(self, path, board=False):
        """Write the zip to attach to a bug report and return the names of what is in it. `board` adds the snapshot, which
        holds the design; it needs a project."""
        if board:
            self._need_project()
        return bug_report.write(path, self.project, self.snapshot if board else None)

    def list_board(self):
        """The nets with their pads, the parts and everything inferred (agents.list_project). Writes nothing."""
        return agents.list_project(self._need_project())

    def validate(self):
        """Is cuprum.toml right for this board (agents.validate_project). Writes nothing."""
        return agents.validate_project(self._need_project())

    def import_datasheets(self, folder=None):
        """Add to cuprum.toml the ratings of the datasheet extractions, marked as proposed (datasheets.import_datasheets)."""
        project = self._need_project()
        with self.toml_lock:
            return datasheets.import_datasheets(project, folder)

    def import_kipi(self, path):
        """Add to cuprum.toml the power tree of a KiPI setup, marked as proposed (kipi.import_setup)."""
        return kipi.import_setup(self._need_project(), path)


def _modified(project):
    """When the board, a sheet or cuprum.toml was last written."""
    times = []
    for path in (*watched(project), toml_path(project)):
        try:
            times.append(path.stat().st_mtime)
        except OSError:
            pass
    return max(times, default=None)


def _check_mode(mode):
    if mode not in MODES:
        raise ValueError("mode must be full or quick")


def _selectable(ids, project):
    """checks.selection, for where a parameter has its name."""
    return selection(ids, checks_of(project))
