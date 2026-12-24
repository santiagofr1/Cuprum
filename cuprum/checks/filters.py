"""Which nets and parts a check judges: the [filters."check.id"] tables of cuprum.toml.

A check that can be filtered has a `scope` (Scope): what its objects are and which there are on the board. The check asks
the context about each object before it reports it (Context.judges*); solvers, artifacts and everything else that is
physics see the whole board, so filtered and unfiltered runs share them.

A pattern is `selector:glob`. `net`, `kind` and `class` look at a net; `ref`, `value` and `field` at a part; an object
that is a pin of a part on a net takes both. An object is judged when it matches any `include` pattern (or there is none)
and no `exclude` pattern. Something between two objects (a pair of nets) is included by either and excluded by either."""
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Callable, get_args

from ..model.settings import Kind, source_of
from . import Finding, Result

KINDS = get_args(Kind)
NET, PART = ("net", "kind", "class"), ("ref", "value", "field")
SELECTORS = {"nets": NET, "parts": PART, "pins": NET + PART}        # what a pattern may look at, by what the objects are
MAX_NAMED = 8


@dataclass(frozen=True)
class Scope:
    """The objects a check judges. `universe(ctx)` gives them all: net names ("nets"), refs ("parts") or (ref, net, ...)
    tuples ("pins"). It must be cheap: it runs when a run is planned and when the interface asks how much is covered."""
    objects: str                        # nets | parts | pins
    universe: Callable


def nets(universe):
    return Scope("nets", universe)


def parts(universe):
    return Scope("parts", universe)


def pins(universe):
    return Scope("pins", universe)


def pattern_problem(text, objects):
    """Why `text` is no pattern for a check whose objects are `objects`, or None."""
    selector, colon, glob = text.partition(":")
    allowed = SELECTORS[objects]
    if not colon or not glob or selector not in allowed:
        return f"'{text}' is not one of {', '.join(f'{s}:…' for s in allowed)} (this check judges {objects})"
    if selector == "kind" and not any(fnmatchcase(k, glob) for k in KINDS):
        return f"'{text}': the kinds are {', '.join(KINDS)}"
    if selector == "field" and not glob.partition("=")[0]:
        return f"'{text}': give the name of the field"
    return None


def _glob(value, glob):
    return value == glob or fnmatchcase(value, glob)        # net names hold brackets: the exact name always matches


@dataclass
class Selection:
    """A filter resolved over the objects of one check. Plain data: it is kept on the context, which goes to workers."""
    objects: str
    include: list                       # valid patterns
    exclude: list
    problems: list                      # [(side, why)] of the patterns left out
    nets: dict                          # name -> (kind, classes)
    parts: dict                         # ref -> (value, {field: text})
    covered: list = None
    excluded: list = None
    unmatched: list = None              # [(side, pattern)] that match none of the objects

    def matches(self, pattern, obj):
        """Does (net, ref) match? A selector about what the object does not have never does."""
        selector, _, glob = pattern.partition(":")
        net, ref = obj
        if selector in NET:
            if net is None:
                return False
            kind, classes = self.nets.get(net, (None, ()))
            if selector == "net":
                return _glob(net, glob)
            return kind is not None and _glob(kind, glob) if selector == "kind" else any(_glob(c, glob) for c in classes)
        if ref is None:
            return False
        value, given = self.parts.get(ref, ("", {}))
        if selector == "ref":
            return _glob(ref, glob)
        if selector == "value":
            return _glob(value, glob)
        name, equals, wanted = glob.partition("=")
        text = str(given.get(name) or "").strip()
        return bool(text) and (_glob(text, wanted) if equals else text.lower() not in ("false", "no", "0"))

    def covers(self, *objects):
        any_of = lambda patterns: any(self.matches(p, o) for p in patterns for o in objects)
        return (not self.include or any_of(self.include)) and not any_of(self.exclude)

    @property
    def total(self):
        return len(self.covered) + len(self.excluded)

    def key(self):
        return [self.include, self.exclude, self.problems, self.unmatched, sorted(map(str, self.covered)),
                sorted(map(str, self.excluded))]

    def counts(self):
        return f"{len(self.covered)} of {self.total} {self.objects} ({len(self.excluded)} left out)"

    def data(self):
        return {"objects": self.objects, "covered": len(self.covered), "total": self.total,
                "excluded": [list(x[:2]) if isinstance(x, tuple) else x for x in self.excluded],
                "include": self.include, "exclude": self.exclude}


def _pair(objects, item):
    """(net, ref) of an object of the universe."""
    return (item, None) if objects == "nets" else (None, item) if objects == "parts" else (item[1], item[0])


def _net_facts(ctx, name):
    return ctx.kind(name), ctx.raw.board.net_classes.get(name, ("Default",))


def _part_facts(ctx, ref):
    comp = ctx.raw.netlist.components.get(ref)
    if comp:
        return comp.value, dict(comp.fields)
    return ctx.raw.facts["footprints"].get(ref, {}).get("value", ""), {}


def resolve(scope, ctx, include=(), exclude=()):
    """The Selection of the patterns over the objects of `scope`. Reading what it takes is not a read of the check."""
    with ctx.unnoted():
        objects = scope.objects
        found = list(dict.fromkeys(scope.universe(ctx)))
        pairs = [_pair(objects, x) for x in found]
        keep = {"include": [], "exclude": []}
        problems = []
        for side, patterns in (("include", include), ("exclude", exclude)):
            for p in patterns or ():
                why = pattern_problem(p, objects)
                if why:
                    problems.append((side, why))
                else:
                    keep[side].append(p)
        out = Selection(objects, keep["include"], keep["exclude"], problems,
                        {n: _net_facts(ctx, n) for n, _r in pairs if n is not None},
                        {r: _part_facts(ctx, r) for _n, r in pairs if r is not None})
        out.covered = [x for x, o in zip(found, pairs) if out.covers(o)]
        out.excluded = [x for x, o in zip(found, pairs) if not out.covers(o)]
        out.unmatched = [(side, p) for side, patterns in keep.items() for p in patterns
                         if found and not any(out.matches(p, o) for o in pairs)]
    return out


def rules_of(check, declared):
    """The [filters] table of a check, or None when it has no pattern."""
    rules = declared.filters.get(check.id)
    return rules if rules is not None and (rules.include or rules.exclude) else None


def selection(check, ctx):
    """The Selection of a check on this run, or None when it has no filter (or cannot have one, or is not going to run)."""
    rules = rules_of(check, ctx.raw.declared)
    if rules is None or check.scope is None or ctx.missing(check.needs) and check.run_without is None:
        return None
    if ("selection", check.id) not in ctx.cache:
        ctx.cache["selection", check.id] = resolve(check.scope, ctx, rules.include, rules.exclude)
    return ctx.cache["selection", check.id]


def _warn(res, check, rules, side, text):
    res.findings.append(Finding("warning", f"filter of {check.title}: {text}", {},
                                [{"what": f"[filters.\"{check.id}\"] {side}", "source": source_of(rules, side)}]))
    if res.status in ("pass", "info"):
        res.status = "warn"


def apply(check, ctx, run):
    """run() under the filter of the check: what it leaves out is counted in the result, a filter that leaves nothing is not
    a pass, and a pattern that does nothing is warned."""
    rules = rules_of(check, ctx.raw.declared)
    if rules is None:
        return run()
    if check.scope is None:
        res = run()
        _warn(res, check, rules, "include" if rules.include else "exclude",
              "this check cannot be filtered, so it judged everything")
        return res
    sel = selection(check, ctx)
    if sel is None:
        return run()
    if sel.total and not sel.covered:
        res = Result("skipped", f"the filter leaves nothing to check: {sel.counts()}", data={"filter": sel.data()})
    else:
        ctx.selection = sel
        try:
            res = run()
        finally:
            ctx.selection = None
        res.data = dict(res.data, filter=sel.data())
        res.summary += f"; filter: {sel.counts()}"
    for side, why in sel.problems:
        _warn(res, check, rules, side, f"{side} pattern {why}: it was not used")
    for side, pattern in sel.unmatched:
        _warn(res, check, rules, side, f"{side} pattern '{pattern}' matches none of the {sel.total} {sel.objects} it judges")
    return res
