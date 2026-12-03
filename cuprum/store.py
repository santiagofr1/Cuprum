"""The loaded project: one State object replaced as a whole, all pcbnew work under one lock."""
import gzip
import json
import threading
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import Point

from .board import board_facts, load_board
from .board_json import board_to_json
from .config import Ctx, inferred_json, merged, results_dir, save_toml, toml_path, validate
from .geometry import net_copper
from .infer import infer
from .project import find_project
from .runner import RunInput, RunState, check_plan, latest
from .schematic import _stamp, load_netlist


class Busy(Exception):
    """A run is in progress: the project cannot be switched."""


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

    def point_in_net(self, x, y, layer, net):
        key = (net, layer)
        if key not in self.copper:
            self.copper[key] = net_copper(self.board, net, self.board.GetLayerID(layer))
        return self.copper[key].buffer(1e-6).contains(Point(x, y))


class BoardStore:
    """Holds the current State (None until a project is opened)."""

    def __init__(self, project=None):
        self._initial = project
        self.state = None
        self.lock = threading.RLock()
        self.run = None

    # State fields under their old names
    project = property(lambda s: s.state and s.state.project)
    board = property(lambda s: s.state and s.state.board)
    facts = property(lambda s: s.state and s.state.facts)
    netlist = property(lambda s: s.state and s.state.netlist)
    inferred = property(lambda s: s.state and s.state.inferred)
    json_bytes = property(lambda s: s.state.json_bytes)
    gzip_bytes = property(lambda s: s.state.gzip_bytes)

    def _check_idle(self):
        if self.run and not self.run.finished:
            raise Busy("A run is in progress; wait for it to finish before opening another project")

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
        """Start a run in a worker thread; None when one is already active."""
        if self.run and not self.run.finished:
            return None
        self.run = RunState(self)
        self.run.start()
        return self.run

    def plan_json(self):
        """The check plan from cached state: never waits for a run and never touches pcbnew."""
        self.reload_if_changed(wait=False)
        st = self.state
        return check_plan(st.project, st.run_input())

    def report_html(self):
        """The report of the last run: the file written by the run, or built now when the file is missing."""
        from . import report
        with self.lock:
            st = self.state
            folder = results_dir(st.project)
            path = folder / report.REPORT_NAME
            if not path.exists() or path.stat().st_mtime < (folder / "latest.json").stat().st_mtime:
                results = json.loads(st.results)
                path = report.write(st.project, results, json.loads(st.json_bytes),
                                    merged(st.project, st.facts, st.netlist, st.inferred))
            return path.read_text(encoding="utf-8")

    # ---- configuration ----
    def config_json(self):
        self.reload_if_changed()
        with self.lock:
            return self._config(self.state)

    @staticmethod
    def _config(st):
        """merged() plus the path Save writes to (not part of the report, which may be shared)."""
        return dict(merged(st.project, st.facts, st.netlist, st.inferred), toml_path=str(toml_path(st.project)))

    def infer_json(self):
        self.reload_if_changed()
        with self.lock:
            return inferred_json(self.state.inferred)

    def put_config(self, raw):
        """Validate and save declared values. Returns (merged or None, errors)."""
        self.reload_if_changed()
        with self.lock:
            st = self.state
            pads = {p["id"]: p["net"] for p in st.facts["pads"]}
            ctx = Ctx(st.facts["nets"], st.facts["layers"], pads.get, st.point_in_net)
            declared, errors = validate(raw, ctx)
            if errors:
                return None, errors
            save_toml(toml_path(st.project), declared, st.project.name)
            return self._config(st), []
