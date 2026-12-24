"""The process one user rule runs in. It gets the bytes that were hashed and checked against the trust of the user, and
imports the rule from them: nothing of cuprum_rules/ is read again, and no __pycache__ is looked at or written."""
import importlib
import importlib.abc
import importlib.util
import json
import os
import pickle
import signal
import sys
import traceback

from . import rules

PACKAGE = "cuprum_user_rules"


class Hashed(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The rule folder as a package whose modules come from memory, so `from . import _helpers` works."""

    def __init__(self, sources):
        self.sources = sources              # {module name: source text}

    def find_spec(self, fullname, path=None, target=None):
        package, _, name = fullname.partition(".")
        if package != PACKAGE or name and name not in self.sources:
            return None
        return importlib.util.spec_from_loader(fullname, self, is_package=not name)

    def get_source(self, fullname):
        return self.sources.get(fullname.partition(".")[2] or "__init__", "")

    def exec_module(self, module):
        name = module.__name__.partition(".")[2] or "__init__"
        # compiled from text: an encoding cookie cannot make it run something else than what was shown
        code = compile(self.get_source(module.__name__), f"cuprum_rules/{name}.py", "exec", dont_inherit=True)
        exec(code, module.__dict__)


def _number(value):
    return None if value is None else float(value)


def _text(value):
    return None if value is None else str(value)


def answer(sources, name, board):
    """{"findings": [...]}, {"skipped": why} or {"error": why, "traceback": text}."""
    sys.meta_path.insert(0, Hashed(sources))
    try:
        found = importlib.import_module(f"{PACKAGE}.{name}").check(board)
        if found is None:
            raise TypeError("check() returned nothing: return a list, empty when all is well")
        out = []
        for f in found:
            if not isinstance(f, rules.Finding) or f.severity not in ("error", "warning", "info"):
                raise TypeError(f"check() must return rules.Finding objects of severity error, warning or info, not {f!r}"[:500])
            out.append({"severity": f.severity, "message": str(f.message)[:2000], "net": _text(f.net), "ref": _text(f.ref),
                        "x": _number(f.x), "y": _number(f.y), "layer": _text(f.layer)})
        return {"findings": out}
    except rules.Skip as e:
        return {"skipped": str(e)[:2000]}
    except BaseException as e:              # SystemExit too: whatever ends the rule is its error
        return {"error": f"{type(e).__name__}: {e}"[:2000], "traceback": traceback.format_exc()[-8000:]}


def main(path):
    with open(path, "rb") as f:
        job = pickle.load(f)                # written by the parent in a folder of its own
    if hasattr(signal, "SIGALRM"):          # ends it even if Cuprum is gone
        signal.alarm(int(job["timeout"]) + 10)
    quiet = os.open(os.devnull, os.O_RDWR)  # what a rule prints is not Cuprum's output
    for fd in (0, 1, 2):
        os.dup2(quiet, fd)
    found = answer(job["sources"], job["name"], job["board"])
    with open(job["out"], "w", encoding="utf-8") as f:
        json.dump(found, f)
    os._exit(0)                             # threads the rule left behind do not hold it
