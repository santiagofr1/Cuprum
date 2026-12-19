"""Runs every registered check in order, catching errors per check, and saves the results as JSON."""
import json
import threading
import time
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from . import __version__

from .board_json import board_to_json
from .checks import GROUPS, Finding, Result, all_checks, selection
from .checks.context import MISSING_TEXT, Cancelled, Context, has_need
from .checks.history import last_ran
from .config import load_declared, merged, results_dir
from .files import write_atomic

STATUS_LABEL = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "info": "INFO", "skipped": "SKIP", "notrun": "NRUN"}
NOT_SELECTED = "Not selected"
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
    before, and skips a name whose <id>.json already exists in `folder`."""
    global _last_id
    with _ids_lock:
        moment = datetime.now()
        if _last_id:
            moment = max(moment, datetime.strptime(_last_id, "%Y%m%d-%H%M%S-%f") + timedelta(milliseconds=1))
        while True:
            candidate = moment.strftime("%Y%m%d-%H%M%S-") + f"{moment.microsecond // 1000:03d}"
            if candidate > _last_id and not (Path(folder) / f"{candidate}.json").exists():
                _last_id = candidate
                return candidate
            moment += timedelta(milliseconds=1)


def make_context(project, inp, progress=None, cancel=None):
    declared = load_declared(project)
    m = merged(project, inp.facts, inp.netlist, inp.inferred, declared)
    ctx = Context(project, inp.board, inp.facts, inp.netlist, inp.inferred, declared, m, progress)
    if cancel is not None:
        ctx.cancel = cancel
    return ctx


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
                    "selected": not c.selectable or c.id in chosen, "last_elapsed_s": times[c.id][2] if c.id in times else None})
    return out


def _run_one(check, ctx):
    missing = ctx.missing(check.needs)
    if missing:
        if check.run_without is None:
            return Result("skipped", "; ".join(MISSING_TEXT[n][0] for n in missing))
        res = check.run_without(ctx)
        res.data["without_data"] = missing
        return res
    return check.run(ctx)


def run_all(project, config: RunInput, on_event=None, cancel=None, selected=None, run_id=None):
    """Run the checks of `selected` (ids; None = the selection stored in the project's toml, all by default), the others
    get a 'notrun' row. on_event(kind, data) gets 'progress', 'check' and 'done'. Returns the results dict.
    `run_id` is the name of the run (see new_run_id), made here when not given. Raises ValueError when nothing is selected."""
    emit = on_event or (lambda kind, data: None)
    stamp = run_id or new_run_id(results_dir(project))
    t0 = time.time()
    current = {"id": None}
    ctx = make_context(project, config, lambda msg: emit("progress", {"check": current["id"], "message": msg}), cancel)
    checks = all_checks()
    chosen = selection(ctx.declared.checks if selected is None else selected, checks)
    if not chosen and any(c.selectable for c in checks):
        raise ValueError(NOTHING_SELECTED)
    emit("progress", {"phase": "start", "id": stamp,
                      "checks": [{"id": c.id, "group": c.group, "title": c.title} for c in checks]})
    out = []
    noted = False
    ctx.cases()
    ctx.cache["rows"], ctx.cache["run_id"] = out, stamp      # the history check reads them
    for c in checks:
        if cancel is not None and cancel.is_set():
            emit("done", {"id": stamp, "cancelled": True})
            return None
        t = time.time()
        if c.selectable and c.id not in chosen:
            res = Result("notrun", NOT_SELECTED)
        else:
            current["id"] = c.id
            emit("progress", {"check": c.id, "state": "running", "message": c.title})
            try:
                res = _run_one(c, ctx)
                if c.group == "Current" and not noted:
                    noted = True
                    for name, why in ctx.skipped:
                        res.findings.append(Finding("info", f"Case '{name}' skipped: {why}", {}, [Context.prov(f"case '{name}'", "declared")]))
            except Cancelled:
                emit("done", {"id": stamp, "cancelled": True})
                return None
            except Exception as e:  # a failing check must not stop the run
                res = Result("fail", f"internal error: {e}",
                             [Finding("error", f"internal error: {e}", {}, [], {"traceback": traceback.format_exc()})],
                             [], {"traceback": traceback.format_exc()})
        row = {"id": c.id, "group": c.group, "title": c.title, "needs": c.needs, "status": res.status,
               "summary": res.summary, "elapsed_s": 0.0 if res.status == "notrun" else round(time.time() - t, 2),
               "findings": [asdict(f) for f in res.findings], "overlays": res.overlays, "data": res.data}
        out.append(row)
        emit("check", {k: row[k] for k in ("id", "group", "title", "status", "summary", "elapsed_s")} |
             {"findings": len(row["findings"]), "overlays": len(row["overlays"])})
    counts = {s: sum(1 for r in out if r["status"] == s) for s in STATUS_LABEL}
    results = {"id": stamp, "version": __version__, "project": project.name, "started": datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
               "elapsed_s": round(time.time() - t0, 2), "counts": counts, "checks": out}
    if cancel is not None and cancel.is_set():          # cancelled during the last check: nothing is written
        emit("done", {"id": stamp, "cancelled": True})
        return None
    save(project, results)
    write_report(project, results, config, ctx.merged)
    emit("done", {"id": stamp, "counts": counts, "elapsed_s": results["elapsed_s"]})
    return results


def write_report(project, results, inp, config):
    """report.html next to the results JSON; a report that fails to build never fails the run."""
    from . import report
    try:
        board = json.loads(inp.board_json) if inp.board_json else board_to_json(project, inp.board)
        report.write(project, json.loads(json.dumps(results, default=_default)), board, config)
    except Exception:
        traceback.print_exc()


def save(project, results):
    folder = results_dir(project)
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(results, default=_default, separators=(",", ":"))
    write_atomic(folder / f"{results['id']}.json", text)
    write_atomic(folder / "latest.json", text)


def latest(project):
    p = results_dir(project) / "latest.json"
    return p.read_bytes() if p.exists() else None


def format_line(row):
    return f"[{STATUS_LABEL[row['status']]}] {row['group']} · {row['title']} — {row['summary']}"


class RunState:
    """One run in a worker thread; events are kept so late SSE subscribers can replay them."""

    def __init__(self, store, selected=None):
        self.selected = selected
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
            with self.store.lock:  # a run works on one State: no reload meanwhile
                st = self.store.state
                if st.project.pcb.stat().st_mtime != st.mtime:
                    self.store.reload_if_changed()
                    st = self.store.state

                def emit(kind, data):
                    if kind == "done":  # results are on disk by now; cache them before announcing
                        st.results = latest(st.project)
                    self.emit(kind, data)
                run_all(st.project, st.run_input(), emit, self.cancel, self.selected, self.id)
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
