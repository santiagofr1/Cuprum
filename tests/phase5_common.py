"""Shared by the phase 5 tests: the Potencia configuration, the old tool's numbers and the tmp-copy helpers."""
import os
import shutil
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
BOARDS = Path(os.environ.get("CUPRUM_BOARDS", "~/Git/cargaelectronica")).expanduser()
SHOTS = Path(os.environ.get("CUPRUM_SHOTS", "/tmp/claude-1000/-home-santiago/e1b249d1-09a1-4f88-aa28-1d1911ea6819/scratchpad"))
need_boards = pytest.mark.skipif(not (BOARDS / "Potencia" / "Potencia.kicad_pcb").exists(), reason="boards not found")

# Printed by the old tool (reads, writes nothing):
#   ~/.local/src/autorouters/venv/bin/python ~/Git/cargaelectronica/Verificacion/termico.py \
#       ~/Git/cargaelectronica/Potencia/Potencia.kicad_pcb ~/Git/cargaelectronica/Verificacion/config_potencia.py
# h = 10 W/m2K on both faces, no radiation, no copper loss, copper 70 um, ambient 30 C: board temperature under each part.
OLD_T = {"R5": 57.4, "R41": 56.8, "D10": 56.0, "U16": 52.9, "Q3": 50.7, "L1": 50.2, "U5": 47.8}
OLD_HOTTEST = 57.4

TOML5 = """\
[environment]
ambient_c = 30
copper_um = { "F.Cu" = 70, "B.Cu" = 70 }

[nets."/V_Load"]
v_max = 60

[nets."+12V"]
v_max = 12

[[currents]]
name = "V_Load"
net = "/V_Load"
scenario = "full load"
injections = [ { pad = "J1.2", amps = 14.5 }, { pad = "Q1.2", amps = -7.25 }, { pad = "Q2.2", amps = -7.25 } ]

[[currents]]
name = "SP1"
net = "/SP1"
scenario = "full load"
injections = [ { pad = "Q1.3", amps = 7.25 }, { pad = "R5.1", amps = -7.25 } ]

[[currents]]
name = "SP2"
net = "/SP2"
scenario = "full load"
injections = [ { pad = "Q2.3", amps = 7.25 }, { pad = "R41.1", amps = -7.25 } ]

[[currents]]
name = "GND return"
net = "GND"
scenario = "full load"
fault_amps = 30
injections = [ { pad = "J1.3", amps = -14.5 }, { pad = "R5.2", amps = 7.25 }, { pad = "R41.2", amps = 7.25 } ]

[parts.D10]
power_w = 0.675
theta_jb = 17

[parts.U16]
power_w = 0.25
theta_jb = 10

[parts.L1]
power_w = 0.05

[parts.Q3]
power_w = 0.03
theta_jb = 100

[parts.U5]
power_w = 0.017
theta_jb = 15

[parts.Q1]
heatsink = true

[parts.Q2]
heatsink = true
"""
# Q1/Q2 dissipate on a heatsink; Q1 gets a SOA line that 7.25 A at 59 V is outside of, Q2 one it is inside of.
TOML5_SOA = TOML5.replace("[parts.Q1]\nheatsink = true\n", "[parts.Q1]\nheatsink = true\npower_w = 12\nsoa = [[1, 60], [10, 6], [60, 0.5]]\n") \
    .replace("[parts.Q2]\nheatsink = true\n", "[parts.Q2]\nheatsink = true\npower_w = 12\nsoa = [[1, 100], [100, 50]]\n") \
    + '\n[nets."/SP1"]\nv_max = 1\n\n[nets."/SP2"]\nv_max = 1\n'



def make_env(tmp_path, toml, boards=BOARDS):
    from cuprum.board import board_facts, load_board
    from cuprum.infer import infer
    from cuprum.project import find_project
    from cuprum.runner import RunInput, make_context
    from cuprum.schematic import load_netlist
    folder = tmp_path / "Potencia"
    shutil.copytree(boards / "Potencia", folder, ignore=shutil.ignore_patterns("*-backups", "fp-info-cache", "*.lck", "cuprum.toml", "cuprum-results"))
    (folder / "cuprum.toml").write_text(toml)
    project = find_project(folder)
    board = load_board(project.pcb)
    facts = board_facts(project, board)
    nl = load_netlist(project)
    inp = RunInput(board, facts, nl, infer(project, facts, nl))
    return project, inp, make_context(project, inp)


def check(ctx, cid):
    from cuprum.checks import all_checks
    t = time.time()
    res = next(c for c in all_checks() if c.id == cid).run(ctx)
    print(f"\n{cid}: {res.status} in {time.time() - t:.2f}s - {res.summary}")
    for f in res.findings[:12]:
        print(f"   {f.severity}: {f.message[:200]}")
    return res


