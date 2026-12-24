"""Carries out a plan: the slow tasks in worker processes, the fast ones here, each as soon as what it waits for is done.

With one job, or one slow task, everything runs here in order. Cancelling terminates the workers, so a solver deep in compiled code
does not hold it up."""
import time
import traceback
from multiprocessing.connection import wait as wait_any

from ..checks import Finding, Result, filters
from ..checks.context import MISSING_TEXT, Cancelled
from ..corners import NOMINAL
from .limits import worker_count
from .pool import Pool


def run_check(check, ctx):
    return filters.apply(check, ctx, lambda: _run_check(check, ctx))


def _run_check(check, ctx):
    missing = ctx.missing(check.needs)
    if not missing:
        return check.run(ctx)
    if check.run_without is None:
        return Result("skipped", "; ".join(MISSING_TEXT[n][0] for n in missing))
    res = check.run_without(ctx)
    res.data["without_data"] = missing
    return res


def perform(task, contexts, checks):
    """Do one task; the Result of a check, None for an artifact. Raises Cancelled; any other error of a check is its result."""
    ctx = contexts[task.corner]
    if task.id[0] == "artifact":
        try:
            ctx.artifact(*task.id[1:3])
        except Cancelled:
            raise
        except Exception:               # the checks that use it run into it again, and say so
            pass
        return None
    check = checks[task.id[1]]
    ctx.reads = set()
    try:
        res = run_check(check, ctx)
    except Cancelled:
        raise
    except Exception as e:              # a failing check must not stop the run
        text = traceback.format_exc()
        return Result("fail", f"internal error: {e}", [Finding("error", f"internal error: {e}", {}, [], {"traceback": text})], [], {"traceback": text})
    # what it read without declaring is not in its key
    if task.key and not res.data.get("try_again") and ctx.reads <= set(check.inputs):
        ctx.store.put(task.key, res)
    return res


def execute(tasks, contexts, checks, on_start, on_done, jobs=None):
    """Runs the tasks of graph.plan. `contexts` is {corner: Context}, `checks` is {id: Check}; on_start(task) and on_done(task, Result or None, seconds) are called here.
    Raises Cancelled."""
    ctx = contexts[NOMINAL]
    slow = sum(t.slow for t in tasks)
    jobs = min(worker_count(ctx, jobs), slow)
    pool = Pool(jobs, contexts) if jobs > 1 else None
    if pool is None or not pool.ready:
        for t in tasks:
            ctx.stop()
            on_start(t)
            t0 = time.monotonic()
            on_done(t, perform(t, contexts, checks), time.monotonic() - t0)
        return
    try:
        _parallel(tasks, contexts, checks, on_start, on_done, pool)
    finally:
        pool.close()


def _parallel(tasks, contexts, checks, on_start, on_done, pool):
    ctx = contexts[NOMINAL]
    waiting, done = list(tasks), set()
    while waiting or pool.busy:
        ctx.stop()
        ready = [t for t in waiting if t.waits <= done]
        for t in [t for t in ready if t.slow][:pool.free]:
            on_start(t)
            pool.send(t)
            waiting.remove(t)
        held = any(t.slow for t in waiting)        # a rule takes a while: the workers get their tasks first
        quick = next((t for t in ready if not t.slow and not (t.local and held)), None)
        if quick:
            waiting.remove(quick)
            on_start(quick)
            t0 = time.monotonic()
            on_done(quick, perform(quick, contexts, checks), time.monotonic() - t0)
            done.add(quick.id)
        for worker in wait_any(pool.connections(), 0 if quick else 0.1):
            kind, *rest = pool.receive(worker)
            if kind == "progress":
                ctx.progress(rest[0])
            elif kind == "done":
                task, result, seconds = rest
                on_done(task, result, seconds)
                done.add(task.id)
