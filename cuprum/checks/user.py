"""The checks of `cuprum_rules/*.py` of a project: one per file, `user.<name of the file>`, so none can be a built-in one.

This process never imports them. An untrusted file is only a row that says so. Of a trusted one, what the list needs (title,
filter, time limit) is read from its syntax tree, and it runs in a process of its own (rules_child.py) from the bytes that
were checked against the trust (trust.py): a rule that fails, hangs or crashes is an error of its row, and cancelling a run
kills it."""
import ast
import json
import math
import os
import pickle
import re
import site
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import rules, trust
from . import Check, Finding, Result, filters, worst_status

PREFIX, GROUP = "user.", "Rules"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")        # other .py files are helpers of the rules
TIMEOUT_S, MAX_TIMEOUT_S = 30, 600
MOST = 200                                          # findings of one rule that are kept
KEYS = ("API", "TITLE", "OBJECTS", "QUICK", "TIMEOUT_S")
PACKAGE_PARENT = str(Path(__file__).resolve().parents[2])
BOOT = "import json,sys; sys.path[:]=json.loads(sys.argv[1]); from cuprum.rules_child import main; main(sys.argv[2])"
NOT_TRUSTED = "not trusted"


def checks(project):
    """The checks of the rules of a project, as they are on disk now."""
    bundle = trust.read(project.dir)
    if bundle is None:
        return []
    names = [n[:-3] for n in bundle.names if NAME.fullmatch(n[:-3])]
    if not trust.is_trusted(project.dir, bundle):
        why = f"{NOT_TRUSTED} ({bundle.problem})" if bundle.problem else \
            f"{NOT_TRUSTED}. Read the files of {trust.FOLDER}/ and trust them: Rules in the web page, or cuprum trust"
        if bundle.problem and not names:
            names = [trust.FOLDER]
        return [Check(PREFIX + n, GROUP, f"{trust.FOLDER}/{n}.py", [], None, blocked=why) for n in names]
    sources = {n[:-3]: data.decode("utf-8") for n, data in bundle.files.items()}
    return [_check(project, n, sources, bundle.digest) for n in names]


def declared_in(source):
    """What a rule file says about itself, read without running it. Raises ValueError."""
    try:
        tree = ast.parse(source)
        found = {t.id: ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                 for t in node.targets if isinstance(t, ast.Name) and t.id in KEYS}
    except (SyntaxError, TypeError, RecursionError, MemoryError) as e:
        raise ValueError(f"{type(e).__name__}: {e}") from None
    if found.get("API") != rules.API_VERSION:
        raise ValueError(f"it must declare API = {rules.API_VERSION}, the rule API of this Cuprum")
    if found.get("OBJECTS") not in (None, "nets", "parts"):
        raise ValueError('OBJECTS must be "nets" or "parts"')
    limit = found.setdefault("TIMEOUT_S", TIMEOUT_S)
    if not isinstance(limit, (int, float)) or not 0 < limit <= MAX_TIMEOUT_S:
        raise ValueError(f"TIMEOUT_S must be a number of seconds up to {MAX_TIMEOUT_S}")
    return found


def _check(project, name, sources, digest):
    file = f"{trust.FOLDER}/{name}.py"
    try:
        about, broken = declared_in(sources[name]), None
    except ValueError as e:
        about, broken = {}, str(e)
    title = trust.visible(str(about.get("TITLE") or name))[:80].replace("\n", " ")
    objects = about.get("OBJECTS")
    scope = None
    if objects == "nets":
        scope = filters.nets(lambda ctx: list(ctx.raw.board.nets))
    elif objects == "parts":
        scope = filters.parts(lambda ctx: [fp.ref for fp in ctx.raw.board.footprints])

    def run(ctx):
        if broken:
            return _failed(file, broken)
        return _run(ctx, project, name, file, sources, objects, about["TIMEOUT_S"])
    return Check(PREFIX + name, GROUP, title, [], run, inputs=("board", "netlist", "settings.nets"),
                 cost="fast" if about.get("QUICK") is True else "slow", scope=scope, local=True, version=digest)


def _failed(file, why, text=None, keep=True):
    message = f"rule {file} failed: {why}"
    data = {} if keep else {"try_again": True}
    if text:
        data["traceback"] = text
    return Result("fail", message, [Finding("error", message, {}, [], {"traceback": text} if text else {})], [], data)


def _board(ctx, objects):
    """The public view of the board (rules.Board)."""
    model, netlist = ctx.board, ctx.netlist

    def net(name):
        found = ctx.net(name) or {}
        value = lambda key: (found.get(key) or {}).get("value")
        source = lambda key: (found.get(key) or {}).get("source", "missing")
        return rules.Net(name, value("kind"), source("kind"), value("v_max"), source("v_max"), value("v_min"), source("v_min"),
                         tuple(model.net_classes.get(name, ("Default",))))

    def part(fp):
        comp = netlist.components.get(fp.ref)
        pads = tuple(rules.Pad(p.ref, p.number, p.net, p.x, p.y, tuple(p.layers)) for p in fp.pads)
        return rules.Part(fp.ref, comp.value if comp else fp.value, fp.side, fp.x, fp.y, pads, dict(comp.fields) if comp else {})
    nets = [net(n) for n in model.nets]
    parts = [part(fp) for fp in model.footprints]
    return rules.Board(model, nets, parts,
                       {n.name for n in nets if ctx.judges_net(n.name)} if objects == "nets" else None,
                       {p.ref for p in parts if ctx.judges_part(p.ref)} if objects == "parts" else None)


def _environment():
    """Without what a rule has no use for: the token of the server, and where Python would look first."""
    env = {k: v for k, v in os.environ.items() if k not in ("CUPRUM_TOKEN", "PYTHONPATH", "PYTHONSTARTUP")}
    return dict(env, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")


def _search_path(project):
    """sys.path of this process for the rule, but nothing of the project: only the hashed bytes of it are imported. The
    Python installation stays, also when the project folder holds it (a snapshot in the home folder)."""
    folder = Path(project.dir).resolve()
    own = [Path(p).resolve() for p in (sys.prefix, sys.base_prefix, site.getusersitepackages())]

    def keep(entry):
        found = Path(entry).resolve()
        return found != folder and (not found.is_relative_to(folder) or any(found.is_relative_to(o) for o in own))
    path = [p for p in sys.path if os.path.isabs(p) and keep(p)]
    return path if PACKAGE_PARENT in path else [*path, PACKAGE_PARENT]


def _run(ctx, project, name, file, sources, objects, limit):
    ctx.progress(f"Running {file}")
    with tempfile.TemporaryDirectory(prefix="cuprum-rule-") as tmp:
        job, out = Path(tmp) / "job", Path(tmp) / "answer.json"
        job.write_bytes(pickle.dumps({"sources": sources, "name": name, "board": _board(ctx, objects), "out": str(out),
                                      "timeout": limit}))
        try:
            done = ctx.run_process([sys.executable, "-P", "-c", BOOT, json.dumps(_search_path(project)), str(job)], limit,
                                   cwd=tmp, env=_environment(), errors="replace")
        except subprocess.TimeoutExpired:
            return _failed(file, f"it did not answer within {limit:g} s and was stopped", keep=False)
        try:
            answer = json.loads(out.read_text(encoding="utf-8"))
            if "error" in answer:
                return _failed(file, answer["error"], answer.get("traceback"), keep=False)
            if "skipped" in answer:
                return Result("skipped", f"not evaluated: {answer['skipped']}")
            found = [_finding(ctx, file, f) for f in answer["findings"]]
        except (OSError, ValueError, KeyError, TypeError):
            return _failed(file, f"it ended without an answer (exit code {done.returncode})", done.stderr[-4000:], keep=False)
    if objects == "nets":
        found = [f for f in found if "net" not in f.where or ctx.judges_net(f.where["net"])]
    elif objects == "parts":
        found = [f for f in found if "refs" not in f.where or ctx.judges_part(*f.where["refs"])]
    found.sort(key=lambda f: ("error", "warning", "info").index(f.severity))
    counts = [(sum(f.severity == s for f in found), s) for s in ("error", "warning", "info")]
    summary = ", ".join(f"{n} {s}{'s' if n > 1 and s != 'info' else ''}" for n, s in counts if n) or "nothing found"
    status = worst_status(found)
    if len(found) > MOST:
        found = found[:MOST] + [Finding("info", f"... and {len(found) - MOST} more")]
    return Result(status, summary, found)


def _finding(ctx, file, f):
    where = {k: f[k] for k in ("net", "layer") if f[k] is not None}
    if f["ref"] is not None:
        where["refs"] = [f["ref"]]
    if f["x"] is not None and f["y"] is not None and math.isfinite(f["x"]) and math.isfinite(f["y"]):
        where.update(x=round(f["x"], 4), y=round(f["y"], 4))
    used = [ctx.prov(f"rule {file}", "declared")]
    net = f["net"] is not None and ctx.net(f["net"])
    if net:                             # what a rule may have judged the net by, and where that came from
        used += [ctx.prov(f"{key} of {f['net']}: {net[key]['value']}", net[key]["source"]) for key in ("kind", "v_max")
                 if net.get(key) and net[key]["value"] is not None]
    return Finding(f["severity"], f["message"], where, used)
