"""Runs stay within their budget of time and memory (measure.py). Only in the Docker image with CUPRUM_PERF=1, and alone: CI does it in a step of its own.

CUPRUM_PERF_OUT=<folder> keeps what was measured there, as perf.json, to follow it over time."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import measure  # noqa: E402

BUDGETS = json.loads(measure.BUDGETS.read_text())
alone = pytest.mark.skipif(os.environ.get("CUPRUM_PERF") != "1" or not measure.IN_IMAGE,
                           reason="times are measured in the Docker image, with CUPRUM_PERF=1 and nothing else running")


@pytest.fixture(scope="module")
def here():
    return measure.speed()


@pytest.fixture(scope="module")
def slower(here):
    print(f"\nthis computer: {here:.2f} s, the one of the budgets: {BUDGETS['speed_s']} s")
    return max(1.0, here / BUDGETS["speed_s"])


@alone
@pytest.mark.parametrize("board", measure.BOARDS)
def test_within_budget(board, here, slower):
    got = measure.measure(board)
    for mode, r in got.items():
        print(f"{board:10}{mode:11}{r['total_s']:7.2f} s  {r['memory_mb']:6} MB  {dict(sorted(r['checks'].items(), key=lambda x: -x[1])[:4])}")
    out = os.environ.get("CUPRUM_PERF_OUT")
    if out:
        path = Path(out) / "perf.json"
        data = json.loads(path.read_text()) if path.exists() else {"speed_s": round(here, 3), "boards": {}}
        data["boards"][board] = got
        path.write_text(json.dumps(data, indent=1))
    assert sum(([f for f in measure.problems(board, m, r, BUDGETS["boards"][board][m], slower)] for m, r in got.items()), []) == []


def test_going_over_is_a_problem():
    budget = {"total_s": 10.0, "memory_mb": 1000, "checks": {"a.b": 4.0}}
    got = lambda **kw: {"total_s": 11.9, "memory_mb": 1190, "checks": {"a.b": 4.9, "c.d": 0.5}} | kw
    over = lambda slower=1.0, mode="full", **kw: measure.problems("X", mode, got(**kw), budget, slower)
    assert over() == []
    assert len(over(total_s=12.1)) == len(over(memory_mb=1210)) == len(over(checks={"a.b": 5.2})) == len(over(checks={"new": 1.0})) == 1
    assert over(slower=1.5, total_s=17) == [] and len(over(slower=1.5, memory_mb=1210)) == 1          # a slow computer does not need more memory
    assert len(over(mode="quick")) == 1                                                             # 5 s at most, whatever the budget


def test_new_budgets_take_the_slowest_run():
    run = lambda total, **checks: {"speed_s": 0.4, "boards": {b: {m: {"total_s": total, "memory_mb": 100, "checks": checks} for m in measure.MODES}
                                                              for b in measure.BOARDS}}
    new = measure.new_budgets([run(10.0, a=2.0, b=0.1), run(12.0, a=1.0)])["boards"]["Load"]["full"]
    assert new == {"total_s": 13.8, "memory_mb": 115, "checks": {"a": 2.3}}


def test_every_board_has_a_budget():
    assert set(BUDGETS["boards"]) == set(measure.BOARDS) and all(set(b) == set(measure.MODES) for b in BUDGETS["boards"].values())
