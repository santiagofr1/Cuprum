"""The results folder of a project: one folder per run, what is asked about them and how many are kept.

cuprum-results/
  latest                the id of the newest run
  <id>/summary.json     the run and one row per check: status, summary, times, number of findings, its maps and tables
  <id>/findings.json    every finding, with its check and its id
  <id>/maps/            <map>.png to look at, <map>.npz with the values (`values`, not a number outside the copper, and `bbox` in mm)
  <id>/report.html
Runs of version 0.1 are one <id>.json each: they are read, and count, like the others."""
import base64
import collections
import functools
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from .config import results_dir
from .files import write_atomic

RUN_ID = re.compile(r"\d{8}-\d{6}(-\d{3})?")
KEEP = 20                               # runs kept; [run] keep in cuprum.toml
REPORT = "report.html"
PROBLEM = ("error", "warning")
ABANDONED_S = 3600                      # a half-written run this old has nobody writing it


class NoResults(Exception):
    """There is no such run, or no such map in it."""


# ---------------------------------------------------------------- findings
def finding_key(check_id, f):
    """Identity of a finding between runs. With a rule id: check, rule, nets and parts (the wording changes with the
    numbers, as in "major" / "significant"). Otherwise: check, message without numbers, nets, parts, position rounded to 1 mm."""
    w, data = f.get("where") or {}, f.get("data") or {}
    nets = tuple(sorted(map(str, data.get("nets") or ([w["net"]] if w.get("net") else []))))
    parts = tuple(sorted(map(str, data.get("components") or w.get("refs") or [])))
    if data.get("rule_id") and (nets or parts):
        return (check_id, data["rule_id"], nets, parts)
    pos = lambda v: round(v) if isinstance(v, (int, float)) else None
    return (check_id, re.sub(r"\d+(?:\.\d+)?", "#", f.get("message", "")), nets, parts, pos(w.get("x")), pos(w.get("y")))


def with_ids(check_id, findings):
    """The same finding dicts with their "id": the hash of the key, plus -2, -3... for those that share it. One that has it keeps it."""
    seen = collections.Counter()
    for f in findings:
        if "id" not in f:
            name = hashlib.sha256(repr(finding_key(check_id, f)).encode()).hexdigest()[:10]
            seen[name] += 1
            f["id"] = name if seen[name] == 1 else f"{name}-{seen[name]}"
    return findings


def accept(row, accepted):
    """Turn the findings of `row` that an [[accept]] entry names by id into notes, and take them out of its status."""
    reasons = {str(a["id"]): str(a["reason"]) for a in accepted if a.get("id") and a.get("reason")}
    hit = [f for f in row["findings"] if f["id"] in reasons and f["severity"] in PROBLEM]
    if not hit:
        return
    explained = any(f["severity"] == ("error" if row["status"] == "fail" else "warning") for f in row["findings"])
    for f in hit:
        f["data"] = dict(f.get("data") or {}, accepted=reasons[f["id"]])
        f["severity"], f["message"] = "info", f"accepted ({reasons[f['id']]}): {f['message']}"
    row["summary"] += f" ({len(hit)} accepted)"
    cut = any(f["message"].startswith("... and ") for f in row["findings"])     # problems that are not in the list
    if row["status"] in ("fail", "warn") and explained and not cut:
        left = {f["severity"] for f in row["findings"]}
        row["status"] = row["status"] if "error" in left else "warn" if "warning" in left else "pass"


# ---------------------------------------------------------------- reading
def runs(project):
    """Ids of the runs kept, newest first."""
    folder = results_dir(project)
    if not folder.is_dir():
        return []
    found = {p.name for p in folder.iterdir() if RUN_ID.fullmatch(p.name) and (p / "summary.json").is_file()}
    return sorted(found | {p.stem for p in folder.glob("*.json") if RUN_ID.fullmatch(p.stem)}, reverse=True)


def run_folder(project, run_id):
    """Folder of a run. Raises NoResults when there is none ("latest" is the newest); for a run of version 0.1, which has no folder, the
    path does not exist."""
    if run_id == "latest":
        run_id = next(iter(runs(project)), "")
    folder = results_dir(project) / run_id
    if not RUN_ID.fullmatch(run_id) or not _summary_file(folder).is_file():
        raise NoResults(f"no run {run_id}" if run_id else "no results yet")
    return folder


def _summary_file(folder):
    new = folder / "summary.json"
    return new if new.is_file() else folder.parent / f"{folder.name}.json"


def summary(project, run_id="latest"):
    """The run and its rows, with the number of findings of each severity (`n_findings`) instead of the findings."""
    return _summary(run_folder(project, run_id))


def _summary(folder):
    data = json.loads(_summary_file(folder).read_text(encoding="utf-8"))
    for r in data["checks"]:
        if "n_findings" not in r:                       # version 0.1
            r["n_findings"] = _numbers(r.pop("findings", []))
            r["overlays"] = [{k: v for k, v in o.items() if k != "png_base64"} for o in r.get("overlays", [])]
    return data


def _numbers(findings):
    return dict(collections.Counter(f["severity"] for f in findings))


def findings(project, run_id="latest", offset=0, limit=None, **where):
    """{total, offset, findings}: those of one page that match `where` (check, group, severity, net, ref, new)."""
    folder = run_folder(project, run_id)
    if (folder / "findings.json").is_file():
        every = json.loads((folder / "findings.json").read_text(encoding="utf-8"))
    else:
        every = [dict(f, check=r["id"], group=r["group"]) for r in json.loads(_summary_file(folder).read_text())["checks"]
                 for f in with_ids(r["id"], r["findings"])]
    found = [f for f in every if all(_matches(f, k, v) for k, v in where.items() if v is not None)]
    return {"total": len(found), "offset": offset, "findings": found[offset:None if limit is None else offset + limit]}


def _matches(f, name, wanted):
    place, data = f.get("where") or {}, f.get("data") or {}
    if name == "net":
        return wanted == place.get("net") or wanted in (data.get("nets") or [])
    if name == "ref":
        return wanted in (place.get("refs") or []) or wanted in (data.get("components") or [])
    if name == "new":
        return bool(f.get("new")) == wanted
    return f.get(name) == wanted


def map_png(project, run_id, map_id, scale=None):
    """The picture of a map; `scale` = (lowest, highest) colours its values again over that range instead. A run that kept no
    values gives the picture it has."""
    folder = run_folder(project, run_id)
    data = json.loads(_summary_file(folder).read_text(encoding="utf-8"))
    for o in (o for r in data["checks"] for o in r.get("overlays", [])
              if o["id"] == map_id and ("file" in o or "png_base64" in o)):
        if "png_base64" in o:
            return base64.b64decode(o["png_base64"])
        values = folder / "maps" / f"{o['file']}.npz"
        if scale and o.get("colorbar") and values.is_file():
            return _recolored(values, scale, o["colorbar"]["stops"])
        return (folder / "maps" / f"{o['file']}.png").read_bytes()
    raise NoResults(f"no map {map_id} in run {folder.name}")


def _recolored(values, scale, stops):
    import numpy as np                      # not needed to only read results

    from .checks.maps import colorize, png_base64
    with np.load(values) as z:
        v = z["values"]
    return base64.b64decode(png_base64(colorize(v, np.isfinite(v), *scale, stops)))


def read(project, run_id="latest", maps=True):
    """The whole run in one dict: rows with their findings and, with `maps`, the pictures (`png_base64`)."""
    folder = run_folder(project, run_id)
    data = json.loads(_summary_file(folder).read_text(encoding="utf-8"))
    if (folder / "findings.json").is_file():
        of = collections.defaultdict(list)
        for f in json.loads((folder / "findings.json").read_text(encoding="utf-8")):
            of[f.pop("check")].append({k: v for k, v in f.items() if k != "group"})
        for r in data["checks"]:
            r.pop("n_findings")
            r["findings"] = of[r["id"]]
            for o in (o for o in r["overlays"] if maps and "file" in o):
                o["png_base64"] = base64.b64encode((folder / "maps" / f"{o.pop('file')}.png").read_bytes()).decode()
    return data


def latest(project):
    """The newest run as JSON bytes, or None."""
    try:
        return json.dumps(read(project), separators=(",", ":")).encode()
    except NoResults:
        return None


@functools.lru_cache(maxsize=2048)
def _ran_in(path, mtime_ns):
    """{check id: seconds it took when it was last worked out} of the checks that ran in one run."""
    return {r["id"]: r.get("took_s", r.get("elapsed_s")) for r in json.loads(Path(path).read_text())["checks"] if r["status"] != "notrun"}


def last_ran(project, ids, before=None):
    """{check id: (run id, seconds)} of the newest run (older than the run `before`) in which each check ran."""
    wanted, found = set(ids), {}
    for run_id in runs(project):
        if not wanted:
            break
        if before is not None and run_id >= before:
            continue
        path = _summary_file(results_dir(project) / run_id)
        try:
            ran = _ran_in(str(path), path.stat().st_mtime_ns)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for i in wanted & ran.keys():
            found[i] = (run_id, ran[i])
        wanted -= ran.keys()
    return found


# ---------------------------------------------------------------- writing
def write(project, data, values=None, report=None):
    """Save a run: `data` as read() gives it, `values` {map id: npz bytes}, `report` the HTML. Written aside and then renamed: there is the
    whole run or nothing."""
    home = results_dir(project)
    home.mkdir(parents=True, exist_ok=True)
    aside = Path(tempfile.mkdtemp(dir=home, prefix=".writing-"))
    try:
        rows, every, names = [], [], set()
        for r in data["checks"]:
            every += [{"check": r["id"], "group": r["group"], **f} for f in r["findings"]]
            maps = []
            for o in r["overlays"]:
                if "png_base64" not in o:               # a drawing (SVG): it stays in the summary
                    maps.append(o)
                    continue
                (aside / "maps").mkdir(exist_ok=True)
                name = stem = re.sub(r"[^A-Za-z0-9._-]+", "_", o["id"]).strip(".") or "map"
                n = 1
                while name.lower() in names:
                    n += 1
                    name = f"{stem}-{n}"
                names.add(name.lower())
                (aside / "maps" / f"{name}.png").write_bytes(base64.b64decode(o["png_base64"]))
                if o["id"] in (values or {}):
                    (aside / "maps" / f"{name}.npz").write_bytes(values[o["id"]])
                maps.append({k: v for k, v in o.items() if k != "png_base64"} | {"file": name})
            rows.append({k: v for k, v in r.items() if k != "findings"} | {"n_findings": _numbers(r["findings"]), "overlays": maps})
        write_atomic(aside / "findings.json", json.dumps(every, separators=(",", ":")))
        if report is not None:
            write_atomic(aside / REPORT, report)
        write_atomic(aside / "summary.json", json.dumps(dict(data, checks=rows), separators=(",", ":")))
        umask = os.umask(0)
        os.umask(umask)
        aside.chmod(0o777 & ~umask)                     # mkdtemp makes it private
        aside.rename(home / data["id"])
    except BaseException:
        shutil.rmtree(aside, ignore_errors=True)
        raise
    write_atomic(home / "latest", data["id"] + "\n")
    for old in ("latest.json", REPORT):                 # version 0.1 kept a copy of the newest run here
        (home / old).unlink(missing_ok=True)
    return home / data["id"]


def prune(project, keep, checks):
    """Delete all but the `keep` newest runs and those History will compare with: the last one in which each of `checks` ran."""
    home = results_dir(project)
    needed = {run_id for run_id, _t in last_ran(project, checks).values()}
    for run_id in runs(project)[keep:]:
        if run_id not in needed:
            shutil.rmtree(home / run_id, ignore_errors=True)
            (home / f"{run_id}.json").unlink(missing_ok=True)
    for aside in home.glob(".writing-*"):
        try:
            if aside.stat().st_mtime < time.time() - ABANDONED_S:
                shutil.rmtree(aside, ignore_errors=True)
        except OSError:
            pass
