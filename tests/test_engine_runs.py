"""Runs with worker processes."""
import math
import threading
import time

import pytest

from boards_common import copy_into, load_env
from cuprum.runner import run_all
from test_phase3 import TOML
from test_run_selection import comparable


@pytest.fixture
def project(tmp_path):
    return load_env(copy_into(tmp_path, "Load", TOML))


@pytest.fixture
def room_for_workers(monkeypatch):
    """A pool starts whatever memory the machine has free right now: the board is small, its workers are too."""
    from cuprum.engine import limits
    monkeypatch.setattr(limits, "available_gb", lambda: 100)


def same(a, b):
    """Equal, the numbers to 1 part in 1e9: a worker solves with one thread and the iterative solver rounds by the thread."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(same, a, b))
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def test_workers_give_the_same_results(project, tmp_path, room_for_workers):
    proj, inp, _ctx = project
    events = []
    parallel = run_all(proj, inp, lambda *e: events.append(e), jobs=4)
    other, inp2, _ = load_env(copy_into(tmp_path / "b", "Load", TOML))
    alone = run_all(other, inp2, jobs=1)
    for a, b in zip(parallel["checks"], alone["checks"]):
        if a["id"] not in ("history.changes", "integrity.drc"):              # KiCad does not always list its findings in one order
            assert same(comparable(a), comparable(b)), a["id"]
    done = [d["id"] for k, d in events if k == "check"]
    assert sorted(done) == sorted(r["id"] for r in parallel["checks"]) and done[-1] == "history.changes"
    assert events[-1][0] == "done" and any(d.get("message", "").startswith("Solving") for k, d in events if k == "progress")
    again = run_all(proj, inp)
    assert [r["took_s"] for r in again["checks"] if r["kept"]] == [r["took_s"] for r, k in zip(parallel["checks"], again["checks"]) if k["kept"]]
    assert again["elapsed_s"] < 1 and sum(not r["kept"] for r in again["checks"]) <= 2


def test_cancel_while_the_workers_solve(project, room_for_workers):
    """The solvers are compiled code: the workers are ended, not asked."""
    proj, inp, _ctx = project
    cancel, seen, out = threading.Event(), threading.Event(), []

    def note(kind, data):
        if "Solving" in data.get("message", "") or "DRC" in data.get("message", ""):
            seen.set()
    t = threading.Thread(target=lambda: out.append(run_all(proj, inp, note, cancel, jobs=4)))
    t.start()
    assert seen.wait(30)
    t0 = time.monotonic()
    cancel.set()
    t.join(10)
    assert not t.is_alive() and out == [None] and time.monotonic() - t0 < 2
    assert {p.name for p in (proj.dir / "cuprum-results").iterdir()} == {".cache"}
    import multiprocessing
    assert not multiprocessing.active_children()


def test_a_worker_that_dies_ends_the_run_with_an_error(project, monkeypatch, room_for_workers):
    from cuprum.engine import pool
    monkeypatch.setattr(pool, "work", exec)                                      # cannot run with a connection as its code
    proj, inp, _ctx = project
    with pytest.raises(RuntimeError, match="out of memory"):
        run_all(proj, inp, jobs=2)


def test_worker_count(project, monkeypatch):
    from cuprum.engine import limits
    _proj, _inp, ctx = project
    monkeypatch.delenv("CUPRUM_JOBS")
    monkeypatch.setattr(limits.os, "cpu_count", lambda: 12)
    for free, jobs, want in ((1, None, 1), (8, None, 3), (100, None, 8), (100, 10, 10), (100, 40, 12), (100, 1, 1)):
        monkeypatch.setattr(limits, "available_gb", lambda: free)
        assert limits.worker_count(ctx, jobs) == want, (free, jobs)
    ctx.raw.declared.run = {"jobs": 2, "memory_gb": 50}
    assert limits.worker_count(ctx) == 2
