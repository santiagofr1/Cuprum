"""The engine: what is kept, under which key, and that every check declares what it reads."""
import re
from pathlib import Path

import numpy as np
import pytest

from boards_common import copy_into, load_env
from cuprum.checks import Check, Finding, Result, all_checks
from cuprum.engine import codec, keys
from cuprum.engine.registry import ARTIFACTS, INPUTS, is_quick
from cuprum.engine.store import MISS, Store
from cuprum.runner import run_all
from mini_board import write_mini
from test_phase3 import TOML


def same(a, b):
    if isinstance(a, np.ndarray):
        return isinstance(b, np.ndarray) and a.dtype == b.dtype and np.array_equal(a, b, equal_nan=a.dtype.kind == "f")
    if isinstance(a, dict):
        return type(b) is dict and list(a) == list(b) and all(same(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)):
        return type(a) is type(b) and len(a) == len(b) and all(map(same, a, b))
    if hasattr(a, "__dict__"):
        return type(a) is type(b) and same(vars(a), vars(b))
    if isinstance(a, np.generic):
        a = a.item()                    # a number of numpy comes back as a plain one
    return (a == b or a != a and b != b) and type(a) is type(b)


# ---------------------------------------------------------------- codec and store
def test_codec_gives_back_what_it_took():
    value = {"a": [1, 2.5, None, True, "ñ", float("inf")], "t": (1, (2,)), "odd": {(1, "x"): 3, "$k": 4}, "raw": b"\x00\xff",
             "array": np.arange(12, dtype=np.float32).reshape(3, 4), "empty": np.zeros((0, 5), bool),
             "result": Result("warn", "s", [Finding("info", "m", {"x": 1.0})], [], {"n": 1})}
    assert same(codec.loads(codec.dumps(value)), value)


def test_codec_builds_only_its_own_classes():
    good = codec.dumps(Result("pass", "s"))
    with pytest.raises(KeyError):
        codec.loads(good.replace(b'"Result"', b'"Popen0"'))
    with pytest.raises(TypeError):
        codec.dumps({"f": Path("x")})
    with pytest.raises(ValueError):
        codec.loads(b"\x80\x04 a pickle")


def test_store(tmp_path):
    key, other = "a" * 64, "b" * 64
    store = Store(tmp_path / "results" / ".cache", create=False)
    assert not store.put(key, 1) and not (tmp_path / "results").exists()        # opening a project leaves nothing in it
    (tmp_path / "results").mkdir()
    assert store.put(key, [1, 2]) and store.get(key) == [1, 2] and store.get(other) is MISS
    path = store._path(key)
    path.write_bytes(path.read_bytes()[:-1] + b"?")
    path.write_bytes(b"damaged")
    assert store.get(key) is MISS and not path.exists()
    store.put(key, np.zeros(10)), store.put(other, np.zeros(10))
    store.prune(limit=store._path(other).stat().st_size)
    assert store.has(other) and not store.has(key)
    for bad in ("../x", "A" * 64):
        with pytest.raises(ValueError):
            store.has(bad)
    assert Store().get(key) is MISS and not Store().put(key, 1)


def test_keys_follow_the_files_of_the_project(tmp_path):
    from cuprum.project import find_project
    write_mini(tmp_path / "p")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "a.kicad_mod").write_text("(footprint a)")
    (tmp_path / "p" / "fp-lib-table").write_text('(fp_lib_table (lib (name "a")(type "KiCad")(uri "${KIPRJMOD}/../lib")(options "")(descr "")))')
    project = find_project(tmp_path / "p")
    first = keys.project_files(project)
    (tmp_path / "p" / "cuprum.toml").write_text("[environment]\nambient_c = 40\n")
    (tmp_path / "p" / "cuprum-results").mkdir()
    assert keys.project_files(project) == first                                  # ours: KiCad does not read them
    (tmp_path / "lib" / "a.kicad_mod").write_text("(footprint a2)")
    second = keys.project_files(project)
    assert second != first                                                       # a library next to the project
    (tmp_path / "p" / "Mini.kicad_dru").write_text("(version 1)")
    assert keys.project_files(project) not in (first, second)


# ---------------------------------------------------------------- declared inputs
@pytest.fixture(scope="module")
def load(tmp_path_factory):
    folder = copy_into(tmp_path_factory.mktemp("engine"), "Load", TOML)
    return folder, *load_env(folder)


def test_names_of_inputs_exist():
    for c in all_checks():
        assert c.cost in ("fast", "slow"), c.id
        assert c.inputs is None or set(c.inputs) <= set(INPUTS) | set(ARTIFACTS), c.id
        assert c.inputs is not None or c.id in ("circuit.sims", "history.changes"), c.id


@pytest.mark.parametrize("toml", [TOML, None], ids=["declared", "empty"])
def test_checks_read_what_they_declare(load, tmp_path, toml):
    """Each check alone, in a context of its own, so nothing another check read is hidden."""
    from cuprum.engine.executor import run_check
    from cuprum.runner import make_context
    folder, project, inp, _ctx = load
    text = (folder / "cuprum.toml").read_text()
    try:
        (folder / "cuprum.toml").write_text(toml or "")
        for c in all_checks():
            if c.inputs is None:
                continue
            ctx = make_context(project, inp, store=Store(tmp_path / ".cache"))
            run_check(c, ctx)
            assert ctx.reads <= set(c.inputs), c.id
    finally:
        (folder / "cuprum.toml").write_text(text)


def test_artifacts_come_back_the_same(load, tmp_path):
    from cuprum.runner import make_context
    _folder, project, inp, _ctx = load
    store = Store(tmp_path / ".cache")
    ctx, again = (make_context(project, inp, store=store) for _ in range(2))
    for name in ("dc", "sections", "thermal"):
        arg = ARTIFACTS[name].args(ctx)[0]
        assert same(ctx.artifact(name, arg), again.artifact(name, arg)), name
        assert ctx.artifact(name, arg) is not again.artifact(name, arg)


# ---------------------------------------------------------------- what runs again
@pytest.fixture
def counted(load, tmp_path, monkeypatch):
    """(run(**kw) -> ({check id: row}, names of what was solved), folder) on a project of its own."""
    from cuprum.solvers import dc, thermal_board
    folder = copy_into(tmp_path, "Load", TOML)
    solved = []
    real_dc, real_th = dc.solve, thermal_board.run_scenario
    monkeypatch.setattr(dc, "solve", lambda board, net, *a, **k: (k.get("temperature") is None and solved.append(net)) or real_dc(board, net, *a, **k))
    monkeypatch.setattr(thermal_board, "run_scenario", lambda name, *a, **k: solved.append("thermal") or real_th(name, *a, **k))

    def run(**kw):
        project, inp, _ = load_env(folder)
        solved.clear()
        res = run_all(project, inp, selected=[c.id for c in all_checks() if c.group in ("Current", "Voltage", "Thermal", "Parts")], **kw)
        return {r["id"]: r for r in res["checks"] if r["status"] != "notrun"}, list(solved)
    return run, folder


def test_only_what_changed_runs_again(counted):
    run, folder = counted
    first, solved = run()
    # GND twice: the case on the mesh, and on the grid for the current that passes under the sensing area (current.return)
    assert sorted(solved) == ["/SP1", "/SP2", "/V_Load", "GND", "GND", "thermal"] and not any(r["kept"] for r in first.values())
    second, solved = run()
    assert not solved and all(r["kept"] for i, r in second.items() if i != "history.changes")
    for i, r in first.items():
        assert i == "history.changes" or (r["status"], r["summary"], len(r["findings"])) == (second[i]["status"], second[i]["summary"], len(second[i]["findings"]))
    # a voltage: the checks of voltages, no solve
    toml = folder / "cuprum.toml"
    toml.write_text(TOML.replace("v_max = 60", "v_max = 48"))
    third, solved = run()
    assert not solved and third["current.density"]["kept"] and third["thermal.map"]["kept"] and not third["voltage.clearance"]["kept"]
    # the current of one case: its solve, and the temperature
    toml.write_text(TOML.replace('"Q1.3", amps = 7.25', '"Q1.3", amps = 7').replace('"R5.1", amps = -7.25', '"R5.1", amps = -7'))
    fourth, solved = run()
    assert sorted(solved) == ["/SP1", "thermal"] and not fourth["current.density"]["kept"] and fourth["voltage.clearance"]["kept"]      # as in the first run
    # copper of one net: its solve, and the temperature, which looks at the whole board
    toml.write_text(TOML)
    pcb = folder / "Load.kicad_pcb"
    text = pcb.read_text()
    segment = re.search(r'\(segment\b(?:(?!\(segment\b).)*?\(width ([\d.]+)\)(?:(?!\(segment\b).)*?\(net "/SP2"\)', text, re.S)
    pcb.write_text(text[:segment.start(1)] + str(float(segment[1]) * 0.9) + text[segment.end(1):])
    _rows, solved = run()
    assert "/SP2" in solved and "thermal" in solved and "/SP1" not in solved


def test_quick_mode(load):
    _folder, project, inp, _ctx = load
    quick = {c.id for c in all_checks() if is_quick(c)}
    assert "voltage.clearance" in quick and not quick & {"current.density", "thermal.junction", "integrity.drc", "assembly.courtyards", "circuit.sims"}
    rows = {r["id"]: r for r in run_all(project, inp, mode="quick")["checks"]}
    assert {i for i, r in rows.items() if r["status"] != "notrun"} == quick | {"history.changes"}
    assert rows["current.density"]["summary"] == "Not part of the quick run"


def test_an_input_that_is_not_declared_is_not_kept(load, tmp_path, monkeypatch):
    _folder, project, inp, _ctx = load
    calls = []
    sly = Check("assembly.sly", "Assembly", "Sly", [], lambda ctx: calls.append(ctx.board) or Result("pass", "ok"), inputs=("netlist",))
    slow = Check("assembly.late", "Assembly", "Late", [], lambda ctx: calls.append(1) or Result("skipped", "timeout", data={"try_again": True}), inputs=())
    monkeypatch.setattr("cuprum.runner.all_checks", lambda: [sly, slow])
    for _ in range(2):
        run_all(project, inp)
    assert len(calls) == 4
