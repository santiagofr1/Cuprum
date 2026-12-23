"""With `pytest -n N` (pytest-xdist) each worker keeps to its share of the cores: the numeric libraries would otherwise start
one thread per core in every worker."""
import atexit
import os
import shutil
import tempfile
import urllib.request

import pytest

from server_common import AUTH, TOKEN

# The image sets it (the server inside a container): tests run as a native install unless they set it themselves
os.environ.pop("CUPRUM_BIND", None)

if os.environ.get("PYTEST_XDIST_WORKER"):
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(name, str(max(1, (os.cpu_count() or 1) // workers)))

# Logs never go to the data folder of the person who runs the tests (programs the tests start inherit this).
os.environ["CUPRUM_DATA_DIR"] = tempfile.mkdtemp(prefix="cuprum-test-data-")
atexit.register(shutil.rmtree, os.environ["CUPRUM_DATA_DIR"], True)

# Never talk to a KiCad the person has open; test_kicad.py gives its own.
os.environ["CUPRUM_KICAD_SOCKET"] = "ipc:///nonexistent/kicad/api.sock"

# Runs stay in the process of the test, which may have replaced a check; test_engine.py asks for workers where it wants them.
os.environ["CUPRUM_JOBS"] = "1"

# The servers of the tests share one token, which urlopen sends; browsers get it from server_common.login().
os.environ["CUPRUM_TOKEN"] = TOKEN
_opener = urllib.request.build_opener()
_opener.addheaders += list(AUTH.items())
urllib.request.install_opener(_opener)

# Whole runs on Load, browsers and the reference tools: `pytest -m "not slow"` leaves them out.
SLOW = {"test_engine_runs", "test_erc", "test_heatsinks", "test_phase3", "test_phase5", "test_phase6", "test_run_selection",
        "test_ui_new", "test_ui_new_arrows", "test_ui_new_flows", "test_ui_new_grid",
        "test_ui_new_groups", "test_ui_new_interface", "test_ui_new_phase5", "test_ui_new_phase6",
        "test_ui_new_probe", "test_ui_new_report", "test_ui_new_resistance", "test_ui_new_review",
        "test_ui_new_setup", "test_ui_new_stackup", "test_ui_new_tree", "test_validation", "test_visual"}


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: whole runs, browsers and reference tools; CI runs them on pull requests and daily")


def pytest_collection_modifyitems(items):
    for item in items:
        if item.module.__name__ in SLOW or item.name == "test_load_full_run":
            item.add_marker(pytest.mark.slow)
