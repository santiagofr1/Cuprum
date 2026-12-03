"""Shared fixtures."""
import io
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

BOARDS = Path(os.environ.get("CUPRUM_BOARDS", "~/Git/cargaelectronica")).expanduser()
OLD_TOOL_REV = "f4ef4a6"  # revision of the boards on which the numbers of the old tools were read


@pytest.fixture(scope="session")
def old_boards(tmp_path_factory):
    """A folder with Potencia as of OLD_TOOL_REV, from `git archive`; skips when that revision is not available."""
    tar = subprocess.run(["git", "-C", str(BOARDS), "archive", OLD_TOOL_REV, "Potencia"], capture_output=True)
    if tar.returncode:
        pytest.skip(f"revision {OLD_TOOL_REV} of {BOARDS} not available")
    out = tmp_path_factory.mktemp("old_boards")
    with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as archive:
        archive.extractall(out, filter="data")
    return out
