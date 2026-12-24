"""Part ratings from datasheet extractions (#88). The extractions here are made up, in the format of the kicad-happy
`datasheets` skill (schema 1.0); their numbers are of no real part."""
import json

import pytest

from boards_common import copy_board, load_env, run_check
from cuprum import datasheets
from cuprum.cli import main
from cuprum.config import load_declared, load_toml
from cuprum.session import Session
from cuprum.settings_patch import merge
from cuprum.values import Value


def spec(unit, *, low=None, typ=None, high=None, condition=None, confidence="high"):
    return {"min": low, "typ": typ, "max": high, "unit": unit, "condition": condition,
            "evidence": {"page": 2, "section": "Ratings", "confidence": confidence, "method": "table"}}


def extraction(folder, mpn, absolute=None, **blocks):
    folder.mkdir(parents=True, exist_ok=True)
    data = {"schema_version": {"base": "1.0"}, "extraction": {},
            "source": {"manufacturer": "Made Up", "mpn": mpn, "sha256": "sha256:" + "0" * 64, "local_path": f"{mpn}.pdf"},
            "base": {"absolute_max": absolute or {}}, **blocks}
    (folder / f"{mpn}.json").write_text(json.dumps(data), encoding="utf-8")
    return data


MOSFET = {"transistor_type": "mosfet_n", "vds_max": [spec("V", low=55)],
          "power_dissipation": [spec("W", high=300, condition="TC=25°C"), spec("W", high=4, condition="TA=25°C"),
                                spec("W", high=2.5, condition="TA=70°C")],
          "tj_max": [spec("°C", low=-55, high=140)]}


def test_the_most_conservative_value_that_is_a_rating():
    data = {"base": {}, "transistor": MOSFET}
    assert datasheets.pick(data, "v_rated", False)[0][0] == 55
    assert datasheets.pick(data, "p_rated_w", False)[0][0] == 2.5          # not the one with the case held at 25 °C
    assert datasheets.pick(data, "t_max_c", False)[0][0] == 140
    p_type = {"base": {}, "transistor": {"transistor_type": "mosfet_p", "vds_max": [spec("V", low=-30)]}}
    assert datasheets.pick(p_type, "v_rated", False)[0][0] == 30
    typical = {"base": {}, "transistor": {"transistor_type": "bjt_npn", "vceo_max": [spec("V", typ=40)]}}
    assert datasheets.pick(typical, "v_rated", False) == (None, False)
    low = {"base": {}, "diode": {"diode_type": "rectifier", "vr_max": [spec("V", high=40, confidence="low")]}}
    assert datasheets.pick(low, "v_rated", False) == (None, True)
    zener = {"base": {}, "diode": {"diode_type": "zener", "vr_max": [spec("V", high=40)]}}
    assert datasheets.pick(zener, "v_rated", False) == (None, False)
    tvs = {"base": {}, "diode": {"diode_type": "tvs", "vr_max": [spec("V", high=90, condition="VBR"),
                                                                  spec("V", high=70, condition="VRWM")]}}
    assert datasheets.pick(tvs, "v_rated", False)[0][0] == 70


@pytest.fixture
def load(tmp_path):
    folder = copy_board(tmp_path, "Load", '[parts.Q2]\nv_rated = 100\n')
    extracted = folder / "datasheets" / "extracted"
    extraction(extracted, "IXTK90N25L2", transistor=MOSFET)          # Q1 and Q2
    return folder, extracted


def test_import_is_proposed_cited_and_keeps_what_is_there(load):
    folder, extracted = load
    project = load_env(folder)[0]
    result = datasheets.import_datasheets(project)
    assert result["written"]["Q1"]["v_rated"] == 55 and "v_rated" not in result["written"]["Q2"]
    assert "[parts.Q2] v_rated: kept 100 of cuprum.toml, the datasheet says 55" in result["skipped"]
    assert any("SOA is not in the extraction" in t for t in result["left"])
    q1 = load_declared(project).parts["Q1"]
    assert (q1.v_rated, q1.p_rated_w, q1.t_max_c) == (55, 2.5, 140)
    assert set(q1.proposed) == {"v_rated", "p_rated_w", "t_max_c"}
    assert "Made Up IXTK90N25L2 datasheet, page 2, Ratings, vds_max" in q1.cite["v_rated"]
    assert "PDF not found" in q1.cite["v_rated"]
    assert load_toml(project.dir / "cuprum.toml").parts["Q2"].v_rated == 100
    again = datasheets.import_datasheets(project)
    assert not again["written"]


def test_an_extraction_of_another_part_or_of_another_pdf_is_left_out(load):
    folder, extracted = load
    path = extracted / "IXTK90N25L2.json"
    data = json.loads(path.read_text())
    (extracted.parent / "IXTK90N25L2.pdf").write_bytes(b"another revision")
    project = load_env(folder)[0]
    result = datasheets.import_datasheets(project)
    assert not result["written"] and any("another version of the PDF" in t for t in result["left"])
    data["source"]["mpn"] = "OTHER"
    path.write_text(json.dumps(data))
    assert any("is of 'OTHER'" in t for t in datasheets.import_datasheets(project)["left"])


def test_ratings_are_used_by_the_checks_with_their_source(load):
    folder, _ = load
    from test_phase3 import TOML
    (folder / "cuprum.toml").write_text(TOML + '[parts.Q1]\nv_rated = 1\np_rated_w = 0.1\npower_w = 1\ncite = { v_rated = "p. 3" }\n'
                                        'proposed = ["v_rated", "p_rated_w"]\n')
    ctx = load_env(folder)[2]
    res = run_check(ctx, "parts.semis")
    q1 = next(f for f in res.findings if f.where.get("refs") == ["Q1"])
    assert q1.severity == "error" and {"what": "Vmax of Q1 (p. 3)", "source": "proposed"} in q1.provenance
    res = run_check(ctx, "parts.dissipation")
    assert res.status == "fail" and res.data["rows"][0]["rated_w"] == 0.1


def test_a_changed_value_loses_its_citation():
    current = {"parts": {"Q1": {"v_rated": 55.0, "cite": {"v_rated": "p. 2"}, "proposed": ["v_rated"]}}}
    out, errors = merge(current, {"parts": {"Q1": {"v_rated": 60}}})
    assert not errors and out["parts"]["Q1"] == {"v_rated": 60}


def test_the_command(load, capsys):
    folder, _ = load
    assert main(["import-datasheets", str(folder)]) == 0
    assert "marked as proposed" in capsys.readouterr().out
    assert main(["import-datasheets", str(folder), "--dir", str(folder / "nothing")]) == 2


def test_a_value_of_a_symbol_field_is_the_users(load):
    """A theta_jc of Cuprum_ThetaJC is not written over by an import, and the symbol fields of the mechanics and rating keys
    are protected from a proposed change as the thermal ones are."""
    folder, _ = load
    part = load_env(folder)[2].inferred.parts["Q1"]
    part.theta_jc = Value(0.5, "field", "field Cuprum_ThetaJC")
    assert datasheets._schematic_has(part, "theta_jc") == 0.5
    state = Session.open(folder).state
    state.netlist.components["Q1"].fields.update({"Cuprum_Height": "4.5 mm", "Cuprum_Vmax": "80"})
    state.inferred.parts["Q1"].fields["Cuprum_Vmax"] = "80"
    state.inferred.parts["Q1"].rated_volts = Value(80, "field", "field Cuprum_Vmax")
    assert {("parts", "Q1", "height_mm"), ("parts", "Q1", "v_rated")} <= state.field_values()
