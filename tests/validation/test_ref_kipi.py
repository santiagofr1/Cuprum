"""kipi.py against the source of KiPI (https://github.com/drewsum/KiPI, checked at v1.0.3) and its own setup files.
Set CUPRUM_KIPI_REPO to a clone of it; KiPI is only read, not imported."""
import ast
import os
from pathlib import Path

import pytest
import yaml

from cuprum import kipi

REPO = os.environ.get("CUPRUM_KIPI_REPO")
pytestmark = pytest.mark.skipif(not REPO, reason="CUPRUM_KIPI_REPO is not set")


def fields(tree, name):
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
    return {n.target.id for n in cls.body if isinstance(n, ast.AnnAssign)}


def test_every_key_of_the_format_is_known():
    tree = ast.parse((Path(REPO) / "kipi/dc/pi/model.py").read_text())
    assert fields(tree, "Vrm") == kipi.VRM_USED | set(kipi.VRM_UNUSED)
    assert fields(tree, "Load") == (kipi.LOAD_USED | set(kipi.LOAD_UNUSED)) - {"tolerance_pct"}        # before 0.9
    assert fields(tree, "DcLink") - {"bias_a", "temp_c"} == (kipi.LINK_USED | set(kipi.LINK_UNUSED)) - {"diode_vf"}
    assert fields(tree, "PISetup") - {"legacy_laminate_k"} | {"format_version"} == kipi.TOP


def test_the_setups_of_kipi_are_read():
    found = sorted(Path(REPO).glob("**/*kipi-setup*.yml"))
    assert found
    for path in found:
        assert kipi.read_setup(path)["vrms"] == yaml.safe_load(path.read_text())["vrms"]
