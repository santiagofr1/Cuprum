"""The worst case: the same board with the thinnest copper, the hottest ambient and the highest currents that [corners] declares."""
import copy
from dataclasses import replace

from .model.settings import CORNER_FIELDS as FIELDS
from .values import Value, stated

NOMINAL, WORST = "", "worst"
RANK = {"fail": 2, "warn": 1}


def merged_corners(declared, ambient):
    """{field: {value, source, why}} for the form and the report."""
    out = {}
    for k, (_least, _most, default) in FIELDS.items():
        if k in declared.corners:
            out[k] = stated(declared.corners[k], k in declared.corners_proposed)
        elif default is None:
            out[k] = Value(ambient, "default", "the same as the ambient temperature").to_dict()
        else:
            out[k] = Value(default, "default", "no worst case declared").to_dict()
    return out


def worst_case(declared, merged):
    """(declared values of the worst case, factor of the copper resistivity), or None when it is no different from the nominal one."""
    c = {k: merged["corners"][k]["value"] for k in FIELDS}
    ambient = merged["environment"]["ambient_c"]["value"]
    hottest = max(c["ambient_max_c"], ambient)
    if (c["copper_tolerance_pct"], hottest, c["current_factor"], c["resistivity_factor"]) == (0, ambient, 1, 1):
        return None
    d = copy.deepcopy(declared)
    d.measurements = {}                 # they were taken on the real board: compared with the nominal run only
    d.environment.ambient_c = hottest
    if c["copper_tolerance_pct"]:
        d.environment.copper_um = {s["layer"]: round(s["copper_um"]["value"] * (1 - c["copper_tolerance_pct"] / 100), 3) for s in merged["stackup"]}
    for case in d.currents if c["current_factor"] != 1 else ():
        case.injections = [dict(i, amps=i["amps"] * c["current_factor"]) for i in case.injections]
    for load in d.loads.values() if c["current_factor"] != 1 else ():       # the tree is solved again from these
        if isinstance(load.amps, dict):
            load.amps = {k: v * c["current_factor"] if type(v) in (int, float) else v for k, v in load.amps.items()}
        elif type(load.amps) in (int, float):
            load.amps = load.amps * c["current_factor"]
    return d, float(c["resistivity_factor"])


def combine(nominal, worst, source="declared"):
    """One Result out of both: the findings and maps of the worse one, and what the other gave in the summary and in `data["corners"]`."""
    from .checks import Finding                                  # checks need the configuration, which needs this module
    use, other, names = (worst, nominal, ("worst case", "nominal")) if RANK.get(worst.status, 0) >= RANK.get(nominal.status, 0) \
        else (nominal, worst, ("nominal", "worst case"))
    tag = {"what": names[0], "source": source}
    findings = [Finding(f.severity, f.message, f.where, [*f.provenance, tag], f.data) for f in use.findings]
    if use is worst:
        findings += [f for f in nominal.findings if "measured" in f.data]
    data = dict(use.data, corners={"nominal": {"status": nominal.status, "summary": nominal.summary},
                                   "worst": {"status": worst.status, "summary": worst.summary}})
    return replace(use, summary=f"{use.summary} [{names[0]}; {names[1]}: {other.status}, {other.summary}]", findings=findings, data=data)
