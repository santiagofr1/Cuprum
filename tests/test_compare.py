"""compare.py on two handmade runs: new, fixed and still by stable id, and the key values each run stores."""
from cuprum import compare


def finding(severity, message, net, **data):
    return {"severity": severity, "message": message, "where": {"net": net}, "provenance": [], "data": data}


def row(cid, findings=(), status="warn", data=None):
    return {"id": cid, "group": cid.split(".")[0].title(), "title": cid, "status": status, "findings": [dict(f) for f in findings],
            "data": data or {}}


def run(ident, *checks):
    return {"id": ident, "version": "1", "project": "p", "checks": list(checks)}


def drop(*nets):
    return {"rows": [{"case": str(i), "net": n, "max_drop_mv": mv} for i, (n, mv) in enumerate(nets)]}


BEFORE = run("a", row("voltage.drop", [finding("warning", "drop of 30 mV", "A"), finding("error", "too thin 2 mm", "B"),
                                       finding("info", "loss 1 W", "A")], data=drop(("A", 10.0), ("A", 30.0), ("B", 5.0))),
             row("thermal.map", data={"scenarios": {"x": {"parts": {"Q1": {"t_board": 60.0}}},
                                                    "y": {"parts": {"Q1": {"t_board": 70.0}}}}}),
             row("voltage.clearance", status="fail", data={"rows": [{"distance_mm": 0.1, "required_mm": 0.5},
                                                                    {"distance_mm": 0.6, "required_mm": 0.5}]}),
             row("switching.hotloop", [finding("error", "loop", "C")], data={"loops": [{"regulator": "U1", "area_mm2": 50}]}),
             row("history.changes", [finding("warning", "not one", "Z")]))
AFTER = run("b", row("voltage.drop", [finding("warning", "drop of 45 mV", "A"), finding("warning", "new one", "D"),
                                      finding("info", "now only a note 2 mm", "E")], data=drop(("A", 45.0))),
            row("thermal.map", data={"scenarios": {"x": {"parts": {"Q1": {"t_board": 55.0}, "Q2": {"t_board": 40.0}}}}}),
            row("voltage.clearance", status="pass", data={"rows": []}),
            row("switching.hotloop", status="notrun"))


def test_findings_are_new_fixed_or_still_by_their_id():
    out = compare.runs(BEFORE, AFTER)
    assert out["before"] == {"id": "a", "version": "1", "project": "p"} and out["after"]["id"] == "b"
    assert sorted((f["state"], f["where"]["net"], f["message"]) for f in out["findings"]) == [
        ("fixed", "B", "too thin 2 mm"), ("new", "D", "new one"), ("still", "A", "drop of 45 mV")]
    assert out["counts"] == {"new": 1, "fixed": 1, "still": 1}
    assert all(f["check"] == "voltage.drop" and f["group"] == "Voltage" and f["id"] for f in out["findings"])
    assert out["not_compared"] == ["switching.hotloop"]             # did not run in the second one


def test_key_values_of_the_checks_that_ran_in_both():
    values = compare.runs(BEFORE, AFTER)["values"]
    assert [(v["kind"], v["name"], v["before"], v["after"], v["unit"]) for v in values] == [
        ("drop", "A", 30.0, 45.0, "mV"), ("drop", "B", 5.0, None, "mV"),
        ("temperature", "Q1", 70.0, 55.0, "°C"), ("temperature", "Q2", None, 40.0, "°C"),
        ("clearance", "net pairs", 1, 0, "pairs")]
    assert {v["better"] for v in values} == {"lower"}


def test_clearance_without_voltages_has_no_number():
    one = run("a", row("voltage.clearance", status="info", data={"rows": [{"distance_mm": 0.1, "holds_v": 30}]}))
    assert compare.runs(one, one)["values"] == []
