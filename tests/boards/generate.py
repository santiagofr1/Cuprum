"""Writes every test board: `python tests/boards/generate.py [--out DIR]` (default: the folder of this script)."""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from boardgen.cases import CASES  # noqa: E402
from boardgen.parts import FOOTPRINTS  # noqa: E402
from boardgen.project import write_libs  # noqa: E402
from boardgen.router import route  # noqa: E402
from boardgen.load import load  # noqa: E402


def all_projects(only=None):
    out = {name: fn() for name, fn in CASES.items() if only is None or name in only}
    for p in out.values():
        if p.autoroute:
            route(p)
    if only is None or "Load" in only:
        out["Load"] = load()
    return out


def generate(out, only=None):
    out = Path(out)
    projects = all_projects(only)
    names = set(FOOTPRINTS)
    for name, p in sorted(projects.items()):
        p.write(out)
        names |= {part.footprint for part in p.parts.values()}
    write_libs(out, names)
    return sorted(projects)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(HERE))
    print("\n".join(generate(ap.parse_args().out)))
