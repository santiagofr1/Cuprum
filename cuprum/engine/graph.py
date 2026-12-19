"""The plan of a run: the checks whose result is not kept yet, and the artifacts they wait for."""
from dataclasses import dataclass, field
from typing import Optional

from . import registry


@dataclass
class Task:
    id: tuple                           # ("check", check id) or ("artifact", name, argument)
    slow: bool
    key: Optional[str] = None           # None: its result is not kept
    waits: set = field(default_factory=set)     # ids of other tasks
    owner: str = ""                     # check it is shown as, and its time counted in: the first one that needs it


def plan(ctx, checks):
    """(tasks in an order that respects what each waits for, {check id: kept Result})."""
    tasks, kept = {}, {}

    def need(name, arg, owner):
        """Id of the task that makes an artifact, or None when it is kept."""
        tid = ("artifact", name, arg)
        if tid in tasks:
            return tid
        key = ctx.artifact_key(name, arg)
        if ctx.store.has(key):
            return None
        waits = {need(n, a, owner) for n, a in registry.ARTIFACTS[name].needs(ctx, arg)} - {None}
        tasks[tid] = Task(tid, True, key, waits, owner)
        return tid
    for c in checks:
        key = registry.check_key(c, ctx)
        result = ctx.store.get(key) if key else None
        if hasattr(result, "status"):
            kept[c.id] = result
            continue
        waits = {need(n, a, c.id) for n, a in registry.artifacts_of(c, ctx)} - {None}
        tasks["check", c.id] = Task(("check", c.id), c.cost == "slow", key, waits, c.id)
    return list(tasks.values()), kept
