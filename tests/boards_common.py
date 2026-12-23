"""The generated test boards (tests/boards), copied to a tmp folder and loaded."""
import json
import shutil
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BOARDS = Path(__file__).resolve().parent / "boards"


def copy_board(tmp_path, name, toml=None):
    """A tmp copy of tests/boards/<name> next to a copy of Libs, so `${KIPRJMOD}/../Libs` still resolves. `toml` replaces cuprum.toml."""
    return copy_into(tmp_path / "boards", name, toml)


def copy_into(root, name, toml=None):
    """The same, straight into `root`."""
    root.mkdir(parents=True, exist_ok=True)
    if not (root / "Libs").exists():
        shutil.copytree(BOARDS / "Libs", root / "Libs")
    folder = root / name
    shutil.copytree(BOARDS / name, folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum-results"))
    if toml is not None:
        (folder / "cuprum.toml").write_text(toml)
    return folder


def load_env(folder):
    """(project, RunInput, Context) of a board folder."""
    from cuprum.board import board_facts
    from cuprum.ingest import load_board
    from cuprum.infer import infer
    from cuprum.project import find_project
    from cuprum.runner import RunInput, make_context
    from cuprum.schematic import load_netlist
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(board)
    nl = load_netlist(project)
    inp = RunInput(board, facts, nl, infer(project, facts, nl))
    return project, inp, make_context(project, inp)


def run_check(ctx, cid):
    from cuprum.checks import all_checks
    check = next(c for c in all_checks() if c.id == cid)
    t = time.time()
    missing = ctx.missing(check.needs)
    if missing:
        res = check.run_without(ctx) if check.run_without else None
        if res is None:
            raise RuntimeError(f"{cid}: needs {missing}")
    else:
        res = check.run(ctx)
    print(f"\n{cid}: {res.status} in {time.time() - t:.2f}s - {res.summary}")
    return res


def saved(folder):
    """The newest run of the project in `folder`, with its findings and maps."""
    from cuprum.project import find_project
    from cuprum.results import read
    return read(find_project(folder))


def put_run(project, data, run_id="20260101-000000-000"):
    """Save `data`, results made by hand, as the run `run_id` of `project`; returns its folder."""
    from cuprum import results
    shutil.rmtree(results.results_dir(project) / run_id, ignore_errors=True)
    return results.write(project, json.loads(json.dumps(dict(data, id=run_id), default=float)))


def save_settings(session, body):
    """(merged values, []) or (None, errors): a save as the web form sends it."""
    from cuprum.session import Invalid
    body = dict(body)
    base = body.pop("base_revision", None)
    try:
        return session.update_settings(body, base).to_dict(), []
    except Invalid as e:
        return None, e.errors
