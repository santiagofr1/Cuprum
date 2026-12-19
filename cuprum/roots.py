"""CUPRUM_ROOTS: the folders a container shares with Cuprum (os.pathsep separated). Without the variable nothing is limited."""
import os
from pathlib import Path

from .project import ProjectError

MESSAGE = "Outside the folders shared with the container"


class OutsideRoots(ProjectError):
    pass


def roots():
    """The shared folders, resolved ([] when CUPRUM_ROOTS is not set)."""
    return [Path(p).resolve() for p in os.environ.get("CUPRUM_ROOTS", "").split(os.pathsep) if p]


def is_inside(path):
    shared = roots()
    if not shared:
        return True
    p = Path(path).resolve()
    return any(p == r or r in p.parents for r in shared)


def ensure_inside(path):
    """The path resolved (symlinks and `..` followed); raises OutsideRoots when it is not inside a shared folder."""
    p = Path(path).expanduser().resolve()
    if not is_inside(p):
        raise OutsideRoots(MESSAGE)
    return p
