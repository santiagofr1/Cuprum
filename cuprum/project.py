"""Locate the files of a KiCad project."""
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


SNAPSHOT = ".cuprum"                  # a board and its netlist in one file, see ingest/snapshot.py


class ProjectError(Exception):
    pass


@dataclass
class Project:
    dir: Path
    name: str
    pro: Optional[Path]
    pcb: Path
    sch: Optional[Path]

    @property
    def is_snapshot(self):
        """Opened from a snapshot: `pcb` is that file and there are no KiCad files to work with."""
        return self.pcb.suffix == SNAPSHOT


def find_project(arg) -> Project:
    from .roots import ensure_inside
    p = ensure_inside(arg)
    if not p.exists():
        raise ProjectError(f"Does not exist: {p}")
    if p.is_file():
        if p.suffix == SNAPSHOT:
            return Project(p.parent, p.stem, None, p, None)
        if p.suffix not in (".kicad_pro", ".kicad_pcb"):
            raise ProjectError(f"Expected a .kicad_pro, .kicad_pcb or {SNAPSHOT} file: {p}")
        folder, stem = p.parent, p.stem
    else:
        folder = p
        pros = sorted(folder.glob("*.kicad_pro"))
        if len(pros) > 1:
            names = ", ".join(x.name for x in pros)
            raise ProjectError(f"The folder has several projects ({names}). Pick one: <folder>/<name>.kicad_pro")
        if pros:
            stem = pros[0].stem
        else:
            pcbs = sorted(folder.glob("*.kicad_pcb"))
            if not pcbs:
                raise ProjectError(f"No .kicad_pcb in {folder}")
            if len(pcbs) > 1:
                raise ProjectError("Several .kicad_pcb files: " + ", ".join(x.name for x in pcbs))
            stem = pcbs[0].stem
    pcb = folder / f"{stem}.kicad_pcb"
    if not pcb.exists():
        raise ProjectError(f"No {pcb.name} in {folder}")
    pro = folder / f"{stem}.kicad_pro"
    sch = folder / f"{stem}.kicad_sch"
    return Project(folder, stem, pro if pro.exists() else None, pcb, sch if sch.exists() else None)
