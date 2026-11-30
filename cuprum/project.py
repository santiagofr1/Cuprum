"""Locate the files of a KiCad project."""
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


class ProjectError(Exception):
    pass


@dataclass
class Project:
    dir: Path
    name: str
    pro: Optional[Path]
    pcb: Path
    sch: Optional[Path]


def find_project(arg) -> Project:
    p = Path(arg).expanduser().resolve()
    if not p.exists():
        raise ProjectError(f"No existe: {p}")
    if p.is_file():
        if p.suffix not in (".kicad_pro", ".kicad_pcb"):
            raise ProjectError(f"Se esperaba un .kicad_pro o .kicad_pcb: {p}")
        folder, stem = p.parent, p.stem
    else:
        folder = p
        pros = sorted(folder.glob("*.kicad_pro"))
        if len(pros) > 1:
            names = ", ".join(x.name for x in pros)
            raise ProjectError(f"La carpeta tiene varios proyectos ({names}). Indica uno: <carpeta>/<nombre>.kicad_pro")
        if pros:
            stem = pros[0].stem
        else:
            pcbs = sorted(folder.glob("*.kicad_pcb"))
            if not pcbs:
                raise ProjectError(f"No hay ningun .kicad_pcb en {folder}")
            if len(pcbs) > 1:
                raise ProjectError("Hay varios .kicad_pcb: " + ", ".join(x.name for x in pcbs))
            stem = pcbs[0].stem
    pcb = folder / f"{stem}.kicad_pcb"
    if not pcb.exists():
        raise ProjectError(f"No hay {pcb.name} en {folder}")
    pro = folder / f"{stem}.kicad_pro"
    sch = folder / f"{stem}.kicad_sch"
    return Project(folder, stem, pro if pro.exists() else None, pcb, sch if sch.exists() else None)
