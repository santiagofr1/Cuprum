"""One run: plans it, has the engine carry it out and saves the results."""
import collections
import json
import threading
import time
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from . import __version__

from .board import board_facts
from .board_json import board_to_json
from .checks import GROUPS, Finding, Result, all_checks, selection
from .checks.context import MISSING_TEXT, Cancelled, Context, has_need
from .config import load_declared, merged, results_dir
from .corners import NOMINAL, WORST, combine, worst_case
from .model.settings import source_of
from .engine.executor import execute, perform
from .engine.graph import Task, plan
from .engine.registry import is_quick
from .engine.store import FOLDER, Store
from .infer import infer
from .ingest import load_board
from .results import KEEP, accept, last_ran, latest, prune, with_ids, write
from .schematic import load_netlist

STATUS_LABEL = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "info": "INFO", "skipped": "SKIP", "notrun": "NRUN"}
NOT_SELECTED = "Not selected"
NOT_QUICK = "Not part of the quick run"
NOTHING_SELECTED = "No checks selected"


@dataclass
class RunInput:
    """What a run needs from the loaded project (the BoardStore fills it)."""
    board: object
    facts: dict
    netlist: object
    inferred: object
    board_json: bytes = None        # cached board JSON of the viewer (the report embeds it)


def _default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"not serializable: {type(o)}")


_ids_lock = threading.Lock()
_last_id = ""


def new_run_id(folder):
    """Name of a run: "YYYYmmdd-HHMMSS-mmm" (milliseconds). It never repeats in this process, always sorts after the one given
    before, and skips the name of a run that is already in `folder`."""
    global _last_id
    with _ids_lock:
        moment = datetime.now()
        if _last_id:
            moment = max(moment, datetime.strptime(_last_id, "%Y%m%d-%H%M%S-%f") + timedelta(milliseconds=1))
        while True:
            candidate = moment.strftime("%Y%m%d-%H%M%S-") + f"{moment.microsecond // 1000:03d}"
            if candidate > _last_id and not any((Path(folder) / n).exists() for n in (candidate, f"{candidate}.json")):
                _last_id = candidate
                return candidate
            moment += timedelta(milliseconds=1)


def make_context(project, inp, progress=None, cancel=None, store=None, declared=None, rho_factor=1.0):
    declared = declared or load_declared(project)
    m = merged(project, inp.facts, inp.netlist, inp.inferred, declared)
    return Context(project, inp.board, inp.facts, inp.netlist, inp.inferred, declared, m, progress, cancel, store, rho_factor)


def worst_context(nominal, inp):
    """The Context of the worst case, or None when none is declared."""
    r = nominal.raw
    found = worst_case(r.declared, r.merged)
    return found and make_context(r.project, inp, nominal.progress_cb, nominal.cancel, nominal.store, *found)


def store_of(project, create=True):
    return Store(results_dir(project) / FOLDER, create)


def read_project(project, create=True):
    """RunInput of a project, using what earlier runs kept. create=False: look, without starting a results folder."""
    store = store_of(project, create)
    board = load_board(project.pcb, store)
    facts, netlist = board_facts(board), load_netlist(project, store)
    return RunInput(board, facts, netlist, infer(project, facts, netlist))


def check_plan(project, inp):
    """[{id, group, title, needs, missing: [{need, message, tab}], has_fallback, selectable, selected, last_elapsed_s}]
    for the Run tab."""
    declared = load_declared(project)
    nets = merged(project, inp.facts, inp.netlist, inp.inferred, declared)["nets"]
    checks = all_checks()
    chosen = selection(declared.checks, checks)
    times = last_ran(project, [c.id for c in checks if c.selectable])
    out = []
    for c in checks:
        miss = [{"need": n, "message": MISSING_TEXT[n][0], "tab": MISSING_TEXT[n][1]}
                for n in c.needs if not has_need(n, project, declared, nets, inp.netlist)]
        out.append({"id": c.id, "group": c.group, "title": c.title, "needs": c.needs, "missing": miss,
                    "has_fallback": c.run_without is not None, "selectable": c.selectable,
                    "selected": not c.selectable or c.id in chosen, "last_elapsed_s": times[c.id][1] if c.id in times else None})
    return out


def run_all(project, config: RunInput, on_event=None, cancel=None, selected=None, run_id=None, jobs=None, mode="full"):
    """Run the checks of `selected` (ids; None = the selection stored in the project's toml, all by default), the others
    get a 'notrun' row; mode "quick" leaves out those that take long. on_event(kind, data) gets 'progress', 'check' and 'done'. Returns
    the results dict, None when cancelled. `run_id` is the name of the run (see new_run_id), made here when not given. Raises ValueError
    when nothing is selected. What did not change since an earlier run is not worked out again (engine/)."""
    emit = on_event or (lambda kind, data: None)
    stamp = run_id or new_run_id(results_dir(project))
    t0 = time.time()
    owner = {"id": None}
    ctx = make_context(project, config, lambda msg: emit("progress", {"check": owner["id"], "message": msg}), cancel, store_of(project))
    contexts = {NOMINAL: ctx}
    worst = worst_context(ctx, config)
    if worst:
        contexts[WORST] = worst
    checks = all_checks()
    chosen = selection(ctx.raw.declared.checks if selected is None else selected, checks)
    if mode == "quick":
        chosen = [c.id for c in checks if c.id in chosen and is_quick(c)]
    if not chosen and any(c.selectable for c in checks):
        raise ValueError(NOTHING_SELECTED)
    emit("progress", {"phase": "start", "id": stamp,
                      "checks": [{"id": c.id, "group": c.group, "title": c.title} for c in checks]})
    rows, spent, values = {}, collections.Counter(), {}
    parts = collections.defaultdict(dict)       # check id -> {corner: Result, None until it is done}
    by_id = {c.id: c for c in checks}
    first_current = next((c.id for c in checks if c.group == "Current" and c.id in chosen), None)
    ctx.cases()

    def add(check, res, elapsed=0.0, kept=False, took=None):
        if check.id == first_current:
            sources = {c.name: source_of(c, "injections") for c in ctx.raw.declared.currents}
            res.findings += [Finding("info", f"Case '{name}' skipped: {why}", {}, [Context.prov(f"case '{name}'", sources[name])])
                             for name, why in ctx.skipped]
        row = {"id": check.id, "group": check.group, "title": check.title, "needs": check.needs, "status": res.status,
               "summary": res.summary, "elapsed_s": round(elapsed, 2), "took_s": round(elapsed, 2) if took is None else took, "kept": kept,
               "findings": with_ids(check.id, [asdict(f) for f in res.findings]),
               "overlays": [{k: v for k, v in o.items() if k != "npz"} for o in res.overlays], "data": res.data}
        accept(row, ctx.raw.declared.accepted)
        values.update({o["id"]: o["npz"] for o in res.overlays if "npz" in o})
        rows[check.id] = row
        emit("check", {k: row[k] for k in ("id", "group", "title", "status", "summary", "elapsed_s", "kept")} |
             {"findings": len(row["findings"]), "overlays": len(row["overlays"])})

    def on_start(task):
        owner["id"] = task.owner
        emit("progress", {"check": task.owner, "state": "running", "message": by_id[task.owner].title})

    def on_done(task, res, elapsed):
        spent[task.owner] += elapsed
        if res is not None:
            parts[task.owner][task.corner] = res
            if None not in parts[task.owner].values():
                add(by_id[task.owner], whole(task.owner), spent[task.owner])

    def whole(check_id):
        got = parts[check_id]
        marked = "proposed" if ctx.raw.declared.corners_proposed else "declared"
        return combine(got[NOMINAL], got[WORST], marked) if WORST in got else got[NOMINAL]
    try:
        tasks, kept = plan(contexts, [c for c in checks if c.id in chosen])
        for t in tasks:
            if t.id[0] == "check":
                parts[t.owner][t.corner] = None
        for (check_id, corner), res in kept.items():
            parts[check_id][corner] = res
        ready = {i for i, got in parts.items() if None not in got.values()}
        before = last_ran(project, ready)
        for c in checks:
            if c.selectable and c.id not in chosen:
                add(c, Result("notrun", NOT_SELECTED if mode == "full" or c.id not in selection(selected, checks) else NOT_QUICK))
            elif c.id in ready:
                add(c, whole(c.id), kept=True, took=before[c.id][1] if c.id in before else 0.0)
        execute(tasks, contexts, by_id, on_start, on_done, jobs)
        for c in checks:
            if not c.selectable:            # history: it compares the rows of this run
                ctx.cache["rows"], ctx.cache["run_id"] = [rows[x.id] for x in checks if x.id in rows], stamp
                task = Task(("check", c.id, NOMINAL), False, owner=c.id)
                on_start(task)
                on_done(task, perform(task, contexts, by_id), 0.0)
        ctx.stop()                          # cancelled during the last check: nothing is written
    except Cancelled:
        emit("done", {"id": stamp, "cancelled": True})
        return None
    out = [rows[c.id] for c in checks]
    counts = {s: sum(1 for r in out if r["status"] == s) for s in STATUS_LABEL}
    results = {"id": stamp, "version": __version__, "project": project.name, "started": datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
               "elapsed_s": round(time.time() - t0, 2), "mode": mode, "counts": counts, "checks": out}
    results = json.loads(json.dumps(results, default=_default))
    write(project, results, values, report_of(project, results, config, ctx.raw.merged))
    prune(project, ctx.raw.declared.run.get("keep", KEEP), [c.id for c in checks if c.selectable])
    ctx.store.prune()
    emit("done", {"id": stamp, "counts": counts, "elapsed_s": results["elapsed_s"]})
    return results


def report_of(project, results, inp, config):
    """The HTML of the report; None when it fails to build, which never fails the run."""
    from . import report
    try:
        board = json.loads(inp.board_json) if inp.board_json else board_to_json(project, inp.board)
        return report.build(project.name, results, board, config, store=store_of(project))
    except Exception:
        traceback.print_exc()


def format_line(row):
    return f"[{STATUS_LABEL[row['status']]}] {row['group']} · {row['title']} — {row['summary']}"


class RunState:
    """One run in a worker thread; events are kept so late SSE subscribers can replay them."""

    def __init__(self, store, selected=None, mode="full"):
        self.selected, self.mode = selected, mode
        self.id = new_run_id(results_dir(store.state.project))
        self.store = store
        self.events = []
        self.cond = threading.Condition()
        self.finished = False
        self.cancel = threading.Event()

    def emit(self, kind, data):
        with self.cond:
            self.events.append((kind, data))
            if kind == "done":
                self.finished = True
            self.cond.notify_all()

    def start(self):
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            self.store.reload_if_changed()
            st = self.store.state           # the run works on this one, whatever is reloaded or saved meanwhile

            def emit(kind, data):
                if kind == "done":          # results are on disk by now; cache them before announcing
                    st.results = self.store.state.results = latest(st.project)
                self.emit(kind, data)
            run_all(st.project, st.run_input(), emit, self.cancel, self.selected, self.id, mode=self.mode)
        except Exception as e:
            self.emit("done", {"id": self.id, "error": str(e)})
        finally:
            if not self.finished:
                self.emit("done", {"id": self.id})

    def stream(self, write):
        """Call write(kind, data) for every event until the run is done."""
        i = 0
        while True:
            with self.cond:
                while i >= len(self.events) and not self.finished:
                    self.cond.wait(15)
                    if i >= len(self.events) and not self.finished:
                        break
                batch, i = self.events[i:], len(self.events)
                end = self.finished and i >= len(self.events)
            for kind, data in batch:
                write(kind, data)
            if not batch:
                write("ping", {})
            if end:
                return
