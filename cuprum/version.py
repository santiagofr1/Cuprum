"""The version (one source: cuprum/__init__.py) and the commit it was built from. Light: no numpy, no pcbnew."""
import functools
import os
import subprocess
from pathlib import Path

from . import __version__


@functools.lru_cache(maxsize=1)
def git_commit():
    """Short hash of the Cuprum checkout (CUPRUM_COMMIT when set, as in the image), or 'unknown' (not a git checkout). Computed once."""
    if os.environ.get("CUPRUM_COMMIT"):
        return os.environ["CUPRUM_COMMIT"]
    try:
        p = subprocess.run(["git", "-C", str(Path(__file__).parent), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return p.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def version_line():
    """"Cuprum 0.1.0 (abc1234)"."""
    return f"Cuprum {__version__} ({git_commit()})"
