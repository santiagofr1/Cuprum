"""Everything a check needs: board, facts, netlist, merged configuration with provenance, shared solver cache."""
import contextlib
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Callable, List

from ..infer_parts import PartInfo, rail_power
from ..model.settings import CurrentCase, source_of
from ..schematic import parse_value
from ..engine import keys, registry
from ..engine.registry import Artifact, register_artifact
from ..engine.store import MISS, Store
from ..solvers import dc

MISSING_TEXT = {
    "currents": ("No current cases declared: declare at least one in the Currents tab.", 2),
    "v_max": ("Maximum net voltages are missing: fill them in the Nets tab.", 1),
    "schematic": ("The project has no schematic (or kicad-cli could not read it).", None),
    "kicad_files": ("This is a snapshot: the check needs the KiCad files of the project.", None),
    "kicad_cli": ("kicad-cli was not found in PATH.", None),
    "heat": ("No heat sources: declare a part power in the Parts tab or add a current case.", 3),
}


def case_problem(c):
    """Why a declared case cannot be solved (None when it can): it needs an entry and an exit point."""
    amps = [i["amps"] for i in c.injections]
    if len(amps) < 2 or not any(a > 0 for a in amps) or not any(a < 0 for a in amps):
        return "A case needs at least one entry and one exit point"
    return None


def has_need(need, project, declared, merged, netlist):
    """Is a data need met? `merged` is config.merged(). Needs no board, so the plan can be built while a run holds it."""
    nets, tree = merged["nets"], merged["tree"]["cases"]
    if need == "currents":
        return bool(tree) or any(case_problem(c) is None for c in declared.currents)
    if need == "v_max":
        vals = {n["v_max"]["value"] for n in nets if n["v_max"]["value"] is not None}
        return len(vals) >= 2
    if need == "heat":
        return (bool(tree) or any(case_problem(c) is None for c in declared.currents) or
                any((p.power_w or 0) > 0 for p in declared.parts.values()) or
                any(c.fields.get("Cuprum_P") for c in netlist.components.values()) or
                _rail_resistor(nets, netlist))
    if need == "schematic":
        return bool(netlist.components)
    if need == "kicad_files":
        return not project.is_snapshot
    if need == "kicad_cli":
        return shutil.which("kicad-cli") is not None
    return True


def _rail_resistor(nets, netlist):
    """Is a resistor from a rail to ground, of known voltage, fitted? It heats without a current case."""
    named = {n["name"]: n for n in nets}
    for ref, comp in netlist.components.items():
        if re.match(r"R\d", ref):
            pins = [(pin, net) for pin, (net, _f, _t) in netlist.pins_of(ref).items()]
            part = PartInfo(ref, comp.value, role="resistor", num=parse_value(comp.value), pins=pins, dnp=comp.dnp)
            if rail_power(part, named)[0].known:
                return True
    return False


class Cancelled(Exception):
    pass


@dataclass
class Case:
    index: int
    name: str
    net: str
    injections: List[dc.Injection]
    fault: dict             # {value, source, why}
    declared_fault: bool = False
    scenario: str = "main"  # cases of one scenario happen at the same time
    source: str = "declared"   # of its currents: declared | proposed | inferred (power tree)
    why: str = ""              # of a case of the power tree: how its numbers were worked out

    @property
    def amps(self):
        """Total current of the case: sum of the entering injections."""
        return sum(i.amps for i in self.injections if i.amps > 0)


class _Noted:
    """Reads `obj` through, telling `note` which input each attribute belongs to."""

    def __init__(self, obj, names, note):
        self._obj, self._names, self._note = obj, names, note

    def __getattr__(self, name):
        if name in self._names:
            self._note(self._names[name])
        return getattr(self._obj, name)


class _NotedDict(dict):
    def __init__(self, values, names, note):
        super().__init__(values)
        self._names, self._note = names, note

    def __getitem__(self, key):
        if key in self._names:
            self._note(self._names[key])
        return super().__getitem__(key)


class Context:
    """`raw` holds the inputs as they are; the properties of the same name note what is read in `reads`."""

    def __init__(self, project, board, facts, netlist, inferred, declared, merged, progress_cb: Callable = None, cancel=None, store=None, rho_factor=1.0):
        self.raw = SimpleNamespace(project=project, board=board, facts=facts, netlist=netlist, inferred=inferred, declared=declared, merged=merged)
        self.rho_factor = rho_factor        # of the copper (corners.py)
        self.progress_cb = progress_cb
        self.cancel = cancel or threading.Event()
        self.store = store or Store()
        self.cache = {}             # of this run: geometry, graphs, artifacts already read
        self.reads = set()
        self.selection = None       # filters.Selection of the check that is running
        self._keys = {}
        self._declared = _Noted(declared, registry.DECLARED, self.note)
        self._merged = _NotedDict(merged, registry.MERGED, self.note)
        self._pads = {}
        for p in board.pads():
            self._pads.setdefault(p.id, []).append(p)
        self._nets = {n["name"]: n for n in merged["nets"]}
        self.skipped = []          # [(case name, reason)] of cases that cannot be solved

    # ---- inputs ----
    def note(self, *names):
        self.reads.update(names)

    @contextlib.contextmanager
    def unnoted(self):
        before, chosen = set(self.reads), self.selection
        self.selection = None       # what is shared between checks is worked out of everything
        try:
            yield
        finally:
            self.reads, self.selection = before, chosen

    # ---- what the check that is running judges (filters.py) ----
    def judges(self, *objects):
        """Is what these (net, ref) objects make judged? Always without a filter."""
        return self.selection is None or self.selection.covers(*objects)

    def judges_net(self, *nets):
        """Of a net, or of what is between several."""
        return self.judges(*((n, None) for n in nets))

    def judges_part(self, *refs):
        return self.judges(*((None, r) for r in refs))

    def judges_pin(self, ref, net):
        return self.judges((net, ref))

    def judged_cases(self):
        """The current cases whose net is judged. The solvers take cases(): a filter never changes what is solved."""
        return [c for c in self.cases() if self.judges_net(c.net)]

    def _read(name, *inputs):           # noqa: N805 (makes the properties below)
        def get(self):
            self.note(*inputs)
            return getattr(self.raw, name)
        return property(get)

    project = _read("project", "project.files")
    board = _read("board", "board")
    facts = _read("facts", "board")
    netlist = _read("netlist", "netlist")
    inferred = _read("inferred", "inferred")
    del _read

    @property
    def declared(self):
        return self._declared

    @property
    def merged(self):
        return self._merged

    def input_key(self, name):
        """What identifies the content of an input, or of every artifact of that name."""
        if name not in self._keys:
            with self.unnoted():
                found = registry.ARTIFACTS.get(name)
                self._keys[name] = registry.INPUTS[name](self) if found is None else \
                    keys.fingerprint(*(self.artifact_key(name, arg) for arg in found.args(self)))
        return self._keys[name]

    def artifact_key(self, name, arg):
        if (name, arg) not in self._keys:
            with self.unnoted():
                self._keys[name, arg] = keys.fingerprint(name, keys.code_version(), registry.ARTIFACTS[name].key(self, arg))
        return self._keys[name, arg]

    def artifact(self, name, arg=None):
        """A shared result: the one of this run, else the one kept, else worked out now. Raises what working it out raised."""
        self.note(name)
        if (name, arg) not in self.cache:
            with self.unnoted():
                key = self.artifact_key(name, arg)
                value = self.store.get(key)
                if value is MISS:
                    try:
                        value = registry.ARTIFACTS[name].make(self, arg)
                        self.store.put(key, value)
                    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
                        value = e
                self.cache[name, arg] = value
        if isinstance(self.cache[name, arg], Exception):
            raise self.cache[name, arg]
        return self.cache[name, arg]

    # ---- run control ----
    def stop(self):
        """Raises Cancelled when the run was cancelled; solvers call it between steps."""
        if self.cancel.is_set():
            raise Cancelled()

    def progress(self, msg):
        self.stop()
        if self.progress_cb:
            self.progress_cb(msg)

    def run_process(self, cmd, timeout, **kw):
        """subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw) that gives up when the run is cancelled:
        the child runs in its own session, is polled every 0.1 s, and its whole process group is killed on Cancelled (raised)
        or on subprocess.TimeoutExpired (raised). Honours `check`."""
        check = kw.pop("check", False)
        kw.setdefault("text", True)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, **kw)
        deadline = time.monotonic() + timeout
        try:
            while True:
                self.stop()
                try:
                    out, err = proc.communicate(timeout=0.1)       # reads both pipes: a chatty child cannot block on a full one
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        raise
        except BaseException as e:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            proc.communicate()
            if isinstance(e, subprocess.TimeoutExpired):
                raise subprocess.TimeoutExpired(cmd, timeout) from None
            raise
        if check and proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, cmd, out, err)
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)

    # ---- data availability ----
    def has(self, need):
        r = self.raw
        return has_need(need, r.project, r.declared, r.merged, r.netlist)

    def missing(self, needs):
        return [n for n in needs if not self.has(n)]

    # ---- configuration with provenance ----
    @staticmethod
    def prov(what, source):
        return {"what": what, "source": source}

    def env(self, key):
        return self.merged["environment"][key]["value"]

    def env_prov(self, key, label):
        return self.prov(f"{label} {self.merged['environment'][key]['value']}", self.merged["environment"][key]["source"])

    def stackup_entry(self, layer):
        return next(s["copper_um"] for s in self.merged["stackup"] if s["layer"] == layer)

    def copper_prov(self, layer):
        e = self.stackup_entry(layer)
        return self.prov(f"copper {layer} {e['value']:g} um", e["source"])

    def net(self, name):
        self.note("settings.nets")
        return self._nets.get(name)

    def kind(self, name):
        n = self.net(name)
        return n["kind"]["value"] if n else None

    def v_max(self, name):
        n = self.net(name)
        return n["v_max"]["value"] if n else None

    def v_min(self, name):
        n = self.net(name)
        return n["v_min"]["value"] if n else None

    def v_low(self, name):
        """{value, why} when the circuit can put more on the net than its declared v_max, else None."""
        n = self.net(name)
        return n.get("v_low") if n else None

    def accepted(self, rule, refs=(), nets=()):
        """The reason of the [[accept]] entry of cuprum.toml that covers a finding of `rule`, or None. An entry names a
        finding by its id (results.accept) or a rule and, optionally, a part (ref) and a net; it needs a reason."""
        for a in self.declared.accepted:
            if rule and a.get("rule") == rule and a.get("reason") and (not a.get("ref") or a["ref"] in refs) \
                    and (not a.get("net") or a["net"] in nets):
                return str(a["reason"])
        return None

    def moves_with(self, a, b):
        """Do two nets rise and fall together (declared on either one, directly or through others)?"""
        self.note("settings.nets")

        def root(n):
            seen = set()
            while n not in seen and self._nets.get(n, {}).get("moves_with"):
                seen.add(n)
                n = self._nets[n]["moves_with"]
            return n
        return root(a) == root(b)

    def v_prov(self, name):
        n = self.net(name)
        return self.prov(f"v_max of {name}", n["v_max"]["source"] if n else "missing")

    # ---- board ----
    @property
    def stack(self):
        self.note("board", "settings.stackup")
        if "stack" not in self.cache:
            cu = {s["layer"]: s["copper_um"]["value"] for s in self.merged["stackup"]}
            self.cache["stack"] = dc.Stack.from_board(self.board, cu, self.raw.merged["board_stack"])
            self.cache["stack"].rho_factor = self.rho_factor
        return self.cache["stack"]

    @property
    def board_thickness_mm(self):
        """Of the board the run is of: the real one, or that of the what-if."""
        self.note("board", "settings.stackup")
        return self.raw.merged["board_stack"]["board_thickness_mm"]

    def is_outer(self, layer):
        names = self.stack.names
        return layer in (names[0], names[-1])

    def k_ipc(self, layer):
        return 0.048 if self.is_outer(layer) else 0.024

    def nearest_pad(self, x, y, net=None):
        """Id of the pad closest to (x, y), preferring pads of `net`; None on a board without pads."""
        pads = self.facts["pads"]
        same = [p for p in pads if p["net"] == net] if net else []
        best = min(same or pads, key=lambda p: (p["x"] - x) ** 2 + (p["y"] - y) ** 2, default=None)
        return best["id"] if best else None

    def pads(self, pad_id):
        self.note("board")
        return self._pads.get(pad_id, [])

    # ---- cases and solver ----
    def cases(self) -> List[Case]:
        self.note("settings.currents")          # the pads are found by name: where they are only matters to the solver
        if "cases" not in self.cache:
            out = []
            self.skipped = []
            fault_of = {c["name"]: c["fault_amps"] for c in self.merged["currents"]}
            hand = list(self.declared.currents)
            tree = self.merged["tree"]["cases"]
            made = hand + [CurrentCase(name=t["name"], net=t["net"], injections=t["injections"], scenario=t["scenario"]) for t in tree]
            self.cache["case_settings"] = made
            for i, c in enumerate(made):
                t = tree[i - len(hand)] if i >= len(hand) else None
                problem = case_problem(c)
                if problem:
                    self.skipped.append((c.name, problem))
                    continue
                inj = []
                for it in c.injections:
                    if "pad" in it:
                        inj.append(dc.Injection(it["pad"], it["amps"], self._pads.get(it["pad"], [])))
                    else:
                        inj.append(dc.Injection(f"({it['x']:g}; {it['y']:g}) {it['layer']}", it["amps"],
                                                point=(it["x"], it["y"], it["layer"])))
                fault = self.raw.inferred.fault_amps(c.net).to_dict() if t else \
                    fault_of.get(c.name, {"value": 0, "source": "default", "why": ""})
                out.append(Case(i, c.name, c.net, inj, fault, bool(c.fault_amps), c.scenario,
                                t["source"] if t else source_of(c, "injections"), t["why"] if t else ""))
            self.cache["cases"] = out
        return self.cache["cases"]

    def case(self, index):
        return next(c for c in self.cases() if c.index == index)

    def scenarios(self):
        """{scenario name: [Case]} in declaration order; a single empty 'main' when no case can be solved."""
        out = {}
        for c in self.cases():
            out.setdefault(c.scenario, []).append(c)
        return out or {"main": []}

    def scenario_cfg(self, name):
        """The CurrentCase objects of the solvable cases of a scenario (what part_power reads)."""
        found = self.scenarios().get(name, [])      # fills the cache
        return [self.cache["case_settings"][c.index] for c in found]

    @property
    def triangles(self):
        """Are the currents solved on a triangular mesh ([run] mesh), or on the grid?"""
        return self.raw.declared.run.get("mesh") != "grid"

    def dc(self, case, temperature=None):
        """DCResult of a case (cached). Raises ValueError with an English message when it cannot be solved.
        With `temperature` ({layer: array on the result grid}) the copper resistance follows it and nothing is cached."""
        if temperature is not None:
            return dc.solve(self.board, case.net, case.injections, self.stack, temperature=temperature, progress=self.progress,
                            stop=self.stop, triangles=self.triangles)
        return self.artifact("dc", case.index)

    def case_prov(self, case, layer=None):
        out = [self.prov(f"currents of case '{case.name}'", case.source) | ({"why": case.why} if case.why else {})]
        out += [self.copper_prov(n) for n in ([layer] if layer else self.stack.names)]
        return out


# ---- the DC solution of each case ----
def _dc_key(ctx, index):
    """Only the copper of its own net counts: changing another one leaves the solution as it was."""
    case = ctx.case(index)
    return [ctx.raw.board.net_hash(case.net), case.net, ctx.stack, ctx.triangles, [[i.label, i.amps, i.point, [p.shapes for p in i.pads]] for i in case.injections]]


def _dc_solve(ctx, index):
    case = ctx.case(index)
    ctx.progress(f"Solving '{case.name}' ({case.net})")
    return dc.solve(ctx.board, case.net, case.injections, ctx.stack, progress=ctx.progress, stop=ctx.stop, triangles=ctx.triangles)


def case_indices(ctx):
    return [c.index for c in ctx.cases()]


register_artifact(Artifact("dc", case_indices, _dc_key, _dc_solve))
