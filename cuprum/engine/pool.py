"""Worker processes. Each one reads the board from the store and takes tasks, one at a time, through a pipe."""
import multiprocessing
import os
import signal
import time

from . import codec

SPAWN = multiprocessing.get_context("spawn")        # the server has threads: a fork would copy their locks
THREADS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
GRACE_S = 0.7                           # for a worker to stop the programs it started


def board_key(board):
    from . import keys
    return keys.fingerprint("board", keys.code_version(), board.content_hash)


class Pool:
    def __init__(self, size, contexts):
        from ..model.encode import pack
        ctx = next(iter(contexts.values()))
        key = board_key(ctx.raw.board)
        self.ready = ctx.store.has(key) or ctx.store.put(key, pack(ctx.raw.board))
        self._workers = {}                          # connection -> process
        self._idle, self._booting = [], set()       # connections without a task; of workers that have not said "ready"
        if not self.ready:
            return
        r = ctx.raw
        self._start = (str(ctx.store.folder), key, r.project, r.netlist, r.inferred,
                       {name: (c.raw.declared, c.raw.merged, c.rho_factor) for name, c in contexts.items()})
        before = {n: os.environ.get(n) for n in THREADS}
        os.environ.update(dict.fromkeys(THREADS, "1"))      # the workers are the parallelism
        try:
            for _ in range(size):
                here, there = SPAWN.Pipe()
                p = SPAWN.Process(target=work, args=(there,), daemon=True)
                p.start()
                there.close()
                self._workers[here] = p
                self._booting.add(here)
        finally:
            for n, v in before.items():
                if v is None:
                    os.environ.pop(n)
                else:
                    os.environ[n] = v

    @property
    def free(self):
        return len(self._idle)

    @property
    def busy(self):
        """Is any worker on a task?"""
        return len(self._idle) + len(self._booting) < len(self._workers)

    def connections(self):
        return [c for c in self._workers if c not in self._idle]

    def send(self, task):
        self._idle.pop(0).send(task)

    def receive(self, connection):
        """("progress", message), ("done", task, Result or None, seconds) or ("ready",)."""
        try:
            kind, *rest = connection.recv()
        except (EOFError, OSError):
            raise RuntimeError("a worker process ended by itself: the computer may be out of memory. Set a smaller `jobs` under [run] "
                               "in cuprum.toml") from None
        if kind == "ready":                         # sent now and not as an argument: a process that fails to start would never read it
            connection.send(self._start)
            self._booting.discard(connection)
            self._idle.append(connection)
        if kind == "done":
            self._idle.append(connection)
            task, data, seconds = rest
            return "done", task, codec.loads(data) if data else None, seconds
        return kind, *rest

    def close(self):
        for c, p in self._workers.items():
            if c not in self._idle:
                p.terminate()
            c.close()                   # an idle worker sees the end of its pipe and leaves
        until = time.monotonic() + GRACE_S
        for p in self._workers.values():
            p.join(max(0.0, until - time.monotonic()))
            if p.is_alive():
                p.kill()
                p.join()


def work(connection):
    """Body of a worker."""
    from ..board import board_facts
    from ..checks import all_checks
    from ..checks.context import Cancelled, Context
    from ..model.encode import unpack
    from .executor import perform
    from .store import Store
    signal.signal(signal.SIGINT, signal.SIG_IGN)            # Ctrl-C goes to the main process, which ends the workers

    def leave(*_):
        raise Cancelled()               # leaves through Context.run_process, which kills the program it waits for
    signal.signal(signal.SIGTERM, leave)
    try:
        connection.send(("ready",))
        folder, key, project, netlist, inferred, corners = connection.recv()
        store = Store(folder)
        board = unpack(*store.get(key))
        facts = board_facts(board)
        contexts = {name: Context(project, board, facts, netlist, inferred, declared, merged, lambda m: connection.send(("progress", m)),
                                  store=store, rho_factor=rho) for name, (declared, merged, rho) in corners.items()}
        checks = {c.id: c for c in all_checks()}
        while True:
            task = connection.recv()
            t0 = time.monotonic()
            result = perform(task, contexts, checks)
            contexts[task.corner].cache.clear()     # arrays of one case are no use to the next task, and memory is shared by all the workers
            connection.send(("done", task, codec.dumps(result) if result else None, time.monotonic() - t0))
    except (EOFError, OSError, Cancelled):
        pass
