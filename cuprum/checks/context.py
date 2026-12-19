"""Everything a check needs: board, facts, netlist, merged configuration with provenance, shared solver cache."""
import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List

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


def has_need(need, project, declared, nets, netlist):
    """Is a data need met? `nets` is merged()['nets']. Needs no board, so the plan can be built while a run holds it."""
    if need == "currents":
        return any(case_problem(c) is None for c in declared.currents)
    if need == "v_max":
        vals = {n["v_max"]["value"] for n in nets if n["v_max"]["value"] is not None}
        return len(vals) >= 2
    if need == "heat":
        return (any(case_problem(c) is None for c in declared.currents) or
                any((p.power_w or 0) > 0 for p in declared.parts.values()) or
                any(c.fields.get("Cuprum_P") for c in netlist.components.values()))
    if need == "schematic":
        return bool(netlist.components)
    if need == "kicad_files":
        return not project.is_snapshot
    if need == "kicad_cli":
        return shutil.which("kicad-cli") is not None
    return True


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

    @property
    def amps(self):
        """Total current of the case: sum of the entering injections."""
        return sum(i.amps for i in self.injections if i.amps > 0)


@dataclass
class Context:
    project: object
    board: object
    facts: dict
    netlist: object
    inferred: object
    declared: object
    merged: dict
    progress_cb: Callable = None
    cancel: threading.Event = field(default_factory=threading.Event)
    cache: Dict = field(default_factory=dict)

    def __post_init__(self):
        self._pads = {}
        for p in self.board.pads():
            self._pads.setdefault(p.id, []).append(p)
        self._nets = {n["name"]: n for n in self.merged["nets"]}
        self.skipped = []          # [(case name, reason)] of cases that cannot be solved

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
        return has_need(need, self.project, self.declared, self.merged["nets"], self.netlist)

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
        return self._nets.get(name)

    def kind(self, name):
        n = self._nets.get(name)
        return n["kind"]["value"] if n else None

    def v_max(self, name):
        n = self._nets.get(name)
        return n["v_max"]["value"] if n else None

    def v_min(self, name):
        n = self._nets.get(name)
        return n["v_min"]["value"] if n else None

    def v_low(self, name):
        """{value, why} when the circuit can put more on the net than its declared v_max, else None."""
        n = self._nets.get(name)
        return n.get("v_low") if n else None

    def accepted(self, rule, refs=(), nets=()):
        """The reason of the [[accept]] entry of cuprum.toml that covers a finding of `rule`, or None. An entry names a
        rule and, optionally, a part (ref) and a net; it needs a reason."""
        for a in self.declared.accepted:
            if a.get("rule") == rule and a.get("reason") and (not a.get("ref") or a["ref"] in refs) \
                    and (not a.get("net") or a["net"] in nets):
                return str(a["reason"])
        return None

    def moves_with(self, a, b):
        """Do two nets rise and fall together (declared on either one, directly or through others)?"""
        def root(n):
            seen = set()
            while n not in seen and self._nets.get(n, {}).get("moves_with"):
                seen.add(n)
                n = self._nets[n]["moves_with"]
            return n
        return root(a) == root(b)

    def v_prov(self, name):
        n = self._nets.get(name)
        return self.prov(f"v_max of {name}", n["v_max"]["source"] if n else "missing")

    # ---- board ----
    @property
    def stack(self):
        if "stack" not in self.cache:
            cu = {s["layer"]: s["copper_um"]["value"] for s in self.merged["stackup"]}
            self.cache["stack"] = dc.Stack.from_board(self.board, cu, self.facts["stackup"])
        return self.cache["stack"]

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
        return self._pads.get(pad_id, [])

    # ---- cases and solver ----
    def cases(self) -> List[Case]:
        if "cases" not in self.cache:
            out = []
            fault_of = {c["name"]: c["fault_amps"] for c in self.merged["currents"]}
            for i, c in enumerate(self.declared.currents):
                problem = case_problem(c)
                if problem:
                    self.skipped.append((c.name, problem))
                    continue
                inj = []
                for it in c.injections:
                    if "pad" in it:
                        inj.append(dc.Injection(it["pad"], it["amps"], self.pads(it["pad"])))
                    else:
                        inj.append(dc.Injection(f"({it['x']:g}; {it['y']:g}) {it['layer']}", it["amps"],
                                                point=(it["x"], it["y"], it["layer"])))
                out.append(Case(i, c.name, c.net, inj, fault_of.get(c.name, {"value": 0, "source": "default", "why": ""}),
                                bool(c.fault_amps), c.scenario))
            self.cache["cases"] = out
        return self.cache["cases"]

    def scenarios(self):
        """{scenario name: [Case]} in declaration order; a single empty 'main' when no case can be solved."""
        out = {}
        for c in self.cases():
            out.setdefault(c.scenario, []).append(c)
        return out or {"main": []}

    def scenario_cfg(self, name):
        """The declared CurrentCase objects of the solvable cases of a scenario (what part_power reads)."""
        return [self.declared.currents[c.index] for c in self.scenarios().get(name, [])]

    def dc(self, case, temperature=None):
        """DCResult of a case (cached). Raises ValueError with an English message when it cannot be solved.
        With `temperature` ({layer: array on the result grid}) the copper resistance follows it and nothing is cached."""
        if temperature is not None:
            return dc.solve(self.board, case.net, case.injections, self.stack, temperature=temperature, progress=self.progress,
                            stop=self.stop)
        key = ("dc", case.index)
        if key not in self.cache:
            self.progress(f"Solving '{case.name}' ({case.net})")
            try:
                self.cache[key] = dc.solve(self.board, case.net, case.injections, self.stack, progress=self.progress, stop=self.stop)
            except ValueError as e:
                self.cache[key] = e
        if isinstance(self.cache[key], Exception):
            raise self.cache[key]
        return self.cache[key]

    def case_prov(self, case, layer=None):
        out = [self.prov(f"currents of case '{case.name}'", "declared")]
        out += [self.copper_prov(n) for n in ([layer] if layer else self.stack.names)]
        return out
