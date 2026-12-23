"""Run on save: watches the board and the schematic sheets of a project and runs the checks again when their content changes.

It polls the files by path, so KiCad's saves (a temporary file renamed over the old one) and shared folders of a container need
nothing special. A change counts once the files have been still for `settle` seconds and their content is not what it was:
saving without changes runs nothing. There is never more than one run: what changes meanwhile is one more run, after it.
Nothing Cuprum writes (cuprum.toml, cuprum-results/) is watched. What is recomputed is up to the engine cache."""
import hashlib
import logging
import threading
import time

from .schematic import sheet_files

INTERVAL_S = 0.3
SETTLE_S = 1.0

log = logging.getLogger("cuprum.watch")


def watched(project):
    """The files whose change asks for a run."""
    return [project.pcb] if project.is_snapshot else [project.pcb, *sheet_files(project)]


def _signature(files):
    out = []
    for path in files:
        try:
            info = path.stat()
            out.append((str(path), info.st_mtime_ns, info.st_size, info.st_ino))
        except OSError:
            out.append((str(path), None, None, None))
    return tuple(out)


def _content(files):
    digest = hashlib.sha256()
    for path in files:
        try:
            data = path.read_bytes()
        except OSError:
            data = None
        digest.update(f"{path}\0{-1 if data is None else len(data)}\0".encode() + (data or b""))
    return digest.hexdigest()


class Watcher:
    """One thread that asks `session` for runs. `on_run(job)` is told of each it starts, `on_error(message)` of why one could
    not start; both are called from that thread. With `run_now` the first run does not wait for a change."""

    def __init__(self, session, mode="quick", selection=None, jobs=None, run_now=False, on_run=None, on_error=None,
                 interval=INTERVAL_S, settle=SETTLE_S):
        self.session, self.project = session, session.project
        self.mode, self.selection, self.jobs = mode, selection, jobs
        self.on_run, self.on_error = on_run, on_error
        self.interval, self.settle = interval, settle
        self.error = None                   # why the last run could not start
        self.pending = run_now              # a run is owed; one flag, so only the last change is queued
        self.files = watched(self.project)
        self._seen = _signature(self.files)
        self._hash = _content(self.files)   # of what the last run asked for saw
        self._changed = None                # when the files last changed, None once they have been looked at
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="cuprum-watch")

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join()

    def _loop(self):
        while True:
            try:
                self._look(time.monotonic())
                if self.pending and not self._stop.is_set():
                    self._run()
            except Exception:                       # the watch goes on whatever one look raises
                log.exception("watch")
            if self._stop.wait(self.interval):
                return

    def _look(self, now):
        seen = _signature(self.files)
        if seen != self._seen:
            self._changed = now
            self.files = watched(self.project)      # a saved schematic may name other sheets
            self._seen = _signature(self.files)
            return
        # without the board there is nothing to run: it is between the two halves of a save, or gone
        if self._changed is None or now - self._changed < self.settle or not self.project.pcb.exists():
            return
        self._changed = None
        found = _content(self.files)
        if found != self._hash:
            self._hash = found
            self.pending = True
            log.info("watch: change saved")

    def _run(self):
        from .session import Busy
        if self.session.project is not self.project:
            return
        try:
            job = self.session.run(self.selection, self.mode, self.jobs)
        except Busy:
            return                                  # asked again at the next look
        except Exception as e:
            self.pending, self.error = False, str(e)
            log.error("watch: could not run: %s", e)
            if self.on_error:
                self.on_error(self.error)
            return
        self.pending, self.error = False, None
        if self.on_run:
            self.on_run(job)
