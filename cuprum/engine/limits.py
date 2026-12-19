"""How many workers a run may start: never more than the cores, nor than the memory allows."""
import os

WORKER_GB = 1.6                         # kicad-cli takes 1.5 GB whatever the board
SOLVER_GB = 0.35                        # a worker with its libraries and the board
NODE_KB = 1.5                           # what a solve takes for each cell of copper
MAX_WORKERS = 8


def available_gb():
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(line.split()[1]) for line in f if line.startswith("MemAvailable")) / 1e6
    except (OSError, StopIteration, ValueError):
        try:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2e9
        except (AttributeError, ValueError, OSError):
            return 4.0


def _need_gb(board):
    """Memory of one worker while it solves a net that fills a fair share of the board (3 million cells at most, as in solvers/dc.py)."""
    x0, y0, x1, y1 = board.bbox
    cells = min((x1 - x0) * (y1 - y0) / 0.04, 3e6) * len(board.layers)
    return max(WORKER_GB, SOLVER_GB + 0.5 * cells * NODE_KB / 1e6)


def worker_count(ctx, jobs=None):
    """`jobs`, else CUPRUM_JOBS, else [run] jobs of the toml, else what the machine can take. The memory is `[run] memory_gb`, or 60 % of
    what is free."""
    run = ctx.raw.declared.run
    asked = jobs or int(os.environ.get("CUPRUM_JOBS") or 0) or run.get("jobs")
    if asked == 1:
        return 1
    memory = run.get("memory_gb") or 0.6 * available_gb()
    return max(1, min(asked or MAX_WORKERS, os.cpu_count() or 1, int(memory / _need_gb(ctx.raw.board) + 1e-6)))
