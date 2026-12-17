"""The loaded project: one State object replaced as a whole, all pcbnew work under one lock."""
import gzip
import json
import threading
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import Point

from .board import board_facts, load_board
from .board_json import board_to_json
from .checks import selection
from .config import Ctx, inferred_json, load_declared, merged, results_dir, save_toml, toml_path, toml_revision, validate
from .geometry import net_copper
from .infer import infer
from .project import find_project
from .runner import NOTHING_SELECTED, RunInput, RunState, check_plan, latest
from .schematic import _stamp, load_netlist


class Busy(Exception):
    """A run is in progress: the project cannot be switched, nor its check selection changed."""


class Conflict(Exception):
    """cuprum.toml changed since the form read it."""


CONFLICT = ("cuprum.toml changed outside this page. Reload it to see the changes; what you have not saved is lost.")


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
    copper: dict = field(default_factory=dict)
    copper_lock: Any = field(default_factory=threading.Lock, repr=False)    # guards `copper` (two requests, one run)

    @classmethod
    def load(cls, project):
        mtime = project.pcb.stat().st_mtime
        board = load_board(project.pcb)
        raw = json.dumps(board_to_json(project, board), separators=(",", ":")).encode()
        st = cls(project, board, board_facts(project, board), raw, gzip.compress(raw, 5), mtime)
        st.reinfer()
        st.results = latest(project)
        return st

    def reinfer(self):
        self.sch_stamp = _stamp(self.project)
        self.netlist = load_netlist(self.project)
        self.inferred = infer(self.project, self.facts, self.netlist)

    def run_input(self):
        return RunInput(self.board, self.facts, self.netlist, self.inferred, self.json_bytes)

    def info(self):
        p = self.project
        return {"name": p.name, "dir": str(p.dir), "pro": str(p.pro or p.pcb)}

    def has_copper(self, net, layer):
        """Is the copper of (net, layer) already computed, so point_in_net needs no pcbnew?"""
        with self.copper_lock:
            return (net, layer) in self.copper

    def point_in_net(self, x, y, layer, net):
        """Needs pcbnew unless has_copper: the caller holds the store lock."""
        key = (net, layer)
        with self.copper_lock:
            shape = self.copper.get(key)
        if shape is None:
            shape = net_copper(self.board, net, self.board.GetLayerID(layer))
            with self.copper_lock:
                self.copper.setdefault(key, shape)
        return shape.buffer(1e-6).contains(Point(x, y))


class BoardStore:
    """Holds the current State (None until a project is opened)."""

    def __init__(self, project=None):
        self._initial = project
        self.state = None
        self.lock = threading.RLock()
        self.report_lock = threading.Lock()  # the report is built from JSON only: it never waits for a run
        self.toml_lock = threading.Lock()   # writes of the toml and the start of a run; never held while a run works
        self.run = None

    # State fields under their old names
    project = property(lambda s: s.state and s.state.project)
    board = property(lambda s: s.state and s.state.board)
    facts = property(lambda s: s.state and s.state.facts)
    netlist = property(lambda s: s.state and s.state.netlist)
    inferred = property(lambda s: s.state and s.state.inferred)
    json_bytes = property(lambda s: s.state.json_bytes)
    gzip_bytes = property(lambda s: s.state.gzip_bytes)

    def _running(self):
        return self.run is not None and not self.run.finished

    def _check_idle(self, what="opening another project"):
        if self._running():
            raise Busy(f"A run is in progress; wait for it to finish before {what}")

    def load(self):
        if self._initial is not None:
            self.open(self._initial)

    def open(self, project):
        """Load a Project and make it current. Raises Busy while a run is active."""
        self._check_idle()
        with self.lock:
            self._check_idle()
            self.state = State.load(project)

    def open_path(self, path):
        """Like the CLI: a folder, .kicad_pro or .kicad_pcb. Raises ProjectError, Busy or RuntimeError."""
        self._check_idle()
        project = find_project(path)
        self.open(project)
        return project

    def board_payload(self):
        """{project, board} as bytes without parsing the cached board JSON again."""
        st = self.state
        return b'{"project":' + json.dumps(st.info()).encode() + b',"board":' + st.json_bytes + b"}"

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

    # ---- runs ----
    def start_run(self):
        """Start a run of the stored selection in a worker thread; None when one is already active. Raises ValueError
        when nothing is selected."""
        with self.toml_lock:
            if self.run and not self.run.finished:
                return None
            selected = selection(load_declared(self.state.project).checks)
            if not selected:
                raise ValueError(NOTHING_SELECTED)
            self.run = RunState(self, selected)
            self.run.start()
            return self.run

    def cancel_run(self, run_id):
        """Ask the run `run_id` to stop. True when asked, False when it already finished, None when it is not the current run."""
        run = self.run
        if run is None or run.id != run_id:
            return None
        if run.finished:
            return False
        run.cancel.set()
        return True

    def plan_json(self):
        """The check plan from cached state: never waits for a run and never touches pcbnew."""
        self.reload_if_changed(wait=False)
        st = self.state
        return check_plan(st.project, st.run_input())

    def report_html(self):
        """The report of the last run: the file written by the run, or built now when it is missing or stale."""
        from . import report
        with self.report_lock:
            st = self.state
            folder = results_dir(st.project)
            path = folder / report.REPORT_NAME
            if report.stale(path, folder / "latest.json"):
                results = json.loads(latest(st.project) or st.results)     # the file: a run that is ending may be ahead of st
                path = report.write(st.project, results, json.loads(st.json_bytes),
                                    merged(st.project, st.facts, st.netlist, st.inferred))
            return path.read_text(encoding="utf-8")

    # ---- configuration ----
    def config_json(self):
        """The merged configuration. Files that changed are read first, except during a run: then it comes from cached state."""
        self.reload_if_changed(wait=not self._running())
        return self._config(self.state)

    @staticmethod
    def _config(st):
        """merged() plus the path Save writes to and the revision of the toml it read (not part of the report, which may be
        shared). The revision is taken first: a file that changes meanwhile then reads as changed, never as unchanged."""
        revision = toml_revision(st.project)
        return dict(merged(st.project, st.facts, st.netlist, st.inferred), toml_path=str(toml_path(st.project)),
                    toml_revision=revision)

    def infer_json(self):
        self.reload_if_changed(wait=not self._running())
        return inferred_json(self.state.inferred)

    def put_config(self, raw):
        """Validate and save declared values. Returns (merged or None, errors). `base_revision` (optional) is the
        toml_revision the form was read at: raises Conflict when the file is different now, writing nothing."""
        raw = dict(raw) if isinstance(raw, dict) else raw
        base = raw.pop("base_revision", None) if isinstance(raw, dict) else None
        if base is not None and not isinstance(base, str):
            return None, [{"path": "base_revision", "message": "Must be a string"}]
        self.reload_if_changed(wait=not self._running())
        st = self.state
        pads = {p["id"]: p["net"] for p in st.facts["pads"]}

        def point_in_net(x, y, layer, net):
            """Checks a free point; only copper that is not computed yet needs pcbnew, and so the lock a run holds."""
            if st.has_copper(net, layer):
                return st.point_in_net(x, y, layer, net)
            if not self.lock.acquire(blocking=not self._running()):
                raise Busy("A free point cannot be checked while a run is in progress; wait for it to finish or cancel it")
            try:
                return st.point_in_net(x, y, layer, net)
            finally:
                self.lock.release()
        ctx = Ctx(st.facts["nets"], st.facts["layers"], pads.get, point_in_net)
        declared, errors = validate(raw, ctx)
        if errors:
            return None, errors
        with self.toml_lock:
            if base is not None and toml_revision(st.project) != base:
                raise Conflict(CONFLICT)
            old = load_declared(st.project)                             # the form sends neither [run] nor [[accept]]
            declared.checks, declared.accepted = old.checks, old.accepted
            save_toml(toml_path(st.project), declared, st.project.name)
        return self._config(st), []

    def put_selection(self, ids):
        """Save which checks to run (validated ids; None = all), keeping every other declared value. Returns the stored
        list, None when it selects everything. Needs no board, so it never waits; raises Busy during a run."""
        return self.put_selection_revisions(ids)[0]

    def put_selection_revisions(self, ids):
        """put_selection returning (stored list, toml revision before, toml revision after). It merges into the file it has
        just read, so an outside change is no conflict, but the form must know the file changed (see the web)."""
        with self.toml_lock:
            self._check_idle("changing the selection")
            project = self.state.project
            every = selection(None)
            checks = None if ids is None or set(every) <= set(ids) else selection(ids)
            before = toml_revision(project)
            declared = load_declared(project)
            if checks != declared.checks:
                declared.checks = checks
                save_toml(toml_path(project), declared, project.name)
            return checks, before, toml_revision(project)
