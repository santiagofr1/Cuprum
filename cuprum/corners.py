"""The worst case: the same board with the thinnest copper, the hottest ambient and the highest currents that [corners] declares."""
import copy
from dataclasses import replace

from .values import Value

# [corners] -> (least, most, what it is when it is not declared)
FIELDS = {"copper_tolerance_pct": (0, 50, 0), "ambient_max_c": (-100, 300, None), "current_factor": (1, 10, 1), "resistivity_factor": (1, 2, 1)}
NOMINAL, WORST = "", "worst"
RANK = {"fail": 2, "warn": 1}


def valid(values):
    """The fields of [corners] that make sense; the others are as if they were not there."""
    return {k: values[k] for k, (least, most, _d) in FIELDS.items() if type(values.get(k)) in (int, float) and least <= values[k] <= most}


def merged_corners(declared, ambient):
    """{field: {value, source, why}} for the form and the report."""
    out = {}
    for k, (_least, _most, default) in FIELDS.items():
        if k in declared.corners:
            out[k] = {"value": declared.corners[k], "source": "declared", "why": "declared in cuprum.toml"}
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
    d.environment.ambient_c = hottest
    if c["copper_tolerance_pct"]:
        d.environment.copper_um = {s["layer"]: round(s["copper_um"]["value"] * (1 - c["copper_tolerance_pct"] / 100), 3) for s in merged["stackup"]}
    for case in d.currents if c["current_factor"] != 1 else ():
        case.injections = [dict(i, amps=i["amps"] * c["current_factor"]) for i in case.injections]
    return d, float(c["resistivity_factor"])


def combine(nominal, worst):
    """One Result out of both: the findings and maps of the worse one, and what the other gave in the summary and in `data["corners"]`."""
    from .checks import Finding                                  # checks need the configuration, which needs this module
    use, other, names = (worst, nominal, ("worst case", "nominal")) if RANK.get(worst.status, 0) >= RANK.get(nominal.status, 0) \
        else (nominal, worst, ("nominal", "worst case"))
    tag = {"what": names[0], "source": "declared"}
    findings = [Finding(f.severity, f.message, f.where, [*f.provenance, tag], f.data) for f in use.findings]
    data = dict(use.data, corners={"nominal": {"status": nominal.status, "summary": nominal.summary},
                                   "worst": {"status": worst.status, "summary": worst.summary}})
    return replace(use, summary=f"{use.summary} [{names[0]}; {names[1]}: {other.status}, {other.summary}]", findings=findings, data=data)
