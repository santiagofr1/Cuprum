"""A run as text for other tools: JSON, CSV (findings and tables), SARIF 2.1.0 (code scanning) and JUnit XML. `run` is what results.read()
gives, without maps."""
import csv
import io
import json
import re
from urllib.parse import quote
from xml.etree import ElementTree as ET

from . import __version__
from .results import with_ids

FORMATS = ("json", "csv", "sarif", "junit")
SARIF_SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
LEVEL = {"error": "error", "warning": "warning", "info": "note"}
CSV_COLUMNS = ("run", "check", "group", "severity", "id", "message", "net", "refs", "layer", "x", "y", "new", "accepted", "provenance")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")
_XML_BAD = re.compile("[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _findings(run):
    """(row, finding) of every finding."""
    return [(r, f) for r in run["checks"] for f in with_ids(r["id"], r["findings"])]


def to_json(run, project=None):
    return json.dumps(run, indent=1, ensure_ascii=False) + "\n"


def _cell(value):
    """Text a spreadsheet could run as a formula gets an apostrophe: what starts with = + - @ (or a tab or return) and
    is not a number, so a net like +12V reads '+12V."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") and not _NUMBER.fullmatch(value):
        return "'" + value
    return value


def _csv(columns, rows):
    """`rows` are dicts; a column a row lacks, or holds None in, is left empty. Numbers have a decimal point."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(k)) for k in columns])
    return out.getvalue()


def to_csv(run, project=None):
    rows = []
    for r, f in _findings(run):
        where, data = f.get("where") or {}, f.get("data") or {}
        rows.append({"run": run["id"], "check": r["id"], "group": r["group"], "severity": f["severity"], "id": f["id"],
                     "message": f["message"], "net": where.get("net"), "refs": " ".join(map(str, where.get("refs") or [])),
                     "layer": where.get("layer"), "x": where.get("x"), "y": where.get("y"),
                     "new": "yes" if f.get("new") else "", "accepted": data.get("accepted"),
                     "provenance": "; ".join(f"{p.get('what')}: {p.get('source')}" for p in f.get("provenance") or [])})
    return _csv(CSV_COLUMNS, rows)


class NoTable(ValueError):
    """The run cannot give that table."""


def _rows_of(run, check_id):
    """The rows a check kept in its data; NoTable when it did not run or the run is too old to have them."""
    row = next((r for r in run["checks"] if r["id"] == check_id), None)
    if row is None or row["status"] in ("skipped", "notrun"):
        raise NoTable(f"{check_id} did not run in run {run['id']}" + (f": {row['summary']}" if row else ""))
    rows = (row.get("data") or {}).get("rows")
    if rows is None and row["status"] != "info":
        raise NoTable(f"run {run['id']} kept no table of {check_id}: run the checks again")
    return rows or []


def vias_csv(run):
    """Every via and plated hole of the current cases, its worst case, the largest current first."""
    columns = ("run", "case", "net", "kind", "label", "x", "y", "drill_mm", "layers", "amps", "allowed_amps", "ratio")
    return _csv(columns, [dict(v, run=run["id"], layers=" ".join(v["layers"])) for v in _rows_of(run, "current.vias")])


def drops_csv(run):
    columns = ("run", "case", "net", "point", "reference", "amps", "drop_mv", "case_loss_w")
    return _csv(columns, [{"run": run["id"], "case": c["case"], "net": c["net"], "point": d["label"],
                           "reference": "yes" if d["ref"] else "", "amps": d["amps"], "drop_mv": d["mv"], "case_loss_w": c["loss_w"]}
                          for c in _rows_of(run, "voltage.drop") for d in c["drops"]])


def temperatures_csv(run):
    """Junction (or board) temperature of every part that dissipates, per scenario."""
    columns = ("run", "scenario", "ref", "kind", "t_board_c", "t_sink_c", "t_case_c", "t_junction_c", "t_max_c", "margin_k",
               "missing")
    out = []
    for r in _rows_of(run, "thermal.junction"):
        temps = {f"{k}_c": r.get(k) for k in ("t_board", "t_sink", "t_case", "t_junction", "t_max")}
        known = temps["t_junction_c"] is not None and temps["t_max_c"] is not None
        out.append(dict(temps, run=run["id"], scenario=r["scenario"], ref=r["ref"], kind=r["kind"],
                        margin_k=temps["t_max_c"] - temps["t_junction_c"] if known else None,
                        missing="; ".join(r.get("missing") or [])))
    return _csv(columns, out)


TABLES = {"findings": to_csv, "vias": vias_csv, "drops": drops_csv, "temperatures": temperatures_csv}


def table(run, name):
    """One of the TABLES of a run as CSV text."""
    if name not in TABLES:
        raise NoTable(f"Unknown table '{name}': {', '.join(TABLES)}")
    return TABLES[name](run)


def _artifact_path(path):
    """The path of the board relative to the root of its git repository, which is how code scanning finds the file;
    outside a repository, its name."""
    path = path.resolve()
    root = next((d for d in path.parents if (d / ".git").exists()), path.parent)
    return path.relative_to(root).as_posix()


def _sarif_result(row, f, index, uri):
    where, data = f.get("where") or {}, f.get("data") or {}
    location = {"physicalLocation": {"artifactLocation": {"uri": uri}, "region": {"startLine": 1}}}
    logical = [{"name": str(n), "kind": "element"} for n in where.get("refs") or []]
    if where.get("net"):
        logical.append({"name": str(where["net"]), "kind": "net"})
    if logical:
        location["logicalLocations"] = logical
    out = {"ruleId": row["id"], "ruleIndex": index, "level": LEVEL[f["severity"]], "message": {"text": f["message"]},
           "locations": [location], "partialFingerprints": {"cuprumFindingId/v1": f["id"]},
           "properties": {**{k: where[k] for k in ("x", "y", "layer") if k in where}, "provenance": f.get("provenance") or []}}
    if "accepted" in data:
        out["suppressions"] = [{"kind": "external", "justification": str(data["accepted"])}]
    return out


def to_sarif(run, project=None):
    """One rule per check, one result per finding. The board file is the artifact every result is in."""
    uri = quote(_artifact_path(project.pcb) if project else f"{run['project']}.kicad_pcb")
    rules = [{"id": r["id"], "name": r["id"], "shortDescription": {"text": f"{r['group']}: {r['title']}"}} for r in run["checks"]]
    index = {r["id"]: n for n, r in enumerate(run["checks"])}
    doc = {"$schema": SARIF_SCHEMA, "version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "Cuprum", "version": run.get("version", __version__),
                            "informationUri": "https://github.com/santiagofr1/Cuprum", "rules": rules}},
        "results": [_sarif_result(r, f, index[r["id"]], uri) for r, f in _findings(run)]}]}
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def to_junit(run, project=None):
    """One test case per check: fail is a failure; skipped and not run are skipped; warnings pass and are listed."""
    clean = lambda s: _XML_BAD.sub("", str(s))
    rows = run["checks"]
    failures = sum(r["status"] == "fail" for r in rows)
    skipped = sum(r["status"] in ("skipped", "notrun") for r in rows)
    totals = {"tests": str(len(rows)), "failures": str(failures), "errors": "0", "skipped": str(skipped),
              "time": f"{run.get('elapsed_s', 0):.2f}"}
    root = ET.Element("testsuites", totals)
    suite = ET.SubElement(root, "testsuite", dict(totals, name=clean(f"cuprum {run['project']}")))
    for r in rows:
        case = ET.SubElement(suite, "testcase", classname=clean(r["group"]), name=clean(f"{r['title']} ({r['id']})"),
                             time=f"{r.get('elapsed_s', 0):.2f}")
        text = clean("\n".join(f"[{f['severity']}] {f['id']}: {f['message']}" for f in r["findings"]))
        if r["status"] == "fail":
            ET.SubElement(case, "failure", message=clean(r["summary"]), type="fail").text = text
        elif r["status"] in ("skipped", "notrun"):
            ET.SubElement(case, "skipped", message=clean(r["summary"]))
        elif text:
            ET.SubElement(case, "system-out").text = clean(r["summary"]) + "\n" + text
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def export(run, fmt, project=None):
    writers = {"json": to_json, "csv": to_csv, "sarif": to_sarif, "junit": to_junit}
    if fmt not in writers:
        raise ValueError(f"Unknown format '{fmt}': {', '.join(FORMATS)}")
    return writers[fmt](run, project)
