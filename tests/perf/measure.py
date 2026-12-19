"""Time and memory of whole runs on the test boards, against tests/perf/budgets.json.

    .venv/bin/python tests/perf/measure.py            # measures and compares
    .venv/bin/python tests/perf/measure.py --write    # and makes what it measured the new budget

Budgets are seconds of the computer that wrote them. `speed()` times a fixed job there and here, and a slower computer gets more time in
proportion (a faster one does not get less). Run it with nothing else going on.

Memory is that of the Docker image, where CI measures: outside it kicad-cli can take 1.5 GB more, so there memory is shown and not compared."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
for folder in (REPO, HERE.parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

BUDGETS = HERE / "budgets.json"
BOARDS = ("Load", "flyback")
MODES = {"quick": ["--quick"], "full": ["--jobs", "2"], "unchanged": ["--jobs", "2"]}      # "unchanged" repeats the full run
LIMITS = {"quick": 5.0, "unchanged": 1.0}       # seconds, whatever the budget says (docs/ROADMAP.md)
OVER = 1.2                                      # this much over the budget is a failure
SLACK_S = 0.3                                   # below this a difference is noise
SLACK_MB = 150
IN_IMAGE = "CUPRUM_COMMIT" in os.environ        # set by the Dockerfile
SLOW_CHECK_S = 0.5                              # checks faster than this have no budget of their own
MARGIN = 1.15                                   # a new budget, over what was measured


def speed():
    """Seconds of a fixed job of the kind Cuprum does: python, numpy and a sparse solve in one thread."""
    code = ("import time, numpy as np, scipy.sparse as s, scipy.sparse.linalg as l\n"
            "def job():\n"
            "    t = time.perf_counter(); n = 250\n"
            "    d = s.diags([-np.ones(n - 1), 2 * np.ones(n), -np.ones(n - 1)], [-1, 0, 1])\n"
            "    l.splu((s.kronsum(d, d) + s.identity(n * n)).tocsc()).solve(np.ones(n * n))\n"
            "    sum(i * i for i in range(2_000_000)); np.sort(np.random.default_rng(1).random(3_000_000))\n"
            "    return time.perf_counter() - t\n"
            "print(min(job() for _ in range(3)))")
    one = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    return float(subprocess.run([sys.executable, "-c", code], env=one, capture_output=True, text=True, check=True).stdout)


def _tree(pid):
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        out.append(p)
        try:
            for t in os.listdir(f"/proc/{p}/task"):
                todo += [int(c) for c in Path(f"/proc/{p}/task/{t}/children").read_text().split()]
        except OSError:
            pass
    return out


def _memory_mb(pid):
    """Memory of a process and all its descendants, the shared part counted once."""
    total = 0
    for p in _tree(pid):
        try:
            total += next(int(x.split()[1]) for x in open(f"/proc/{p}/smaps_rollup", encoding="ascii") if x.startswith("Pss:"))
        except (OSError, StopIteration):
            pass
    return total / 1000


def run(folder, args):
    """{total_s, memory_mb, checks: {id: seconds}} of one `--run`."""
    from cuprum.project import find_project
    from cuprum.results import summary
    env = {k: v for k, v in os.environ.items() if k != "CUPRUM_JOBS"}
    t0 = time.monotonic()
    p = subprocess.Popen([sys.executable, "-m", "cuprum", str(folder), "--run", *args], cwd=REPO, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    peak, over = [0.0], threading.Event()

    def watch():
        while not over.wait(0.1):
            peak[0] = max(peak[0], _memory_mb(p.pid))
    watcher = threading.Thread(target=watch)
    watcher.start()
    err = p.communicate()[1].decode()
    total = time.monotonic() - t0
    over.set()
    watcher.join()
    if p.returncode not in (0, 1) or err.strip():
        raise RuntimeError(f"{folder.name} {args}: exit code {p.returncode}\n{err}")
    rows = summary(find_project(folder))["checks"]
    return {"total_s": round(total, 2), "memory_mb": round(peak[0]), "checks": {r["id"]: r["elapsed_s"] for r in rows if r["status"] != "notrun"}}


def measure(board, times=2):
    """{mode: the fastest of `times` runs}. Each quick and full run starts without anything kept."""
    from boards_common import copy_into
    from phase5_common import TOML5
    best = {}
    with tempfile.TemporaryDirectory() as tmp:
        folder = copy_into(Path(tmp), board, TOML5 if board == "Load" else None)
        for _ in range(times):
            for mode, args in MODES.items():
                if mode != "unchanged":
                    shutil.rmtree(folder / "cuprum-results", ignore_errors=True)
                got = run(folder, args)
                if mode not in best or got["total_s"] < best[mode]["total_s"]:
                    best[mode] = got
    return best


def problems(board, mode, got, budget, slower, memory=IN_IMAGE):
    """What went over, in words. `slower`: how many times slower than the computer of the budgets this one is (1 at least)."""
    out = []

    def check(what, value, allowed, unit):
        if value > allowed:
            out.append(f"{board} {mode}: {what} {value:g} {unit}, at most {allowed:.3g}")
    check("total", got["total_s"], max(budget["total_s"] * OVER, budget["total_s"] + SLACK_S) * slower, "s")
    if mode in LIMITS:
        check("total", got["total_s"], LIMITS[mode] * slower, "s")
    if memory:
        check("memory", got["memory_mb"], max(budget["memory_mb"] * OVER, budget["memory_mb"] + SLACK_MB), "MB")
    for i, seconds in got["checks"].items():
        check(i, seconds, max(budget["checks"].get(i, SLOW_CHECK_S) * OVER, SLOW_CHECK_S) * slower + SLACK_S, "s")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="make this the new budget")
    args = ap.parse_args()
    here = speed()
    results = {b: measure(b) for b in BOARDS}
    if args.write:
        old = json.loads(BUDGETS.read_text())["boards"]
        data = {"speed_s": round(here, 3), "boards": {b: {m: {
            "total_s": round(r["total_s"] * MARGIN, 2), "memory_mb": round(r["memory_mb"] * MARGIN) if IN_IMAGE else old[b][m]["memory_mb"],
            "checks": {i: round(s * MARGIN, 2) for i, s in r["checks"].items() if s >= SLOW_CHECK_S}} for m, r in modes.items()} for b, modes in results.items()}}
        BUDGETS.write_text(json.dumps(data, indent=1) + "\n")
    budgets = json.loads(BUDGETS.read_text())
    slower = max(1.0, here / budgets["speed_s"])
    print(f"this computer: {here:.2f} s, the one of the budgets: {budgets['speed_s']} s")
    bad = []
    for b, modes in results.items():
        for m, r in modes.items():
            print(f"{b:10}{m:11}{r['total_s']:7.2f} s  {r['memory_mb']:6} MB  (budget {budgets['boards'][b][m]['total_s']:.2f} s, {budgets['boards'][b][m]['memory_mb']} MB)")
            bad += problems(b, m, r, budgets["boards"][b][m], slower)
    print("\n".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
