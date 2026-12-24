"""The plan of a run: the checks whose result is not kept yet, and the artifacts they wait for."""
from dataclasses import dataclass, field
from typing import Optional

from . import registry


@dataclass
class Task:
    id: tuple                           # ("check", check id, corner) or ("artifact", name, argument, corner)
    slow: bool
    key: Optional[str] = None           # None: its result is not kept
    waits: set = field(default_factory=set)     # ids of other tasks
    corner: str = ""                    # the context it works in
    owner: str = ""                     # check it is shown as, and its time counted in: the first one that needs it
    local: bool = False                 # done here, after the tasks for the workers were handed out


def plan(contexts, checks):
    """(tasks in an order that respects what each waits for, {(check id, corner): kept Result}). `contexts` is {corner: Context}, the nominal
    one first; a check goes through another corner only when what it reads is different there."""
    tasks, kept, by_key = {}, {}, {}

    def need(ctx, corner, name, arg, owner):
        """Id of the task that makes an artifact, or None when it is kept."""
        key = ctx.artifact_key(name, arg)
        if key in by_key or ctx.store.has(key):
            return by_key.get(key)
        waits = {need(ctx, corner, n, a, owner) for n, a in registry.ARTIFACTS[name].needs(ctx, arg)} - {None}
        tid = by_key[key] = ("artifact", name, arg, corner)
        tasks[tid] = Task(tid, True, key, waits, corner, owner)
        return tid
    nominal = {}
    for corner, ctx in contexts.items():
        for c in checks:
            if nominal and not c.corners:
                continue
            key = registry.check_key(c, ctx)
            if c.id in nominal and nominal[c.id] == key:
                continue
            result = ctx.store.get(key) if key else None
            if hasattr(result, "status"):
                kept[c.id, corner] = result
                continue
            waits = {need(ctx, corner, n, a, c.id) for n, a in registry.artifacts_of(c, ctx)} - {None}
            tid = ("check", c.id, corner)
            tasks[tid] = Task(tid, c.cost == "slow" and not c.local, key, waits, corner, c.id, c.local)
        nominal = nominal or {c.id: registry.check_key(c, ctx) for c in checks if c.corners} or {"": None}
    return list(tasks.values()), kept
