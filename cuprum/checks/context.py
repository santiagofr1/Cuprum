"""Everything a check needs: board, facts, netlist, merged configuration with provenance, shared solver cache."""
import shutil
import threading
from dataclasses import dataclass, field
from typing import Callable, Dict, List

from ..solvers import dc

MISSING_TEXT = {
    "currents": ("No current cases declared: declare at least one in the Currents tab.", 2),
    "v_max": ("Maximum net voltages are missing: fill them in the Nets tab.", 1),
    "schematic": ("The project has no schematic (or kicad-cli could not read it).", None),
    "kicad_cli": ("kicad-cli was not found in PATH.", None),
}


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
        for fp in self.board.GetFootprints():
            for p in fp.Pads():
                self._pads.setdefault(f"{fp.GetReference()}.{p.GetNumber()}", []).append(p)
        self._nets = {n["name"]: n for n in self.merged["nets"]}

    # ---- run control ----
    def progress(self, msg):
        if self.cancel.is_set():
            raise Cancelled()
        if self.progress_cb:
            self.progress_cb(msg)

    # ---- data availability ----
    def has(self, need):
        if need == "currents":
            return any(c.injections for c in self.declared.currents)
        if need == "v_max":
            vals = {n["v_max"]["value"] for n in self._nets.values() if n["v_max"]["value"] is not None}
            return len(vals) >= 2
        if need == "schematic":
            return bool(self.netlist.components)
        if need == "kicad_cli":
            return shutil.which("kicad-cli") is not None
        return True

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

    def pads(self, pad_id):
        return self._pads.get(pad_id, [])

    # ---- cases and solver ----
    def cases(self) -> List[Case]:
        if "cases" not in self.cache:
            out = []
            fault_of = {c["name"]: c["fault_amps"] for c in self.merged["currents"]}
            for i, c in enumerate(self.declared.currents):
                inj = []
                for it in c.injections:
                    if "pad" in it:
                        inj.append(dc.Injection(it["pad"], it["amps"], self.pads(it["pad"])))
                    else:
                        inj.append(dc.Injection(f"({it['x']:g}; {it['y']:g}) {it['layer']}", it["amps"],
                                                point=(it["x"], it["y"], it["layer"])))
                out.append(Case(i, c.name, c.net, inj, fault_of.get(c.name, {"value": 0, "source": "default", "why": ""}),
                                bool(c.fault_amps)))
            self.cache["cases"] = out
        return self.cache["cases"]

    def dc(self, case):
        """DCResult of a case (cached). Raises ValueError with an English message when it cannot be solved."""
        key = ("dc", case.index)
        if key not in self.cache:
            self.progress(f"Solving '{case.name}' ({case.net})")
            try:
                self.cache[key] = dc.solve(self.board, case.net, case.injections, self.stack, progress=self.progress)
            except ValueError as e:
                self.cache[key] = e
        if isinstance(self.cache[key], Exception):
            raise self.cache[key]
        return self.cache[key]

    def case_prov(self, case, layer=None):
        out = [self.prov(f"currents of case '{case.name}'", "declared")]
        out += [self.copper_prov(n) for n in ([layer] if layer else self.stack.names)]
        return out
