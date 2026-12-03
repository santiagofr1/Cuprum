"""History: compares this run with the newest earlier one in the results folder (runs last)."""
import collections
import json
import re
from datetime import datetime

from ..config import results_dir
from . import Check, Finding, Result, register

PROBLEM = ("error", "warning")
RANK = {"pass": 0, "info": 0, "warn": 1, "fail": 2}
SELF = "history.changes"


def finding_key(check_id, f):
    """Identity of a finding between runs: check, message without numbers, position rounded to 1 mm."""
    w = f.get("where") or {}
    pos = lambda v: round(v) if isinstance(v, (int, float)) else None
    return (check_id, re.sub(r"\d+(?:\.\d+)?", "#", f.get("message", "")), pos(w.get("x")), pos(w.get("y")))


def previous_results(project, run_id):
    folder = results_dir(project)
    stamps = sorted(p.stem for p in folder.glob("*.json") if p.stem != "latest" and p.stem < run_id) if folder.is_dir() else []
    for stamp in reversed(stamps):
        try:
            return stamp, json.loads((folder / f"{stamp}.json").read_text())
        except (OSError, ValueError):
            continue
    return None, None


def compare(rows, prev_rows):
    """(new, still, fixed, status changes): new/still are [(row, finding dict)], fixed are previous finding dicts."""
    before = collections.defaultdict(list)
    for r in prev_rows:
        if r["id"] != SELF:
            for f in r["findings"]:
                if f["severity"] in PROBLEM:
                    before[finding_key(r["id"], f)].append((r, f))
    new, still = [], []
    for r in rows:
        if r["id"] == SELF:
            continue
        for f in r["findings"]:
            if f["severity"] not in PROBLEM:
                continue
            k = finding_key(r["id"], f)
            (still if before.get(k) else new).append((r, f))
            if before.get(k):
                before[k].pop()
    fixed = [(r, f) for items in before.values() for r, f in items]
    return new, still, fixed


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
    stamp, prev = previous_results(ctx.project, ctx.cache.get("run_id", "9"))
    if prev is None:
        return Result("info", "no earlier run to compare with")
    new, still, fixed = compare(rows, prev["checks"])
    for _r, f in new:
        f["new"] = True
    changes = _changes(rows, prev["checks"])
    when = datetime.strptime(stamp, "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    findings = [Finding("info", f"{c['group']} · {c['title']}: {c['before']} to {c['after']} ({c['change']})")
                for c in changes if c["change"] != "same"]
    data = {"previous": stamp, "new": len(new), "still": len(still), "fixed_count": len(fixed), "checks": changes,
            "fixed": [{"check": r["id"], "group": r["group"], "title": r["title"], "severity": f["severity"],
                       "message": f["message"], "where": f.get("where", {})} for r, f in fixed]}
    return Result("info", f"{len(new)} new problems, {len(fixed)} fixed, {len(still)} unchanged since {when}", findings, [], data)


register(Check(SELF, "History", "Changes", [], _history))
