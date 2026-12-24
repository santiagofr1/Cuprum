"""The settings schema and cuprum.toml: migration of older files, edits that keep what a person wrote, proposed values (#68)."""
import json
import threading
import tomllib
from pathlib import Path

import pytest
from mini_board import write_mini

from boards_common import save_settings
from cuprum import config
from cuprum.model import settings, settings_file
from cuprum.project import find_project
from cuprum.api.http import make_server
from cuprum.session import Session
from server_common import login

BOARD_FILES = sorted((Path(__file__).parent / "boards").glob("*/cuprum.toml"))

# every key of the schema, as a file of before `schema` existed
EVERYTHING = '''# a file that uses every key

[environment]
ambient_c = 30
airflow = "forced"
air_speed_ms = 1.5
copper_rise_c = 10
fab = "jlcpcb"
copper_um = { "F.Cu" = 70, "B.Cu" = 35 }
plane_edge_mm = 0.8
stitch_mm = 2
stub_mm = 1
pair_mismatch_mm = 0.15
pair_uncoupled_mm = 3
sense_area_mm = 1.5
return_offset_mv = 5
return_offset_pct = 0.5
proposed = ["ambient_c", "copper_um", "stitch_mm"]

[corners]
copper_tolerance_pct = 10
ambient_max_c = 60
current_factor = 1.5
resistivity_factor = 1.1
proposed = ["ambient_max_c"]

[nets."/A"]
kind = "power"
v_max = 48
v_min = 40
moves_with = "/B"
pair = "/C"
proposed = ["v_max"]

[[currents]]
name = "full"
net = "/A"
injections = [ { pad = "J1.1", amps = 2 }, { x = 1.0, y = 2.0, layer = "B.Cu", amps = -2 } ]
fault_amps = 20
scenario = "hot"
proposed = ["injections", "fault_amps"]

[parts.R1]
power_w = 1.5
heatsink = true
theta_jb = 3
theta_jc = 0.5
theta_cs = 0.4
sink = "main"
t_max_c = 125
sense_ref = "J1.2"
soa = [[1, 60], [10, 6]]
proposed = ["power_w", "sense_ref"]

[heatsinks.main]
theta_sa = 2
proposed = ["theta_sa"]

[insulation]
pollution_degree = 2
material_group = "IIIa"
altitude_m = 2000
overvoltage_category = "II"
mains_v = 230
proposed = ["altitude_m"]

[barriers.mains]
a = ["/A"]
b = ["/B"]
insulation = "reinforced"
working_v_rms = 250
working_v_peak = 354
transient_v = 2500
proposed = ["insulation"]

[sources.input]
supply = ["J1.1"]
ground = ["J1.2"]
volts = 12
proposed = ["volts"]

[regulators.U1]
type = "switching"
input = ["U1.2"]
output = ["L1.2"]
ground = ["U1.4", "U1.9"]
output_ground = ["U1.4"]
volts = 5
efficiency = 0.9
quiescent_a = 0.01
proposed = ["efficiency"]

[loads.logic]
supply = ["J2.1"]
ground = ["J2.2"]
amps = { idle = 0.1, full = 1.5 }
proposed = ["amps"]

[[accept]]
rule = "some.rule"
ref = "R1"
net = "/A"
reason = "measured"

[[accept]]
id = "abc"
reason = "known"

[run]
checks = ["integrity.drc"]
jobs = 2
memory_gb = 1.5
keep = 5
mesh = "grid"
'''

HAND = '''# Bench supply. Do not lower the ambient.

# the shed gets hot
[environment]
ambient_c = 45.0      # summer
my_note = "kept"

# the output
[nets."/OUT"]
v_max = 12            # from the datasheet
kind = "power"

[nets."/SW"]
v_max = 30

[[currents]]          # measured
name = "full load"
net = "/OUT"
injections = [
  # in at the connector
  { pad = "J1.1", amps = 2 },
  { pad = "J2.1", amps = -2 },   # out
]

[parts.R1]
power_w = 1
'''


def read(text):
    return config.declared_from_dict(tomllib.loads(text))


def keys_of(value, path=()):
    if isinstance(value, dict):
        for k, v in value.items():
            yield path + (k,)
            yield from keys_of(v, path + (k,))
    elif isinstance(value, list):
        for v in value:
            yield from keys_of(v, path)


@pytest.mark.parametrize("text", [EVERYTHING, *(p.read_text().replace("schema = 1\n\n", "") for p in BOARD_FILES)],
                         ids=["every-key", *(p.parent.name for p in BOARD_FILES)])
def test_migration_keeps_the_declared_values(tmp_path, text):
    path = tmp_path / "cuprum.toml"
    path.write_text(text)
    before = read(text)
    after = config.load_toml(path)
    assert after == before and after.to_dict() == before.to_dict()
    new = path.read_text()
    assert tomllib.loads(new) == tomllib.loads(text) | {"schema": 1}
    assert [line for line in new.splitlines() if line and line != "schema = 1"] == [line for line in text.splitlines() if line]
    assert (tmp_path / "cuprum.toml.v0.bak").read_text() == text


def test_boards_of_the_repository_are_current():
    assert BOARD_FILES and all(tomllib.loads(p.read_text())["schema"] == settings.SCHEMA for p in BOARD_FILES)


def test_backup_is_made_once_and_never_overwritten(tmp_path):
    path, bak = tmp_path / "cuprum.toml", tmp_path / "cuprum.toml.v0.bak"
    path.write_text("[environment]\nambient_c = 40\n")
    config.load_toml(path)
    migrated = path.stat().st_mtime_ns
    config.load_toml(path)
    assert path.stat().st_mtime_ns == migrated and bak.read_text() == "[environment]\nambient_c = 40\n"
    path.write_text("[environment]\nambient_c = 41\n")             # an old file put back
    assert config.load_toml(path).environment.ambient_c == 41 and "schema = 1" in path.read_text()
    assert bak.read_text() == "[environment]\nambient_c = 40\n"


def test_read_only_folder_still_opens(tmp_path, monkeypatch):
    def refused(*a, **k):
        raise PermissionError("read-only")
    path = tmp_path / "cuprum.toml"
    path.write_text("[environment]\nambient_c = 40\n")
    monkeypatch.setattr(settings_file, "write_atomic", refused)
    assert config.load_toml(path).environment.ambient_c == 40
    assert path.read_text() == "[environment]\nambient_c = 40\n"


def test_newer_schema_is_refused_and_left_alone(tmp_path):
    path = tmp_path / "cuprum.toml"
    text = "schema = 2\n[environment]\nambient_c = 40\n"
    path.write_text(text)
    with pytest.raises(settings_file.SettingsError, match="schema 2.*update Cuprum"):
        config.load_toml(path)
    with pytest.raises(settings_file.SettingsError):
        config.save_toml(path, config.Declared(), "x")
    assert path.read_text() == text and list(tmp_path.iterdir()) == [path]


def test_nonsense_still_opens_and_stays(tmp_path):
    path = tmp_path / "cuprum.toml"
    path.write_text('schema = "old"\nextra = 1\n[corners]\ncurrent_factor = 99\n[run]\njobs = 0\nother = 2\n'
                    '[environment]\nambient_c = nan\nproposed = "all"\n')
    d = config.load_toml(path)
    assert d.corners == {} and d.run == {} and d.environment.proposed == []
    d.environment.fab = "pcbway"
    config.save_toml(path, d, "x")
    data = tomllib.loads(path.read_text())
    assert data["schema"] == 1 and data["extra"] == 1 and data["corners"] == {"current_factor": 99}
    assert data["run"] == {"jobs": 0, "other": 2} and data["environment"]["fab"] == "pcbway"


def saved(tmp_path, text, change):
    path = tmp_path / "cuprum.toml"
    path.write_text("schema = 1\n\n" + text)
    d = config.load_toml(path)
    change(d)
    config.save_toml(path, d, "x")
    assert config.load_toml(path).to_dict() == d.to_dict()
    return path.read_text().removeprefix("schema = 1\n\n")


def test_saving_without_changes_leaves_every_byte(tmp_path):
    assert saved(tmp_path, HAND, lambda d: None) == HAND


def test_only_changed_values_change(tmp_path):
    def change(d):
        d.nets["/OUT"].v_max = 15
        d.currents[0].injections = [{"pad": "J1.1", "amps": 3}, {"pad": "J2.1", "amps": -3}]
    expected = HAND.replace("v_max = 12 ", "v_max = 15 ").replace('"J1.1", amps = 2', '"J1.1", amps = 3') \
        .replace('"J2.1", amps = -2', '"J2.1", amps = -3')
    assert saved(tmp_path, HAND, change) == expected


def test_added_and_removed_entries(tmp_path):
    def change(d):
        del d.nets["/SW"], d.parts["R1"]
        d.environment.ambient_c = None
        d.environment.fab = "jlcpcb"
        d.nets["/NEW"] = settings.NetSettings(v_max=5)
        d.currents.append(settings.CurrentCase("idle", "/OUT", [{"pad": "J1.1", "amps": 1}, {"pad": "J2.1", "amps": -1}]))
    text = saved(tmp_path, HAND, change)
    for kept in ("# Bench supply", "# the shed gets hot", 'my_note = "kept"', "# the output", "# from the datasheet", "# measured",
                 "# in at the connector", "# out"):
        assert kept in text
    for gone in ("ambient_c", "/SW", "parts.R1"):
        assert gone not in text
    assert 'fab = "jlcpcb"' in text and '[nets."/NEW"]\nv_max = 5' in text and 'name = "idle"' in text
    assert text.index("/OUT") < text.index('name = "full load"') < text.index('name = "idle"')

    def drop_first(d):
        del d.currents[0]
    assert "full load" not in saved(tmp_path, text.replace("schema = 1\n\n", ""), drop_first)


def test_marks_in_any_order(tmp_path):
    def change(d):
        d.parts["R1"].sink, d.parts["R1"].proposed = "main", ["sink", "power_w"]
    assert 'proposed = ["sink", "power_w"]' in saved(tmp_path, HAND, change)


def test_cases_are_matched_by_name(tmp_path):
    two = ('[[currents]]\nname = "a"  # first\nnet = "/A"\ninjections = []\n\n'
           '# about b\n[[currents]]\nname = "b"\nnet = "/B"\ninjections = []\n')

    def swap(d):
        d.currents.reverse()
    text = saved(tmp_path, two, swap)
    assert text.index('# about b\n[[currents]]\nname = "b"') < text.index('name = "a"  # first')


@pytest.mark.parametrize("text", ['nets = { "/A" = { v_max = 1 } }\n', 'nets."/A".v_max = 1\n',
                                  '[environment]\nambient_c = 1\n[environment.copper_um]\n"F.Cu" = 35\n',
                                  '[[currents]]\nname = "a"\nnet = "/A"\n[[currents.injections]]\npad = "J1.1"\namps = 1\n',
                                  'currents = [ { name = "a", net = "/A", injections = [] } ]\n',
                                  '[environment]\r\nambient_c = 1\r\n'])
def test_other_ways_of_writing_the_file(tmp_path, text):
    def change(d):
        d.nets["/B"] = settings.NetSettings(v_max=2)
        d.environment.copper_um = {"F.Cu": 70, "B.Cu": 35}
        if d.currents:
            d.currents[0].injections = [{"pad": "J1.1", "amps": 2}]
    saved(tmp_path, text, change)


def test_multiline_values_are_not_taken_for_headers(tmp_path):
    text = '[parts.Q1]\nsoa = [\n  # volts, amps\n  [1, 60],\n  [10, 6]\n]\nsink = """\n[main]\n# x\n"""\n'

    def change(d):
        d.parts["Q1"].power_w = 2
    out = saved(tmp_path, text, change)
    assert "# volts, amps" in out and out.startswith(text)


def test_proposed_round_trip_and_provenance(tmp_path):
    project = find_project(write_mini(tmp_path / "Mini"))
    store = Session.open(project)
    net = next(n for n in store.state.facts["nets"] if n)
    path = project.dir / "cuprum.toml"
    path.write_text(f'[environment]\nambient_c = 40  # agent\nproposed = ["ambient_c"]\n\n'
                    f'[corners]\ncurrent_factor = 2\nproposed = ["current_factor"]\n\n'
                    f'[nets."{net}"]\nv_max = 9\nkind = "power"\nproposed = ["v_max"]\n')
    m = store.settings().to_dict()
    assert m["toml_revision"] == config.toml_revision(project) and "schema = 1" in path.read_text()   # of the migrated file
    row = next(n for n in m["nets"] if n["name"] == net)
    assert (row["v_max"]["source"], row["kind"]["source"], row["v_max"]["value"]) == ("proposed", "declared", 9)
    assert "not confirmed" in row["v_max"]["why"]
    assert m["environment"]["ambient_c"]["source"] == m["corners"]["current_factor"]["source"] == "proposed"
    assert m["declared"]["nets"][net]["proposed"] == ["v_max"]

    body = dict(m["declared"], base_revision=m["toml_revision"])           # saving as it came keeps every mark
    before = path.read_text()
    out, errors = save_settings(store, body)
    assert not errors and path.read_text() == before

    body = json.loads(json.dumps(out["declared"]))
    del body["environment"]["proposed"]                                    # confirmed without changing it
    body["nets"][net]["v_max"] = 10                                        # changed
    del body["nets"][net]["proposed"]
    out, errors = save_settings(store, body)
    text = path.read_text()
    assert not errors and out["environment"]["ambient_c"]["source"] == "declared" and "# agent" in text
    assert tomllib.loads(text)["corners"]["proposed"] == ["current_factor"] and "proposed" not in tomllib.loads(text)["environment"]


def test_save_refuses_unknown_fields_and_bad_marks():
    ctx = config.Ctx(["/A"], ["F.Cu"], {}.get, None)
    _, errors = config.validate({"nets": {"/A": {"v_max": 1, "vmax": 2, "proposed": ["vmax"]}}, "run": {}, "schema": 1,
                                 "currents": [{"name": "a", "net": "/A", "typo": 1, "injections": []}]}, ctx)
    assert [e["path"] for e in errors] == ["run", "schema", 'nets."/A".vmax', 'nets."/A".proposed', "currents[0].typo",
                                           "currents[0].injections"]


def test_json_schema_covers_every_key():
    schema = settings.json_schema()
    defs = schema["$defs"]
    described = set()

    def walk(node, path):
        if "$ref" in node:
            node = defs[node["$ref"].rsplit("/", 1)[1]]
        for k, v in node.get("properties", {}).items():
            described.add(path + (k,))
            assert v.get("description") or "$ref" in v, path + (k,)
            walk(v, path + (k,))
        if "items" in node:
            walk(node["items"], path)
        if isinstance(node.get("additionalProperties"), dict):
            walk(node["additionalProperties"], path + ("*",))
    walk(schema, ())
    used = set()
    for path in keys_of(tomllib.loads(EVERYTHING) | {"schema": 1}):
        if path[:2] == ("loads", "logic") and "amps" in path[2:-1]:
            continue                        # scenario names are free
        if path[0] in ("nets", "parts", "heatsinks", "barriers", *settings.TREE) and len(path) > 1:
            path = (path[0], "*", *path[2:])
        if path[-1] != "*" and "copper_um" not in path[:-1]:
            used.add(path)
    assert used <= described, used - described
    json.dumps(schema)


def test_web_shows_confirms_and_keeps_proposed_values(tmp_path, monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    from ui_new_common import ready, tab
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    project = find_project(write_mini(tmp_path / "Mini"))
    path = project.dir / "cuprum.toml"
    path.write_text('[environment]\nambient_c = 40\ncopper_rise_c = 15\nfab = "pcbway"\n'
                    'proposed = ["ambient_c", "copper_rise_c", "fab"]\n')
    store = Session.open(project)
    srv = make_server(store, 8897)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            page.goto(login(f"http://127.0.0.1:{srv.server_address[1]}"))
            ready(page, 60000)
            tab(page, "Environment")
            ring = lambda key: page.locator(f"[data-path='environment.{key}']")
            source = lambda key: ring(key).locator("[data-source]").first.get_attribute("data-source")
            for key in ("ambient_c", "copper_rise_c", "fab"):
                assert source(key) == "proposed"
                assert ring(key).locator("button.confirm").is_visible()
            assert page.locator("#dirty.clean").count() == 1
            ring("ambient_c").locator("button.confirm").click()           # confirmed as it is
            ring("copper_rise_c").locator("input").fill("20")             # edited
            for key in ("ambient_c", "copper_rise_c"):
                assert source(key) == "declared"
                assert ring(key).locator("button.confirm").count() == 0
            assert page.locator("#dirty.dirty").count() == 1
            page.click("#save")
            page.wait_for_selector("#form-status.ok")
            assert source("fab") == "proposed"
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()
    env = tomllib.loads(path.read_text())["environment"]
    assert env == {"ambient_c": 40, "copper_rise_c": 20, "fab": "pcbway", "proposed": ["fab"]}
