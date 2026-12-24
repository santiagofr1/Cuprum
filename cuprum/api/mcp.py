"""MCP server over stdio (`cuprum mcp`): the Session API as tools for an agent. Nothing here computes.

Answers are JSON text, short first and in pages on request: every list is cut at BUDGET characters and every string is
clipped, so no answer grows with the board. Values are given as [value, source]. Whatever is written is marked as
proposed, and what a person declared is never overwritten. Maps are only sent as pictures.

Only the protocol may reach stdout: while serving, the SDK points file descriptor 1 at stderr (workers and programs
started meanwhile inherit that) and serve() keeps it there afterwards, for what Python still had buffered."""
import functools
import inspect
import json
import os
import sys
from typing import Any, Dict, List, Literal, Optional

import anyio
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .. import roots
from ..project import ProjectError
from ..session import Busy, Conflict, NoProject, NoResults, Refused, Session
from ..version import version_line

BUDGET = 12000          # characters of the items of one page
MAX_LIMIT = 100
TEXT = 300              # characters of one string
ITEMS = 40              # entries of a list inside an item
POLL_S = 0.2
BEAT_S = 10             # progress is told at least this often
SEVERITY = {"error": 0, "warning": 1, "info": 2}
VALUE_KEYS = {"value", "source", "why"}

INSTRUCTIONS = """Cuprum checks a KiCad 10 board the way a bench test would.
Workflow: open_project, get_settings (what is missing and where each value comes from), propose_current for the pads of a
net, set_settings, run_checks, then get_findings, get_map and get_report for detail.
What you write is marked "proposed": used like a declared value, but not confirmed by the person. Never invent a current,
a voltage or a power: take it from the person or a datasheet, and tell them what you assumed."""


# ---------------------------------------------------------------- answers
def clip(x, text=TEXT, items=ITEMS):
    """`x` with long strings and lists cut, saying so."""
    if isinstance(x, str):
        return x if len(x) <= text else x[:text] + "..."
    if isinstance(x, dict):
        return {clip(k, text): clip(v, text, items) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        out = [clip(v, text, items) for v in x[:items]]
        return out + [f"... {len(x) - items} more"] if len(x) > items else out
    return x


def dumps(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False)


def page(rows, offset=0, limit=30, budget=BUDGET):
    """{total, offset, items, next_offset?}: the rows from `offset`, at most `limit` and at most `budget` characters."""
    offset, limit = max(0, offset), max(1, min(limit, MAX_LIMIT))
    out, used = [], 0
    for row in rows[offset:offset + limit]:
        row = clip(row)
        size = len(dumps(row))
        if out and used + size > budget:
            break
        out.append(row)
        used += size
    found = {"total": len(rows), "offset": offset, "items": out}
    if offset + len(out) < len(rows):
        found["next_offset"] = offset + len(out)
    return found


def compact(x, why=False):
    """Every {value, source, why} of `x` as [value, source], with `why` as [value, source, why]."""
    if isinstance(x, dict):
        if "value" in x and "source" in x and set(x) <= VALUE_KEYS:
            return [x["value"], x["source"]] + ([x.get("why", "")] if why else [])
        return {k: compact(v, why) for k, v in x.items()}
    if isinstance(x, list):
        return [compact(v, why) for v in x]
    return x


def has_source(x, source):
    if isinstance(x, dict):
        return x.get("source") == source or any(has_source(v, source) for v in x.values())
    return isinstance(x, list) and any(has_source(v, source) for v in x)


def guarded(fn):
    """What goes wrong reaches the agent as a message (the SDK keeps the text of other exceptions to itself)."""
    def fail(e):
        if isinstance(e, ToolError):
            raise e
        if isinstance(e, Refused):
            raise ToolError("Nothing was written. The person gave these values, only they may change them: "
                            + clip(", ".join(e.paths), 2000)) from None
        raise ToolError(clip(f"{e}" if isinstance(e, 
                             (ValueError, ProjectError, RuntimeError, OSError, Busy, Conflict, NoProject, NoResults))
                             else f"{type(e).__name__}: {e}", 2000)) from None

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def run(*args, **kw):
            try:
                return await fn(*args, **kw)
            except Exception as e:
                fail(e)
    else:
        @functools.wraps(fn)
        def run(*args, **kw):
            try:
                out = fn(*args, **kw)
                return dumps(out) if isinstance(out, dict) else out
            except Exception as e:
                fail(e)
    return run


# ---------------------------------------------------------------- settings
def _view(session):
    view = session.settings()
    return view, view.values


def _rows(values, section):
    """The rows of one section of the merged settings; each has a "name"."""
    if section == "nets":
        return [{k: v for k, v in n.items() if k != "proposed" and v is not None} for n in values["nets"]]
    if section == "currents":
        by_hand = []
        for c in values["currents"]:
            source = "proposed" if "injections" in c["proposed"] else "declared"
            by_hand.append({"name": c["name"], "net": c["net"], "scenario": c["scenario"], "source": source,
                            "injections": c["injections"], "fault_amps": c["fault_amps"]})
        return by_hand + [dict(c, origin="power tree") for c in values["tree"].get("cases", [])]
    if section == "parts":
        return [{"name": p["ref"], **{k: v for k, v in p.items() if k not in ("ref", "why_candidate", "soa") or v and k == "soa"}}
                for p in values["parts"]]
    if section == "heatsinks":
        return values["heatsinks"]
    if section == "insulation":
        declared = values["declared"]
        shared = declared.get("insulation")
        return ([{"name": "insulation", **shared}] if shared else []) + [
            {"name": name, **barrier} for name, barrier in declared.get("barriers", {}).items()]
    if section == "mechanics":
        declared = values["declared"]
        rows = [{"name": name, "table": "enclosure", **zone} for name, zone in declared.get("enclosure", {}).items()]
        if declared.get("mounting"):
            rows.append({"name": "mounting", "table": "mounting", **declared["mounting"]})
        rows += [{"name": h["ref"], "table": "hole", "head_mm": h["head_mm"]} for h in values["mounting_holes"]]
        return rows + [{"name": h["ref"], "table": "height", "side": h["side"], "height_mm": h["height_mm"]}
                       for h in values["heights"]]
    if section == "power_tree":
        declared, tree = values["declared"], values["tree"]
        rows = [{"name": name, "table": table, **entry} for table in ("sources", "regulators", "loads", "links")
                for name, entry in declared.get(table, {}).items()]
        rows += [{"name": r["ref"], "table": "inferred regulator",
                  **{k: r[k] for k in ("type", "vin_net", "vout_net", "sw_net", "vout")}} for r in values["regulators"]]
        rows += [{"name": n.get("name"), "table": "node", **{k: v for k, v in n.items() if k not in ("name", "why", "id")}}
                 for n in tree.get("nodes", [])]
        return rows + [{"name": "problem", "table": "problem", "message": p}
                       for p in list(tree.get("errors", [])) + list(tree.get("problems", []))]
    raise ToolError(f"Unknown section {section}")


# ---------------------------------------------------------------- the server
def build(session: Session) -> MCPServer:
    server = MCPServer("cuprum", version=version_line(), instructions=INSTRUCTIONS, log_level="WARNING")

    def tool(fn):
        return server.tool(structured_output=False)(guarded(fn))

    @tool
    def open_project(path: str):
        """Open a KiCad project (folder, .kicad_pro, .kicad_pcb or .cuprum snapshot). Returns a summary of the board,
        the data the checks still need and the last run."""
        session.open_project(roots.ensure_inside(path))
        return overview()

    def overview():
        info = session.info()
        plan = session.plan()
        view, values = _view(session)
        missing = [{"need": m["need"], "message": m["message"], "checks": m["checks"]} for m in plan.missing]
        counted = {"nets": len(values["nets"]), "current_cases": len(values["currents"]),
                   "power_tree_cases": len(values["tree"].get("cases", [])), "parts": len(values["parts"]),
                   "proposed_values": _count_source(values, "proposed"), "nets_without_v_max":
                   sum(1 for n in values["nets"] if n["v_max"]["value"] is None)}
        out = {"project": info["name"], "dir": info["dir"], "board": info["board"], "settings": counted,
               "missing": clip(missing), "toml": view.path, "revision": view.revision}
        untrusted = [c["id"] for c in plan.checks if c["blocked"]]
        if untrusted:
            out["rules_not_trusted"] = clip({"checks": untrusted, "note": "Rules of the project that do not run. Only the "
                                             "person can trust them (Rules in the web page, or cuprum trust): do not do it "
                                             "for them."})
        history = [r for r in session.history() if not r.get("what_if")]
        if history:
            out["last_run"] = {k: history[0].get(k) for k in ("id", "started", "mode", "counts")}
        return out

    @tool
    def get_settings(section: Literal["overview", "environment", "nets", "currents", "parts", "heatsinks", "power_tree", "insulation", "mechanics",
                                      "filters"] = "overview",
                     name: Optional[str] = None, source: Optional[Literal["declared", "field", "proposed", "inferred",
                                                                          "default", "missing"]] = None,
                     offset: int = 0, limit: int = 30):
        """The settings the checks use. Every value is [value, source]: declared (by the person, in cuprum.toml), field
        (by the person, in a Cuprum_* symbol field), proposed (by an agent, unconfirmed), inferred, default or missing.
        name: part of a net, ref or case name; when it leaves few rows each value also says why. source: only rows that
        have a value of that source. revision is for set_settings."""
        if section == "overview":
            return overview()
        view, values = _view(session)
        if section == "filters":        # every check that can be filtered, and how much of the board each one covers
            declared = values["declared"].get("filters", {})
            rows = [{"name": c["id"], "objects": c["objects"], "coverage": c["coverage"], **declared.get(c["id"], {})}
                    for c in session.plan().checks if c["objects"] or c["id"] in declared]
            rows = [r for r in rows if not name or name.lower() in r["name"].lower()]
            return clip({"rows": rows[offset:offset + limit], "total": len(rows), "revision": view.revision})
        if section == "environment":
            return clip(compact({"environment": values["environment"], "stackup": values["stackup"],
                                 "corners": values["corners"], "revision": view.revision}, True))
        rows = _rows(values, section)
        if name:
            rows = [r for r in rows if name.lower() in str(r.get("name", "")).lower() or name.lower() == str(r.get("net", "")).lower()]
        if source:
            rows = [r for r in rows if r.get("source") == source or has_source(r, source)]
        why = bool(name) and len(rows) <= 5
        return dict(page([compact(r, why) for r in rows], offset, limit), revision=view.revision)

    @tool
    def propose_current(net: str):
        """The pads of a net where current likely enters (dir 1) or leaves (dir -1), to write a case with set_settings.
        The amps are not proposed: take them from the person or a datasheet."""
        view, values = _view(session)
        row = next((n for n in values["nets"] if n["name"] == net), None)
        if row is None:
            close = [n["name"] for n in values["nets"] if net.lower() in n["name"].lower()]
            raise ToolError(f"No net '{net}' on this board" + (f". Like it: {', '.join(close[:20])}" if close else ""))
        cases = [r for r in _rows(values, "currents") if r.get("net") == net]
        out = {"net": net, "kind": compact(row["kind"]), "v_max": compact(row["v_max"]),
               "pads": values["pad_proposals"].get(net, []), "cases": compact(cases), "revision": view.revision}
        return clip(out)

    @tool
    def set_settings(patch: Dict[str, Any], base_revision: Optional[str] = None):
        """Write values to cuprum.toml, marked as proposed. Only what `patch` names changes; null removes what an agent
        wrote. A value the person declared (in the file or a symbol field) is refused and nothing is written. patch has
        the tables of cuprum.toml:
        {"environment": {"ambient_c": 40}, "nets": {"+12V": {"v_max": 12}}, "parts": {"U1": {"power_w": 1.5}},
         "currents": [{"name": "motor", "net": "+12V", "injections": [{"pad": "J1.1", "amps": 2}, {"pad": "Q1.2", "amps": -2}]}]}
        also heatsinks, corners, sources, regulators, loads, links, insulation, barriers, measurements, enclosure, mounting,
        holes, filters ({"emc.decoupling":
        {"include": ["field:Cuprum_Decouple"]}}: which nets or parts a check judges; see get_settings "filters"). Amps in a case add up to 0; a case is removed with
        {"name": ..., "remove": true}. base_revision (from get_settings): refuse if the file changed since."""
        view = session.patch_settings(patch, base_revision, proposed=True)
        tree = view.values["tree"]
        out = {"written": view.path, "revision": view.revision, "marked": "proposed"}
        if tree.get("errors"):
            out["power_tree_errors"] = clip(tree["errors"], items=10)
        return out

    @tool
    async def run_checks(ctx: Context, only: Optional[List[str]] = None, skip: Optional[List[str]] = None,
                         mode: Literal["full", "quick"] = "full"):
        """Run the checks and save the run; one line per check. only / skip: group names (Integrity, Current, Voltage,
        Thermal, ...) or check ids; without them, the stored selection. quick leaves out the slow ones. A full run can
        take minutes; cancelling the call stops it."""
        await anyio.to_thread.run_sync(functools.partial(session.load, cache=True))
        selected = await anyio.to_thread.run_sync(session.select, only, skip)
        job = session.run(selected, mode)
        try:
            await _follow(ctx, job)
        except BaseException:
            job.cancel()
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(_drain, job)
            raise
        results = await anyio.to_thread.run_sync(job.wait)
        if results is None:
            return dumps({"run": job.id, "cancelled": True})
        lines, not_run = [], []
        for r in results["checks"]:
            if r["status"] == "notrun":
                not_run.append(r["id"])
                continue
            n = sum(1 for f in r["findings"] if f["severity"] != "info")
            lines.append(f"{r['status'].upper()} {r['id']}: {clip(r['summary'], 160)}" + (f" [{n} findings]" if n else ""))
        out = {"run": results["id"], "counts": results["counts"], "elapsed_s": results["elapsed_s"], "checks": lines}
        if not_run:
            out["not_run"] = not_run
        return dumps(out)

    @tool
    def get_findings(check: Optional[str] = None, group: Optional[str] = None,
                     severity: Optional[Literal["error", "warning", "info"]] = None, net: Optional[str] = None,
                     ref: Optional[str] = None, new: Optional[bool] = None, run: str = "latest", offset: int = 0,
                     limit: int = 20):
        """Findings of a run, errors first. Filter by check id, group, severity, net, part ref, or new since the run
        before. inputs: the values a finding relied on and their source."""
        where = dict(check=check, group=group, severity=severity, net=net, ref=ref, new=new)
        found = session.results(run).findings(where)["findings"]
        found.sort(key=lambda f: SEVERITY.get(f["severity"], 3))
        return dict(page([_finding(f) for f in found], offset, limit), run=session.results(run).id)

    @tool
    def get_map(map_id: Optional[str] = None, run: str = "latest", offset: int = 0):
        """Without map_id: the maps of a run (temperature, current density, potential, ...). With it: its picture over
        the board and the values of its colours."""
        maps = session.maps(run)
        if map_id is None:
            return dict(page([{k: v for k, v in m.items() if k != "colors"} for m in maps], offset, MAX_LIMIT))
        picture = session.map_picture(map_id, run)
        about = next(m for m in maps if m["id"] == map_id)
        return [Image(data=picture, format="png"), dumps(clip(about))]

    @tool
    def get_report():
        """Path of the HTML report of the last run (open it in a browser)."""
        run = session.results()
        session.report()
        if not run.report_path.is_file():
            raise ToolError("This run was made by an older version and has no folder: run the checks again")
        return {"run": run.id, "report": str(run.report_path)}

    @tool
    def compare_runs(a: Optional[str] = None, b: str = "latest", include_still: bool = False, offset: int = 0, limit: int = 20):
        """What changed between two runs (default: the one before the last, and the last): new and fixed errors and
        warnings, and with include_still those that remain."""
        if a is None:
            history = [r for r in session.history() if not r.get("what_if")]
            if len(history) < 2:
                raise ToolError("There are not two runs to compare yet")
            a = history[1]["id"]
        found = session.compare(a, b)
        kinds = ("new", "fixed", "still") if include_still else ("new", "fixed")
        rows = [dict(change=k, **_finding(f)) for k in kinds for f in sorted(found[k], key=lambda f: SEVERITY.get(f["severity"], 3))]
        return dict(page(rows, offset, limit), a=found["a"], b=found["b"],
                    counts={k: len(found[k]) for k in ("new", "fixed", "still")}, not_compared=found["not_compared"])

    @tool
    def resistance(a: str, b: str):
        """Resistance of the copper between two ends of one net, each a pad REF.NUM or a point "x,y,layer" (mm)."""
        found = session.resistance(a, b, maps=False)
        return {"net": found["net"], "a": found["a"]["label"], "b": found["b"]["label"], "ohms": found["ohms"]}

    return server


def _count_source(x, source):
    if isinstance(x, dict):
        if x.get("source") == source:
            return 1
        return sum(_count_source(v, source) for k, v in x.items() if k not in ("declared", "tree"))
    return sum(_count_source(v, source) for v in x) if isinstance(x, list) else 0


def _finding(f):
    out = {k: f[k] for k in ("id", "severity", "check", "message", "new") if f.get(k) is not None}
    if f.get("where"):
        out["where"] = f["where"]
    if f.get("provenance"):
        out["inputs"] = [f"{p['what']} ({p['source']})" for p in f["provenance"][:6]]
    return out


async def _follow(ctx, job):
    """Tell the progress of `job` until it ends."""
    total, done, told, seen, message, quiet = len(job.selected) + 1, 0, 0.0, 0, "starting", 0.0
    while True:
        events, finished = job.since(seen)
        seen += len(events)
        for kind, data in events:
            if kind == "check" and data["status"] != "notrun":
                done, message = done + 1, f"{data['id']}: {data['status']}"
            elif kind == "progress" and data.get("message"):
                message = data["message"]
        if finished:
            return
        quiet += POLL_S
        if events or quiet >= BEAT_S:
            told, quiet = max(told + 0.001, min(done, total)), 0.0      # it has to grow every time
            await ctx.report_progress(told, max(total, told), clip(message, 120))
        await anyio.sleep(POLL_S)


def _drain(job):
    """Wait for a cancelled run to end, whatever it ends with."""
    try:
        job.wait()
    except Exception:
        pass


def serve(session: Session):
    """Serve on stdin and stdout until the client closes."""
    server = build(session)
    try:
        server.run("stdio")
    finally:
        job = session.job
        if job is not None:
            job.cancel()
        sys.stdout.flush()      # the SDK gave descriptor 1 back: what is still to be written is not protocol
        os.dup2(2, 1)
