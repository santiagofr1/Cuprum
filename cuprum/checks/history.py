"""History: compares each check that ran with the newest earlier run in the results folder in which it ran (runs last)."""
import collections
import functools
import json
import re
from datetime import datetime
from pathlib import Path

from ..config import results_dir
from . import Check, Finding, Result, register

PROBLEM = ("error", "warning")
RANK = {"pass": 0, "info": 0, "warn": 1, "fail": 2}
SELF = "history.changes"


def finding_key(check_id, f):
    """Identity of a finding between runs. With a rule id: check, rule, nets and parts (the wording changes with the
    numbers, as in "major" / "significant"). Otherwise: check, message without numbers, position rounded to 1 mm."""
    w, data = f.get("where") or {}, f.get("data") or {}
    if data.get("rule_id"):
        nets = data.get("nets") or ([w["net"]] if w.get("net") else [])
        parts = data.get("components") or w.get("refs") or []
        if nets or parts:
            return (check_id, data["rule_id"], tuple(sorted(map(str, nets))), tuple(sorted(map(str, parts))))
    pos = lambda v: round(v) if isinstance(v, (int, float)) else None
    return (check_id, re.sub(r"\d+(?:\.\d+)?", "#", f.get("message", "")), pos(w.get("x")), pos(w.get("y")))


@functools.lru_cache(maxsize=2048)
def _ran_in(path, mtime_ns):
    """{check id: seconds it took when it was last worked out} of the checks that ran in one result file (cached: the files hold the maps and are big)."""
    return {r["id"]: r.get("took_s", r.get("elapsed_s")) for r in json.loads(Path(path).read_text())["checks"] if r["status"] != "notrun"}


def last_ran(project, ids, before=None):
    """{id: (stamp, path, elapsed_s)} of the newest result file (older than the run `before`) in which each check ran."""
    folder = results_dir(project)
    stamps = [p.stem for p in folder.glob("*.json") if p.stem != "latest" and (before is None or p.stem < before)]
    wanted, found = set(ids), {}
    for stamp in sorted(stamps, reverse=True):
        if not wanted:
            break
        path = folder / f"{stamp}.json"
        try:
            ran = _ran_in(str(path), path.stat().st_mtime_ns)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for i in wanted & ran.keys():
            found[i] = (stamp, path, ran[i])
        wanted -= ran.keys()
    return found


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
    left_out = sum(r["status"] == "notrun" for r in rows)
    tail = f"; {left_out} check{'s' if left_out > 1 else ''} not run" if left_out else ""
    ran = [r for r in rows if r["status"] != "notrun" and r["id"] != SELF]
    found = last_ran(ctx.project, [r["id"] for r in ran], ctx.cache.get("run_id"))
    if not found:
        return Result("info", "no earlier run to compare with" + tail)
    files = {path: json.loads(path.read_text())["checks"] for _stamp, path, _t in found.values()}
    ran = [r for r in ran if r["id"] in found]          # a check that never ran before has nothing to compare with
    prev = [next(p for p in files[found[r["id"]][1]] if p["id"] == r["id"]) for r in ran]
    new, still, fixed = compare(ran, prev)
    for _r, f in new:
        f["new"] = True
    changes = _changes(ran, prev)
    stamps = {stamp for stamp, _path, _t in found.values()}
    stamp = max(stamps)
    since = datetime.strptime(stamp[:15], "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M:%S") if len(stamps) == 1 else "each check last ran"
    findings = [Finding("info", f"{c['group']} · {c['title']}: {c['before']} to {c['after']} ({c['change']})")
                for c in changes if c["change"] != "same"]
    data = {"previous": stamp, "new": len(new), "still": len(still), "fixed_count": len(fixed), "checks": changes,
            "fixed": [{"check": r["id"], "group": r["group"], "title": r["title"], "severity": f["severity"],
                       "message": f["message"], "where": f.get("where", {})} for r, f in fixed]}
    return Result("info", f"{len(new)} new problems, {len(fixed)} fixed, {len(still)} unchanged since {since}{tail}",
                  findings, [], data)


register(Check(SELF, "History", "Changes", [], _history))
