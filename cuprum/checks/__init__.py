"""Check framework: Check / Result / Finding and the registry of checks.

A check is `Check(id, group, title, needs, run, run_without=None)`; `run(ctx) -> Result`. `needs` lists data keys
(`currents`, `v_max`, `heat`, `schematic`, `kicad_files`, `kicad_cli`). When one is missing the runner calls `run_without` if the check
has one, otherwise the check is skipped with an English reason.

`inputs` names everything the result depends on (engine/registry.py): the result is kept and used again while they stay the same. None:
it depends on things Cuprum cannot follow, so it always runs. `data["try_again"]` in a result says it must not be kept (a timeout). `cost` is "fast" or "slow"; the quick mode leaves the slow ones out.
"""
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from ..values import fmt as _fmt

STATUSES = ("pass", "warn", "fail", "info", "skipped", "notrun")
SEVERITIES = ("error", "warning", "info")
GROUPS = ["Integrity", "Current", "Voltage", "Thermal", "Parts", "Switching", "EMC", "Assembly", "Mechanics", "Circuit", "Rules", "History"]


@dataclass
class Finding:
    severity: str                       # error | warning | info
    message: str                        # English
    where: dict = field(default_factory=dict)        # x, y, layer, net, refs
    provenance: List[dict] = field(default_factory=list)  # [{what, source}] inputs it relied on
    data: dict = field(default_factory=dict)


@dataclass
class Result:
    status: str
    summary: str
    findings: List[Finding] = field(default_factory=list)
    overlays: List[dict] = field(default_factory=list)
    data: dict = field(default_factory=dict)


@dataclass
class Check:
    id: str
    group: str
    title: str
    needs: List[str]
    run: Callable
    run_without: Optional[Callable] = None
    inputs: Optional[Tuple[str, ...]] = None
    cost: str = "fast"
    corners: bool = False               # also run in the worst case (corners.py)
    scope: Optional[object] = None      # filters.Scope: what [filters] of cuprum.toml chooses from; None: it cannot be filtered
    local: bool = False                 # it starts a process of its own (user rules): never sent to a worker
    version: str = ""                   # of code that code_version() does not cover: part of the key of its result
    blocked: str = ""                   # why it does not run (a rule that is not trusted); its row is "notrun"
    uses_artifacts: Optional[Callable] = None   # ctx -> bool: False when this board needs none of the shared results of its inputs

    @property
    def selectable(self):
        """Can the user leave it out of a run? History always runs."""
        return self.group != "History"


_REGISTRY: List[Check] = []


def register(*checks):
    for c in checks:
        if all(c.id != x.id for x in _REGISTRY):
            _REGISTRY.append(c)


def all_checks() -> List[Check]:
    """Every registered check in group order (registration order inside a group)."""
    from . import (assembly, circuit, creepage, current, dfm, emc, history, integrity, kicad_happy, mechanics, parts, parts_semi,  # noqa: F401
                   reliefs, returncurrent, switching, thermal, voltage)  # importing registers their checks
    return _in_order(_REGISTRY)


def checks_of(project) -> List[Check]:
    """all_checks() and the rules of the project (user.py). Never runs any of their code."""
    from . import user
    return _in_order(all_checks() + user.checks(project))


def _in_order(checks):
    order = {g: i for i, g in enumerate(GROUPS)}
    return sorted(checks, key=lambda c: order.get(c.group, 99))


def selection(stored, checks=None) -> List[str]:
    """Ids of the selectable checks that `stored` picks (None = all of them); unknown ids are ignored."""
    ids = [c.id for c in (all_checks() if checks is None else checks) if c.selectable]
    return ids if stored is None else [i for i in ids if i in stored]


def worst_status(findings, ok="pass"):
    sev = {f.severity for f in findings}
    return "fail" if "error" in sev else "warn" if "warning" in sev else ok


def fmt(v, digits=3):
    """Number with a decimal point and `digits` significant digits (same as values.fmt)."""
    return _fmt(v, digits)
