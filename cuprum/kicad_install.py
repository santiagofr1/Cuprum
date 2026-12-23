"""`cuprum plugin install`: copy kicad_plugin/ into KiCad's plugins folder, with the Python that runs this Cuprum."""
import json
import os
import shutil
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "kicad_plugin"
NAME = "com.github.santiagofr1.cuprum"              # the identifier in plugin.json
KICAD = "10.0"
NEXT = """In KiCad:
  1. Preferences > Plugins: tick "Enable KiCad API" (a Python interpreter must be set there).
  2. Restart KiCad. The first start prepares the plugin's Python environment, which needs the network.
  3. In the PCB editor, press "Check with Cuprum" in the top toolbar.
Run this again after moving or reinstalling Cuprum."""


def plugins_dir():
    """Where KiCad 10 looks for the plugins of this user."""
    documents = os.environ.get("KICAD_DOCUMENTS_HOME")
    if not documents:
        if os.name == "nt" or sys.platform == "darwin":
            documents = Path.home() / "Documents" / "KiCad"
        else:
            documents = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "kicad"
        return Path(documents) / KICAD / "plugins"
    return Path(documents) / "kicad" / KICAD / "plugins"


def install(folder=None):
    """Returns the folder of the plugin. Raises ValueError or OSError."""
    if os.environ.get("CUPRUM_BIND"):
        raise ValueError("Cuprum in a container cannot install into the KiCad of the computer: run it natively "
                         "(./cuprum.sh plugin install)")
    if not (SOURCE / "plugin.json").is_file():
        raise ValueError("this installation of Cuprum does not include the plugin: run it from its git folder")
    target = Path(folder or plugins_dir()) / NAME
    shutil.copytree(SOURCE, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    command = {"python": sys.executable, "path": str(SOURCE.parent)}
    (target / "cuprum.json").write_text(json.dumps(command, indent=1) + "\n", encoding="utf-8")
    return target
