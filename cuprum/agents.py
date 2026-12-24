"""What an agent (or a script) needs to fill a cuprum.toml: what is on the board (`cuprum list`) and whether the file is
right (`cuprum validate`). Nothing is written, not even the migration of an older file, and no results folder is made."""
import tomllib

from pydantic import TypeAdapter, ValidationError
from shapely.geometry import Point

from . import config, power_tree
from .board import board_facts
from .checks import all_checks, checks_of, selection
from .checks.context import MISSING_TEXT, has_need
from .config_validate import Ctx, validate
from .infer import infer
from .ingest import load_board
from .model import settings_file
from .model.settings import SCHEMA, Accept, RunSettings, declared_from_dict
from .schematic import load_netlist


def read_board(project):
    """(board, facts, netlist, inferred) of a project, without writing anything."""
    board = load_board(project.pcb)
    facts, netlist = board_facts(board), load_netlist(project)
    return board, facts, netlist, infer(project, facts, netlist)


def list_project(project) -> dict:
    """The nets with their pads, the parts, the layers and everything inferred, each value with its source and why."""
    _board, facts, netlist, inf = read_board(project)
    functions = {f"{n.ref}.{n.pin}": n.pinfunction for nodes in netlist.nets.values() for n in nodes}
    pads = {}
    for p in facts["pads"]:
        found = pads.setdefault(p["net"], {})
        found[p["id"]] = {"pad": p["id"], "function": functions.get(p["id"], "")}      # a part may repeat a pad number
    known = config.inferred_json(inf)
    for ref, part in known["parts"].items():
        comp = netlist.components.get(ref)
        part["datasheet"] = comp.datasheet if comp else ""
        part["fields"] = {k: v for k, v in comp.fields.items() if v} if comp else {}
    return {"project": project.name, "toml": config.toml_path(project).name, "schematic": bool(netlist.components),
            "layers": facts["layers"],
            "nets": {n: known["nets"].get(n, {}) | {"pads": list(pads.get(n, {}).values())} for n in facts["nets"] if n},
            **{k: known[k] for k in ("parts", "regulators", "fuses", "environment", "stackup")}}


def _file_errors(data, ctx, refs) -> list:
    """[{path, message}] of a parsed file: what a save from the web refuses, and what only a hand can get wrong."""
    body = {k: v for k, v in data.items() if k not in ("schema", "accept", "run")}
    _declared, errors = validate(body, ctx)
    err = lambda path, msg: errors.append({"path": path, "message": msg})
    version = data.get("schema", 0)
    if type(version) is not int or version < 0:
        err("schema", f"Must be a whole number from 0 to {SCHEMA}")
    for key in ("nets", "parts", "links"):
        tables = data.get(key)
        if not isinstance(tables, dict):
            continue
        for name, table in tables.items():
            if key == "nets" and name not in ctx.net_names:
                err(f'nets."{name}"', f"Net '{name}' does not exist on the board")
            elif key != "nets" and name not in refs and not (key == "links" and isinstance(table, dict) and table.get("enabled") is False):
                err(f"{key}.{name}", f"Part {name} does not exist on the board")
    _run_errors(data.get("run", {}), err, ctx.checks)
    _accept_errors(data.get("accept", []), err)
    return list({(e["path"], e["message"]): e for e in errors}.values())


def _run_errors(run, err, checks):
    if not isinstance(run, dict):
        return err("run", "Must be a table")
    for e in _problems(RunSettings, run):
        err(".".join(["run", *map(str, e["loc"])]), e["msg"])
    known = {c.id for c in (all_checks() if checks is None else checks)}
    for i in run.get("checks", []) if isinstance(run.get("checks", []), list) else []:
        if isinstance(i, str) and i not in known:
            err("run.checks", f"Unknown check id: {i}")


def _accept_errors(entries, err):
    if not isinstance(entries, list):
        return err("accept", "Must be a list of [[accept]] tables")
    for n, entry in enumerate(entries):
        for e in _problems(Accept, entry):
            err(".".join([f"accept[{n}]", *map(str, e["loc"])]), e["msg"])
        if isinstance(entry, dict) and not (entry.get("reason") and (entry.get("id") or entry.get("rule"))):
            err(f"accept[{n}]", "Needs a reason and an id or a rule; without them it does nothing")


def _problems(cls, value):
    try:
        TypeAdapter(cls).validate_python(value)
    except ValidationError as e:
        return e.errors()
    return []


def validate_project(project) -> dict:
    """{file, errors: [{path, message}], power_tree_errors: [str], not_computed: [str]}. The power tree and what is not
    computed are only looked at when the file has no errors."""
    path = config.read_path(project)
    out = {"file": path.name, "errors": [], "power_tree_errors": [], "not_computed": []}
    if not path.exists():
        out["errors"].append({"path": "", "message": f"There is no {path.name}"})
        return out
    try:
        data = settings_file.parse(path.read_text(encoding="utf-8"), path.name)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, settings_file.SettingsError) as e:
        out["errors"].append({"path": "", "message": str(e)})
        return out
    board, facts, netlist, inf = read_board(project)
    pad_net = {p["id"]: p["net"] for p in facts["pads"]}

    def point_in_net(x, y, layer, net):
        return board.copper(net, layer).buffer(1e-6).contains(Point(x, y))
    refs = {p["ref"] for p in facts["pads"]} | set(netlist.components)
    ctx = Ctx(facts["nets"], facts["layers"], pad_net.get, point_in_net, {p["ref"] for p in facts["pads"]}, checks=checks_of(project))
    out["errors"] = _file_errors(data, ctx, refs)
    if out["errors"]:
        return out
    declared = declared_from_dict(data)
    tree = power_tree.build(declared, facts, netlist, inf)
    out["power_tree_errors"] = tree["errors"]
    out["not_computed"] = list(tree["problems"])
    if not netlist.components:
        out["not_computed"].append("no schematic netlist (no .kicad_sch, or kicad-cli is missing or failed)")
    merged = config.merged(project, facts, netlist, inf, declared)
    chosen = selection(declared.checks)
    for c in all_checks():
        missing = [MISSING_TEXT[n][0] for n in c.needs if c.id in chosen and not has_need(n, project, declared, merged, netlist)]
        if missing:
            out["not_computed"].append(f"{c.id}: {'; '.join(missing)}")
    return out


def report(result) -> str:
    """validate_project() as text."""
    count = lambda n, what: f"{n} {what}{'' if n == 1 else 's'}"
    lines = [f"{result['file']}: {count(len(result['errors']), 'error')}"]
    lines += [f"  {e['path'] or '(file)'}: {e['message']}" for e in result["errors"]]
    if result["errors"]:
        lines.append("The power tree and what is computed are checked once these are fixed.")
    for key, title in (("power_tree_errors", "Power tree errors"), ("not_computed", "Not computed")):
        if result[key]:
            lines += [f"{title}:", *(f"  {t}" for t in result[key])]
    return "\n".join(lines)
