"""One toml and one results folder per project, also when a folder holds several (synthetic boards in tmp_path)."""
import tomllib

from pcb_text import write_board

from boards_common import save_settings  # noqa: E402
from cuprum import config  # noqa: E402
from cuprum.checks import all_checks  # noqa: E402
from cuprum.project import find_project  # noqa: E402
from cuprum.results import latest  # noqa: E402
from cuprum.runner import run_all  # noqa: E402
from cuprum.session import Session  # noqa: E402


def make_project(folder, name):
    folder.mkdir(exist_ok=True)
    write_board(folder / f"{name}.kicad_pcb")
    return folder / f"{name}.kicad_pro"


def opened(path):
    store = Session.open(find_project(path))
    return store


def save(store, ambient):
    result, errors = save_settings(store, {"environment": {"ambient_c": ambient}})
    assert not errors
    return result


def ambient(store):
    return store.settings().to_dict()["environment"]["ambient_c"]["value"]


def run(store, monkeypatch):
    history = [c for c in all_checks() if c.id == "history.changes"]
    monkeypatch.setattr("cuprum.checks.all_checks", lambda: history)
    return run_all(store.project, store.state.run_input())


def test_single_project_keeps_the_plain_names(tmp_path, monkeypatch):
    store = opened(make_project(tmp_path / "one", "A"))
    assert save(store, 31)["toml_path"] == str(tmp_path / "one" / "cuprum.toml")
    run(store, monkeypatch)
    assert (tmp_path / "one" / "cuprum-results" / "latest").exists()
    assert list((tmp_path / "one" / "cuprum-results").glob("*/report.html"))
    assert not (tmp_path / "one" / "A.cuprum.toml").exists()


def test_two_projects_in_one_folder_are_independent(tmp_path, monkeypatch):
    folder = tmp_path / "two"
    pro_a, pro_b = make_project(folder, "A"), make_project(folder, "B")
    a, b = opened(pro_a), opened(pro_b)
    assert save(a, 31)["toml_path"] == str(folder / "A.cuprum.toml")
    save(b, 45)
    assert ambient(a) == 31 and ambient(b) == 45 and not (folder / "cuprum.toml").exists()
    res_a = run(a, monkeypatch)
    res_b = run(b, monkeypatch)
    assert "no earlier run" in res_b["checks"][0]["summary"]                    # B does not compare with A's run
    for name, res in (("A", res_a), ("B", res_b)):
        assert (folder / "cuprum-results" / name / "latest").exists()
        assert list((folder / "cuprum-results" / name).glob("2*/report.html"))
        assert res["project"] == name and name.encode() in latest(find_project(folder / f"{name}.kicad_pro"))
    assert not (folder / "cuprum-results" / "latest").exists()
    assert a.report() != b.report()


def test_shared_folder_reads_cuprum_toml_until_saved(tmp_path):
    folder = tmp_path / "old"
    pro_a = make_project(folder, "A")
    save(opened(pro_a), 33)                                                     # written while A was alone
    pro_b = make_project(folder, "B")
    a, b = opened(pro_a), opened(pro_b)
    assert ambient(a) == 33 and ambient(b) == 33
    save(a, 50)
    assert ambient(a) == 50 and ambient(b) == 33
    assert tomllib.loads((folder / "cuprum.toml").read_text())["environment"]["ambient_c"] == 33
    for f in (pro_b, folder / "B.kicad_pcb"):                                   # A is alone again and keeps its own file
        f.unlink()
    assert config.toml_path(find_project(pro_a)) == folder / "A.cuprum.toml" and ambient(opened(pro_a)) == 50


def test_each_folder_gets_its_own_toml(tmp_path):
    for name, value in (("A", 21), ("B", 22)):
        save(opened(make_project(tmp_path / name, name)), value)
    for name, value in (("A", 21), ("B", 22)):
        assert tomllib.loads((tmp_path / name / "cuprum.toml").read_text())["environment"]["ambient_c"] == value
