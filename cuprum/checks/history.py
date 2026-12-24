"""History: compares each check that ran with the newest earlier run in the results folder in which it ran (runs last)."""
from datetime import datetime

from ..results import PROBLEM, last_ran, read, with_ids
from . import Check, Finding, Result, register

RANK = {"pass": 0, "info": 0, "warn": 1, "fail": 2}
SELF = "history.changes"


def compare(rows, prev_rows):
    """(new, still, fixed): new and still are [(row, finding dict)] of this run, fixed those of the earlier one. One that was accepted is
    none of them."""
    of = lambda rs: {f["id"]: (r, f) for r in rs if r["id"] != SELF for f in with_ids(r["id"], r["findings"])}
    before, now = of(prev_rows), of(rows)
    was = {i for i, (_r, f) in before.items() if f["severity"] in PROBLEM}
    new, still = [], []
    for i, pair in now.items():
        if pair[1]["severity"] in PROBLEM:
            (still if i in was else new).append(pair)
    gone = lambda i: i not in now or now[i][1]["severity"] not in PROBLEM and "accepted" not in (now[i][1].get("data") or {})
    out = {r["id"]: f for r in rows if (f := (r.get("data") or {}).get("filter"))}
    return new, still, [before[i] for i in before if i in was and gone(i) and not _left_out(out.get(before[i][0]["id"]), before[i][1])]


def _left_out(filtered, finding):
    """Is a finding about something the filter of its check now leaves out? Then it was not fixed, only not looked at."""
    if not filtered or not filtered["excluded"]:
        return False
    if not filtered["covered"]:
        return True
    where, data = finding.get("where") or {}, finding.get("data") or {}
    nets = {where.get("net"), *(data.get("nets") or [])}
    refs = {*(where.get("refs") or []), *(data.get("components") or [])}
    if filtered["objects"] == "pins":
        return any(ref in refs and (where.get("net") in (net, None)) for ref, net in filtered["excluded"])
    return bool((nets if filtered["objects"] == "nets" else refs) & set(filtered["excluded"]))


def _changes(rows, prev_rows):
    old = {r["id"]: r["status"] for r in prev_rows}
    out = []
    for r in rows:
        a, b = old.get(r["id"]), r["status"]
        if a is None or r["id"] == SELF:
            continue
        change = "same" if a == b else "changed" if a in ("skipped",) or b == "skipped" else \
            "better" if RANK[b] < RANK[a] else "worse" if RANK[b] > RANK[a] else "same"
        out.append({"id": r["id"], "group": r["group"], "title": r["title"], "before": a, "after": b, "change": change})
    return out


def _history(ctx):
    rows = ctx.cache.get("rows", [])
    left_out = sum(r["status"] == "notrun" for r in rows)
    tail = f"; {left_out} check{'s' if left_out > 1 else ''} not run" if left_out else ""
    ran = [r for r in rows if r["status"] != "notrun" and r["id"] != SELF]
    found = last_ran(ctx.project, [r["id"] for r in ran], ctx.cache.get("run_id"))
    if not found:
        return Result("info", "no earlier run to compare with" + tail)
    runs = {run_id: {r["id"]: r for r in read(ctx.project, run_id, maps=False)["checks"]} for run_id in {i for i, _t in found.values()}}
    ran = [r for r in ran if r["id"] in found]          # a check that never ran before has nothing to compare with
    prev = [runs[found[r["id"]][0]][r["id"]] for r in ran]
    new, still, fixed = compare(ran, prev)
    for _r, f in new:
        f["new"] = True
    changes = _changes(ran, prev)
    stamp = max(runs)
    since = datetime.strptime(stamp[:15], "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M:%S") if len(runs) == 1 else "each check last ran"
    findings = [Finding("info", f"{c['group']} · {c['title']}: {c['before']} to {c['after']} ({c['change']})")
                for c in changes if c["change"] != "same"]
    data = {"previous": stamp, "new": len(new), "still": len(still), "fixed_count": len(fixed), "checks": changes,
            "fixed": [{"check": r["id"], "group": r["group"], "title": r["title"], "severity": f["severity"],
                       "message": f["message"], "where": f.get("where", {})} for r, f in fixed]}
    return Result("info", f"{len(new)} new problems, {len(fixed)} fixed, {len(still)} unchanged since {since}{tail}",
                  findings, [], data)


register(Check(SELF, "History", "Changes", [], _history))
