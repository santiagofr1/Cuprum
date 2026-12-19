"""What the reader asks of KiCad: the board with its zones filled, in the file format of the installed version."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

TIMEOUT_S = 900
CURRENT = re.compile(r"\(version 20260206\)")          # KiCad 10.0: files of this version need no conversion
KEEP, KEEP_BYTES = 4, 20_000_000        # boards whose filled text is kept in memory, and the largest one kept
_filled, _lock = {}, threading.Lock()

# Fill needs a DRC run in kicad-cli: with every test off it takes half the time and fills the same.
TESTS = """annular_width clearance connection_width copper_edge_clearance copper_sliver courtyards_overlap creepage diff_pair_gap_out_of_range
diff_pair_uncoupled_length_too_long drill_out_of_range duplicate_footprints extra_footprint footprint footprint_filters_mismatch
footprint_symbol_mismatch footprint_type_mismatch hole_clearance hole_near_hole hole_to_hole holes_co_located invalid_outline isolated_copper
item_on_disabled_layer items_not_allowed length_out_of_range lib_footprint_issues lib_footprint_mismatch malformed_courtyard
microvia_drill_out_of_range mirrored_text_on_front_layer missing_courtyard missing_footprint missing_tuning_profile net_conflict
nonmirrored_text_on_back_layer npth_inside_courtyard padstack pth_inside_courtyard shorting_items silk_edge_clearance silk_over_copper
silk_overlap skew_out_of_range solder_mask_bridge starved_thermal text_height text_on_edge_cuts text_thickness through_hole_pad_without_hole
too_many_vias track_angle track_dangling track_not_centered_on_via track_segment_length track_width tracks_crossing unconnected_items
unresolved_variable via_dangling zones_intersect""".split()


def _quiet_project(path):
    """Text of the project file (the net classes and clearances in it shape the zones) with the DRC tests off."""
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    try:
        data = json.loads(text) if text.strip() else {}
        settings = data.setdefault("board", {}).setdefault("design_settings", {})
        settings["rule_severities"] = {k: "ignore" for k in (*TESTS, *settings.get("rule_severities", {}))}
        return json.dumps(data)
    except (ValueError, AttributeError, TypeError):
        return text                     # KiCad decides what to do with it


def sources(path):
    """The files that decide what is read: the board, and the project and the rules, which shape its zones."""
    return path, path.with_suffix(".kicad_pro"), path.with_suffix(".kicad_dru")


def with_zones_filled(path):
    """Text of the board with its zones filled, kept for the next time the same files are read. Raises RuntimeError when KiCad
    cannot read the board. A KiCad 10 board without zones does not need KiCad."""
    digest = hashlib.sha256()
    for part in sources(path):
        data = part.read_bytes() if part == path or part.is_file() else b""
        digest.update(len(data).to_bytes(8, "big") + data)
        if part == path and b"(zone" not in data and CURRENT.search(data[:400].decode("utf-8", "replace")):
            return data.decode("utf-8", "replace")
    key = digest.digest()
    with _lock:
        if key in _filled:
            return _filled[key]
    text = _fill(path)
    if len(text) <= KEEP_BYTES:
        with _lock:
            _filled[key] = text
            while len(_filled) > KEEP:
                del _filled[next(iter(_filled))]
    return text


def _fill(path):
    """Works on a copy: the files of the user are never written."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "board.kicad_pcb"
        shutil.copyfile(path, copy)
        copy.with_suffix(".kicad_pro").write_text(_quiet_project(path.with_suffix(".kicad_pro")), encoding="utf-8")
        rules = path.with_suffix(".kicad_dru")
        if rules.is_file():
            shutil.copyfile(rules, copy.with_suffix(".kicad_dru"))
        try:
            p = subprocess.run(["kicad-cli", "pcb", "drc", "--refill-zones", "--save-board", "-o", str(Path(tmp) / "drc.rpt"), str(copy)],
                               capture_output=True, text=True, timeout=TIMEOUT_S)
        except FileNotFoundError:
            raise RuntimeError("kicad-cli was not found in PATH: it comes with KiCad 10 and Cuprum needs it to fill the zones") from None
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"kicad-cli did not fill the zones within {TIMEOUT_S} s") from None
        if p.returncode or "Saved board" not in p.stdout + p.stderr:
            said = (p.stdout + p.stderr).replace(str(tmp) + "/", "").strip().splitlines()
            raise RuntimeError("KiCad cannot read this board file" + (f": {said[-1]}" if said else ""))
        return copy.read_text(encoding="utf-8")
