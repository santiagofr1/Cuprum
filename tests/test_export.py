"""The exports of a run (cuprum/export.py), on a run dict written by hand."""
import csv
import io
import json
from xml.etree import ElementTree as ET

import pytest

from cuprum import export

RUN = {"id": "20270110-142002-123", "version": "9.9", "project": "demo", "elapsed_s": 2.5, "checks": [
    {"id": "current.density", "group": "Current", "title": "Current density", "status": "fail", "summary": "too much", "elapsed_s": 1.0,
     "findings": [
         {"id": "aaaaaaaaaa", "severity": "error", "message": "neck < 1 mm & hot\x07", "new": True,
          "where": {"net": "+12V", "refs": ["R1", "U2"], "layer": "F.Cu", "x": 1.5, "y": 2.0}, "data": {},
          "provenance": [{"what": "current", "source": "declared"}]},
         {"id": "bbbbbbbbbb", "severity": "warning", "message": "=HYPERLINK(x)", "where": {}, "data": {}, "provenance": []},
         {"id": "cccccccccc", "severity": "info", "message": "accepted (fine): old", "where": {}, "data": {"accepted": "fine"}}]},
    {"id": "voltage.drop", "group": "Voltage", "title": "Drop", "status": "skipped", "summary": "no currents", "elapsed_s": 0,
     "findings": []},
    {"id": "parts.power", "group": "Parts", "title": "Power", "status": "pass", "summary": "ok", "elapsed_s": 0.1, "findings": []}]}


def test_json_is_the_run():
    assert json.loads(export.export(RUN, "json")) == RUN


def test_csv_has_a_row_per_finding_and_no_formulas():
    rows = list(csv.DictReader(io.StringIO(export.export(RUN, "csv"))))
    assert [r["id"] for r in rows] == ["aaaaaaaaaa", "bbbbbbbbbb", "cccccccccc"]
    assert rows[0]["net"] == "'+12V" and rows[0]["refs"] == "R1 U2" and rows[0]["new"] == "yes"
    assert rows[0]["provenance"] == "current: declared" and rows[1]["message"] == "'=HYPERLINK(x)" and rows[2]["accepted"] == "fine"


def test_sarif_structure():
    doc = json.loads(export.export(RUN, "sarif"))
    assert doc["version"] == "2.1.0" and doc["$schema"].endswith("sarif-schema-2.1.0.json") and len(doc["runs"]) == 1
    run = doc["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "Cuprum" and driver["version"] == "9.9"
    ids = [r["id"] for r in driver["rules"]]
    assert len(ids) == len(set(ids)) == 3
    assert [r["level"] for r in run["results"]] == ["error", "warning", "note"]
    for r in run["results"]:
        assert ids[r["ruleIndex"]] == r["ruleId"] and r["message"]["text"]
        place = r["locations"][0]["physicalLocation"]
        assert place["artifactLocation"]["uri"] == "demo.kicad_pcb" and place["region"]["startLine"] >= 1
        assert r["partialFingerprints"]["cuprumFindingId/v1"]
    assert run["results"][2]["suppressions"] == [{"kind": "external", "justification": "fine"}]
    assert {"name": "+12V", "kind": "net"} in run["results"][0]["locations"][0]["logicalLocations"]


def test_junit():
    root = ET.fromstring(export.export(RUN, "junit").encode())
    suite = root.find("testsuite")
    assert (suite.get("tests"), suite.get("failures"), suite.get("skipped"), suite.get("errors")) == ("3", "1", "1", "0")
    cases = suite.findall("testcase")
    assert cases[0].find("failure").get("message") == "too much" and "neck < 1 mm & hot" in cases[0].find("failure").text
    assert cases[1].find("skipped") is not None and len(cases[2]) == 0


def test_unknown_format():
    with pytest.raises(ValueError, match="sarif"):
        export.export(RUN, "pdf")


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_only_numbers_may_start_with_a_sign():
    assert [export._cell(v) for v in ("-3.5", "+1e-3", "-.5", "+12V", "-x", "=1", "@a", "\tb", "a=b", -2.0, None)] == \
        ["-3.5", "+1e-3", "-.5", "'+12V", "'-x", "'=1", "'@a", "'\tb", "a=b", -2.0, None]


def _with(check_id, status, data):
    row = {"id": check_id, "group": "g", "title": "t", "status": status, "summary": "why", "findings": [], "data": data}
    return dict(RUN, checks=[row])


def test_vias_table():
    via = {"kind": "via", "label": "via", "x": 1.25, "y": -2.0, "net": "-BAT", "layers": ["F.Cu", "B.Cu"], "drill_mm": 0.3,
           "amps": 1.5, "allowed_amps": 1.0, "ratio": 1.5, "case": "=c"}
    row, = _rows(export.table(_with("current.vias", "fail", {"rows": [via]}), "vias"))
    assert (row["net"], row["case"], row["x"], row["y"], row["layers"], row["amps"], row["ratio"]) == \
        ("'-BAT", "'=c", "1.25", "-2.0", "F.Cu B.Cu", "1.5", "1.5")


def test_drops_table():
    case = {"case": "load", "net": "VCC", "loss_w": 0.25, "drops": [{"label": "J1.1", "amps": 2, "mv": 0.0, "ref": True},
                                                                   {"label": "U1.3", "amps": -2, "mv": -12.5, "ref": False}]}
    rows = _rows(export.table(_with("voltage.drop", "pass", {"rows": [case]}), "drops"))
    assert [(r["point"], r["reference"], r["drop_mv"], r["case_loss_w"]) for r in rows] == \
        [("J1.1", "yes", "0.0", "0.25"), ("U1.3", "", "-12.5", "0.25")]


def test_temperatures_table():
    parts = [{"scenario": "s", "kind": "board", "ref": "U1", "t_board": 60.0, "t_junction": 80.0, "t_max": 125, "theta_jb": 10},
             {"scenario": "s", "kind": "sink", "ref": "Q1", "t_sink": None, "t_case": None, "t_junction": None, "t_max": 150,
              "missing": ["theta_sa of HS1"]}]
    one, two = _rows(export.table(_with("thermal.junction", "warn", {"rows": parts}), "temperatures"))
    assert (one["t_junction_c"], one["margin_k"], two["margin_k"], two["missing"]) == ("80.0", "45.0", "", "theta_sa of HS1")


def test_a_table_the_run_cannot_give():
    for run, name in ((_with("current.vias", "skipped", {}), "vias"), (_with("current.vias", "pass", {}), "vias"),
                      (RUN, "temperatures"), (RUN, "nothing")):
        with pytest.raises(export.NoTable):
            export.table(run, name)
    assert _rows(export.table(_with("thermal.junction", "info", {}), "temperatures")) == []     # ran, nothing dissipates
    assert [r["id"] for r in _rows(export.table(RUN, "findings"))] == ["aaaaaaaaaa", "bbbbbbbbbb", "cccccccccc"]
