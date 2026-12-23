"""Two stored runs side by side: what is new, fixed and still there, matched by stable id as History does, and the key values
of each. Pure: it takes the runs as results.read() gives them."""
from .checks.history import SELF, compare

LEFT_OUT = ("notrun", "skipped")
STATES = ("new", "fixed", "still")


def matched(before_rows, after_rows):
    """(new, still, fixed, ran, not_compared): the first three as History gives them, of the checks that ran in both runs
    (`ran`, their ids); `not_compared` are the other checks of either run."""
    old, new = ({r["id"]: r for r in rows} for rows in (before_rows, after_rows))
    ran = [i for i in new if i in old and i != SELF and not {old[i]["status"], new[i]["status"]} & set(LEFT_OUT)]
    added, still, fixed = compare([new[i] for i in ran], [old[i] for i in ran])
    return added, still, fixed, ran, [i for i in dict.fromkeys([*old, *new]) if i not in ran and i != SELF]


# ---- key values ----
def _most(pairs):
    out = {}
    for name, value in pairs:
        if isinstance(value, (int, float)):
            out[name] = max(value, out.get(name, value))
    return out


def _drop(row):
    """Largest voltage drop of each net, over its current cases."""
    return _most((r.get("net"), r.get("max_drop_mv")) for r in row["data"].get("rows", []))


def _temperature(row):
    """Temperature of the board under each part, the hottest of the scenarios."""
    return _most((ref, p.get("t_board")) for s in row["data"].get("scenarios", {}).values() for ref, p in s.get("parts", {}).items())


def _loop(row):
    """Area of the hot loop of each regulator where it was measured."""
    return _most((r.get("regulator"), r.get("area_mm2")) for r in row["data"].get("loops", []))


def _clearance(row):
    """How many net pairs (by layer) are closer than required; nothing when no net has a voltage to judge them with."""
    if row["status"] not in ("pass", "warn", "fail"):
        return {}
    return {"net pairs": sum(r["distance_mm"] < r["required_mm"] - 1e-3 for r in row["data"].get("rows", []))}


VALUES = (("drop", "voltage.drop", "mV", _drop), ("temperature", "thermal.map", "°C", _temperature),
          ("loop", "switching.hotloop", "mm²", _loop), ("clearance", "voltage.clearance", "pairs", _clearance))


def key_values(before_rows, after_rows, ran):
    """[{kind, name, before, after, unit, better}] of the checks in `ran`; a value one run lacks is None."""
    old, new = ({r["id"]: dict(r, data=r.get("data") or {}) for r in rows} for rows in (before_rows, after_rows))
    out = []
    for kind, check, unit, read in VALUES:
        if check in ran:
            a, b = read(old[check]), read(new[check])
            out += [{"kind": kind, "name": n, "before": a.get(n), "after": b.get(n), "unit": unit, "better": "lower"}
                    for n in sorted({*a, *b})]
    return out


def runs(before, after):
    """{before, after, findings, counts, values, not_compared} of two runs as results.read() gives them. `findings` are the
    errors and warnings, each with its check, group and state: those that are fixed come from `before`, the rest from `after`."""
    added, still, fixed, ran, left_out = matched(before["checks"], after["checks"])
    found = [dict(f, check=r["id"], group=r["group"], state=state)
             for state, pairs in zip(STATES, (added, fixed, still)) for r, f in pairs]
    info = lambda run: {k: v for k, v in run.items() if k != "checks"}
    return {"before": info(before), "after": info(after), "findings": found,
            "counts": {s: sum(f["state"] == s for f in found) for s in STATES},
            "values": key_values(before["checks"], after["checks"], ran), "not_compared": left_out}
