"""What checks take and what they share: the named inputs, and the artifacts (costly results used by more than one check).

A check declares its `inputs` by these names. The context notes what a check really reads (`Context.reads`), so a check that reads
something it did not declare is found by the tests, and its result is never kept."""
from dataclasses import dataclass
from typing import Callable

from . import keys

# name -> what identifies its content, from a Context
INPUTS = {
    "board": lambda ctx: ctx.raw.board.content_hash,
    "netlist": lambda ctx: keys.fingerprint(ctx.raw.netlist),
    "inferred": lambda ctx: keys.fingerprint({k: v for k, v in vars(ctx.raw.inferred).items() if k != "netlist"}),
    "settings.environment": lambda ctx: keys.fingerprint(ctx.raw.merged["environment"]),
    "settings.stackup": lambda ctx: keys.fingerprint(ctx.raw.merged["stackup"], ctx.raw.merged["board_stack"], ctx.rho_factor),
    "settings.nets": lambda ctx: keys.fingerprint(ctx.raw.merged["nets"]),
    "settings.currents": lambda ctx: keys.fingerprint(ctx.raw.merged["currents"], ctx.raw.merged["tree"]),
    "settings.parts": lambda ctx: keys.fingerprint(ctx.raw.declared.parts, ctx.raw.declared.heatsinks),
    "settings.measurements": lambda ctx: keys.fingerprint(ctx.raw.declared.measurements),
    "settings.accepted": lambda ctx: keys.fingerprint([a for a in ctx.raw.declared.accepted if a.get("rule")]),
    "settings.insulation": lambda ctx: keys.fingerprint(ctx.raw.declared.insulation, ctx.raw.declared.barriers),
    "settings.mechanics": lambda ctx: keys.fingerprint(ctx.raw.declared.enclosure, ctx.raw.declared.mounting, ctx.raw.declared.holes),
    "project.files": lambda ctx: keys.project_files(ctx.raw.project),
    "tool.kicad_cli": lambda ctx: keys.tool("kicad-cli"),
    "tool.ngspice": lambda ctx: keys.tool("ngspice"),
}
MERGED = {"environment": "settings.environment", "stackup": "settings.stackup", "nets": "settings.nets", "currents": "settings.currents", "tree": "settings.currents"}
DECLARED = {"parts": "settings.parts", "heatsinks": "settings.parts", "accepted": "settings.accepted", "currents": "settings.currents",
            "nets": "settings.nets", "environment": "settings.environment",
            "insulation": "settings.insulation", "barriers": "settings.insulation", "measurements": "settings.measurements",
            "enclosure": "settings.mechanics", "mounting": "settings.mechanics", "holes": "settings.mechanics"}


@dataclass(frozen=True)
class Artifact:
    """A shared result. There is one for each of `args(ctx)`."""
    name: str
    args: Callable                      # ctx -> list of arguments
    key: Callable                       # (ctx, arg) -> its key, without working it out
    make: Callable                      # (ctx, arg) -> the result; may raise ValueError, RuntimeError or OSError, which is not kept
    needs: Callable = lambda ctx, arg: []       # other artifacts it uses, as (name, arg)


ARTIFACTS = {}


def register_artifact(artifact):
    ARTIFACTS[artifact.name] = artifact


def is_quick(check):
    """Does the check run in the quick mode: it is fast and waits for nothing slow."""
    return check.cost == "fast" and check.inputs is not None and not any(i in ARTIFACTS for i in check.inputs)


def artifacts_of(check, ctx):
    """[(name, arg)] of the artifacts a check needs; none when it is going to run without its data."""
    from ..checks import filters
    if check.inputs is None or ctx.missing(check.needs):
        return []
    if check.uses_artifacts and not check.uses_artifacts(ctx):
        return []
    chosen = filters.selection(check, ctx)
    if chosen and chosen.total and not chosen.covered:
        return []
    return [(i, arg) for i in check.inputs if i in ARTIFACTS for arg in ARTIFACTS[i].args(ctx)]


def check_key(check, ctx):
    """Key of the result of a check, or None when it is not to be kept."""
    if check.inputs is None:
        return None
    from ..checks import filters
    rules, chosen = filters.rules_of(check, ctx.raw.declared), filters.selection(check, ctx)
    # only a filtered check gets more in its key: what it chooses, however it got to choose it
    extra = [[rules, chosen and chosen.key()]] if rules else []
    if check.version:
        extra.append(check.version)
    return keys.fingerprint(check.id, keys.code_version(), ctx.missing(check.needs), [[i, ctx.input_key(i)] for i in check.inputs], *extra)
