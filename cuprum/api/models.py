"""The shapes of what the HTTP API takes and gives, for the published OpenAPI (the frontend generates its client from it).

They document: routes send what Session returns as it is, without passing it through these models (the board and the
results are large and already serialised). tests/test_api.py validates real answers against them, with unknown keys
forbidden, so that they cannot drift.
"""
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Box = Tuple[float, float, float, float]             # x0, y0, x1, y1 in mm
Severity = Literal["error", "warning", "info"]
Status = Literal["pass", "warn", "fail", "info", "skipped", "notrun"]
Mode = Literal["full", "quick"]
ScaleKind = Literal["lin", "log"]
Palette = Literal["default", "inferno", "viridis", "cividis"]
Outside = Literal["clip", "hide"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- errors ----
class Error(Model):
    error: str
    conflict: Optional[bool] = None                 # PUT /api/config: cuprum.toml changed since it was read


class FieldError(Model):
    path: str
    message: str


class Errors(Model):
    errors: List[FieldError]


# ---- projects ----
class ProjectId(Model):
    name: str
    dir: str
    pro: str


class AppState(Model):
    project: Optional[ProjectId]
    version: str
    commit: Optional[str]


class Recent(Model):
    name: str
    pro: str
    dir: str
    opened_at: float
    exists: bool


class Entry(Model):
    name: str
    path: str
    kind: Literal["dir", "project"]
    has_project: bool


class Folder(Model):
    dir: str
    parent: Optional[str]
    entries: List[Entry]


class Found(Model):
    name: str
    pro: str
    dir: str


class Search(Model):
    root: str
    results: List[Found]
    truncated: bool


class OpenRequest(Model):
    path: str


# ---- the board ----
class Layer(Model):
    name: str
    index: int
    copper_um: float


class Stackup(Model):
    board_thickness_mm: float
    dielectrics: List[Any]
    provenance: str


class Net(Model):
    code: int
    name: str


class CopperPath(Model):
    net: int                                        # Net.code
    d: str                                          # SVG path, mm


class Pad(Model):
    id: str
    ref: str
    num: str
    net: int
    layers: List[str]
    x: float
    y: float
    drill: float
    d: str


class Via(Model):
    x: float
    y: float
    dia: float
    drill: float
    net: int
    layers: List[str]


class Footprint(Model):
    ref: str
    value: str
    side: str
    x: float
    y: float
    bbox: Box
    d: str


class Board(Model):
    project: str
    bbox: Box
    outline: str
    layers: List[Layer]
    stackup: Stackup
    nets: List[Net]
    copper: Dict[str, List[CopperPath]]             # by layer name
    pads: List[Pad]
    vias: List[Via]
    footprints: List[Footprint]


class Opened(Model):
    project: ProjectId
    board: Board


# ---- settings ----
class NumberValue(Model):
    value: Optional[float]
    source: str                                     # declared, proposed, inferred, default, missing...
    why: str


class TextValue(Model):
    value: Optional[str]
    source: str
    why: str


class BoolValue(Model):
    value: Optional[bool]
    source: str
    why: str


class Environment(Model):
    ambient_c: NumberValue
    airflow: TextValue
    air_speed_ms: NumberValue
    copper_rise_c: NumberValue
    fab: TextValue
    assembly: TextValue
    plane_edge_mm: NumberValue
    stitch_mm: NumberValue
    stub_mm: NumberValue
    pair_mismatch_mm: NumberValue
    pair_uncoupled_mm: NumberValue
    sense_area_mm: NumberValue
    return_offset_mv: NumberValue
    return_offset_pct: NumberValue
    convection_factor: NumberValue
    emissivity: NumberValue
    calibration_source: TextValue


class Corners(Model):
    copper_tolerance_pct: NumberValue
    ambient_max_c: NumberValue
    current_factor: NumberValue
    resistivity_factor: NumberValue


class StackLayer(Model):
    name: str
    type: str                                       # copper, core, prepreg, dielectric (assumed), or what the file says
    unit: Literal["µm", "mm"]                       # of the thickness
    editable: Optional[Literal["copper_um", "dielectric_mm"]]       # the table of [what_if] that can change it
    thickness: NumberValue
    material: TextValue
    epsilon_r: NumberValue
    thermal_w_mk: NumberValue
    conductivity_s_m: NumberValue


class StackupRow(Model):
    layer: str
    copper_um: NumberValue


class LowVoltage(Model):
    value: float
    why: str


class NetRow(Model):
    name: str
    kind: TextValue
    v_max: NumberValue
    v_min: NumberValue
    moves_with: Optional[str]
    pair: Optional[str]
    proposed: List[str]
    v_low: Optional[LowVoltage] = None


class Injection(Model):
    amps: float
    pad: Optional[str] = None
    x: Optional[float] = None
    y: Optional[float] = None
    layer: Optional[str] = None


class CurrentCase(Model):
    name: str
    net: str
    injections: List[Injection]
    scenario: str
    proposed: List[str]
    fault_amps: NumberValue


class PartRow(Model):
    ref: str
    value: str
    footprint: str
    package: str
    role: str
    candidate: bool
    why_candidate: str
    power_w: NumberValue
    heatsink: BoolValue
    theta_jb: NumberValue
    theta_jc: NumberValue
    theta_cs: NumberValue
    sink: TextValue
    t_max_c: NumberValue
    rated_volts: NumberValue
    rated_watts: NumberValue
    soa: List[Any]


class Heatsink(Model):
    name: str
    theta_sa: NumberValue
    parts: List[str]


class HeightRow(Model):
    ref: str
    value: str
    side: Literal["front", "back"]
    height_mm: NumberValue


class MountingHole(Model):
    ref: str
    head_mm: NumberValue


class DatasheetImport(Model):
    imported: int                                   # values written to cuprum.toml, marked as proposed
    report: str                                     # what was written, kept and left out, and why


class PadProposal(Model):
    pad: str
    dir: int
    why: str


class PowerTree(Model):
    cases: List[Dict[str, Any]]
    power: Dict[str, Dict[str, NumberValue]]        # scenario -> ref
    nodes: List[Dict[str, Any]]
    problems: List[str]
    errors: List[str]
    scenarios: List[Any]
    budget: Dict[str, Any]


class Regulator(Model):
    ref: str
    type: str
    vin_net: Optional[str]
    vout_net: Optional[str]
    sw_net: Optional[str]
    vout: NumberValue


class Enums(Model):
    kinds: List[str]
    airflow: List[str]
    fab: List[str]


class Settings(Model):
    environment: Environment
    stackup: List[StackupRow]
    board_stack: Stackup                            # what the solvers use of the board
    cross_section: List[StackLayer]                 # every layer of the real board, top to bottom
    corners: Corners
    nets: List[NetRow]
    currents: List[CurrentCase]
    parts: List[PartRow]
    heatsinks: List[Heatsink]
    heights: List[HeightRow]                        # every part with pads
    mounting_holes: List[MountingHole]
    pad_proposals: Dict[str, List[PadProposal]]     # by net
    scenarios: List[str]
    tree: PowerTree
    regulators: List[Regulator]
    fuses: List[Any]
    declared: Dict[str, Any]                        # the structure of the file: the body of PUT /api/config
    accepted: List[Dict[str, Any]]                  # [[accept]] of the file: {id or rule, ref?, net?, reason}
    enums: Enums
    toml_path: str
    toml_revision: str


class InferredNet(Model):
    kind: TextValue
    v_max: NumberValue


class InferredRegulator(Model):
    type: str
    value: str
    vin_net: Optional[str]
    vout_net: Optional[str]
    sw_net: Optional[str]
    vout: NumberValue


class InferredPart(Model):
    value: str
    role: str
    package: str
    candidate: bool
    why_candidate: str
    power_w: NumberValue
    heatsink: BoolValue
    theta_jb: NumberValue
    t_max_c: NumberValue
    rated_volts: NumberValue
    rated_watts: NumberValue


class Inference(Model):
    environment: Environment
    stackup: Dict[str, NumberValue]
    nets: Dict[str, InferredNet]
    regulators: Dict[str, InferredRegulator]
    fuses: List[Any]
    parts: Dict[str, InferredPart]


# ---- checks and runs ----
class Missing(Model):
    need: str
    message: str
    tab: int


class Coverage(Model):
    covered: int
    total: int
    unmatched: List[str]                            # patterns of its filter that match none of them


class PlannedCheck(Model):
    id: str
    group: str
    title: str
    needs: List[str]
    missing: List[Missing]
    has_fallback: bool
    selectable: bool
    selected: bool
    quick: bool                                     # part of the quick mode
    last_elapsed_s: Optional[float]
    objects: Optional[Literal["nets", "parts", "pins"]]  # what a [filters] table chooses from; null: it cannot be filtered
    coverage: Optional[Coverage]                    # null when it cannot be filtered or lacks its data
    blocked: Optional[str]                          # why it does not run: a user rule that is not trusted


class RuleFile(Model):
    name: str                                       # in cuprum_rules/
    check: Optional[str]                            # its check id; null: a helper of the rules
    text: str                                       # what would run; hidden characters written out


class Rules(Model):
    folder: str
    digest: Optional[str]                           # send it back to trust these files; null: none, or they cannot be
    trusted: bool
    problem: Optional[str]                          # why they cannot be trusted
    files: List[RuleFile]


class TrustRequest(Model):
    digest: str                                     # of the files that were shown


class SelectionRequest(Model):
    checks: Optional[List[str]] = Field(...)        # null: all of them


class SavedSelection(Model):
    checks: Optional[List[str]]
    previous_revision: str
    revision: str


class RunRequest(Model):
    mode: Mode = "full"
    what_if: bool = False                           # with the [what_if] stackup: a separate, marked run


class Started(Model):
    id: str


class Cancelling(Model):
    id: str
    cancelling: bool


class WatchRequest(Model):
    enabled: bool
    mode: Mode = "quick"


class BugReportRequest(Model):
    board: bool = False                             # add the snapshot, which holds the design


class Watch(Model):
    enabled: bool                                   # run on save is on
    mode: Mode
    run_id: Optional[str]                           # the last run of the project, started by anyone
    running: bool
    board: Optional[str]                            # changes when the board was read again
    error: Optional[str]
    modified: Optional[float]                       # when the board, a sheet or cuprum.toml was last written
    what_if: bool                                   # that last run is of the what-if stackup


class Counts(Model):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    pass_: int = Field(0, alias="pass")
    warn: int = 0
    fail: int = 0
    info: int = 0
    skipped: int = 0
    notrun: int = 0


class Where(Model):
    x: Optional[float] = None
    y: Optional[float] = None
    layer: Optional[str] = None
    net: Optional[str] = None
    refs: Optional[List[str]] = None


class Finding(Model):
    id: str
    severity: Severity
    message: str
    where: Where
    provenance: List[Dict[str, Any]]
    data: Dict[str, Any]
    new: Optional[bool] = None                      # not in the run History compares with


class ColorBar(Model):
    min: float
    max: float
    unit: str
    label: str
    stops: List[Any]                                # [position 0..1, colour]


class Arrows(Model):
    """The current of a density map on a coarse grid."""
    step: float                                     # mm between arrows
    points: List[Tuple[float, float, float, float]]     # x, y (mm), jx, jy (A/mm)


class Overlay(Model):
    """A map over the board: a picture (`png_base64`; `file` in a summary) or a drawing (`svg`)."""
    id: str
    title: str
    kind: str
    layer: str
    case: str
    bbox: Box
    colorbar: Optional[ColorBar] = None
    png_base64: Optional[str] = None
    file: Optional[str] = None
    svg: Optional[str] = None
    points: Optional[List[Any]] = None
    values: Optional[bool] = None                   # its values were kept: it can be coloured again and probed
    arrows: Optional[Arrows] = None                 # current density maps; runs before them have none


class Look(Model):
    """How to colour a map (the `scales` of GET /api/report)."""
    min: Optional[float] = Field(None, allow_inf_nan=False)
    max: Optional[float] = Field(None, allow_inf_nan=False)
    scale: Optional[ScaleKind] = None
    palette: Optional[Palette] = None
    outside: Optional[Outside] = None


Looks = TypeAdapter(Dict[str, Look])


class ProbeValue(Model):
    map_id: str
    kind: str                                       # potential, density, temperature, selfheat
    label: str
    value: Optional[float]                          # None outside the copper of the map
    unit: str
    case: str
    stored: bool                                    # False: the run kept the picture only


class Probe(Model):
    net: Optional[str]
    layer: str
    values: List[ProbeValue]


class Row(Model):
    id: str
    group: str
    title: str
    needs: List[str]
    status: Status
    summary: str
    elapsed_s: float
    took_s: Optional[float] = None
    kept: Optional[bool] = None
    overlays: List[Overlay] = []
    data: Dict[str, Any] = {}


class CheckRow(Row):
    findings: List[Finding]


class SummaryRow(Row):
    n_findings: Dict[str, int]                      # by severity


class WhatIfRun(Model):
    """The stackup a run was made with when it is not that of the board."""
    copper_um: Dict[str, float]
    dielectric_mm: Dict[str, float]
    changes: List[str]                              # each change in words


class RunInfo(Model):
    id: str
    version: str
    project: str
    started: str
    elapsed_s: float
    mode: Optional[Mode] = None                     # runs of version 0.1 have none
    what_if: Optional[WhatIfRun] = None             # only of a run with the what-if stackup
    counts: Counts


class Run(RunInfo):
    checks: List[CheckRow]


class RunSummary(RunInfo):
    checks: List[SummaryRow]


class PlacedFinding(Finding):
    check: str
    group: str


class Findings(Model):
    total: int
    offset: int
    findings: List[PlacedFinding]


class ComparedFinding(PlacedFinding):
    state: Literal["new", "fixed", "still"]         # fixed ones are of the run before


class CompareCounts(Model):
    new: int
    fixed: int
    still: int


class ComparedValue(Model):
    kind: Literal["drop", "temperature", "loop", "clearance"]
    name: str                                       # net, part or regulator
    before: Optional[float]                         # None: that run has no such value
    after: Optional[float]
    unit: str
    better: Literal["lower", "higher"]


class Comparison(Model):
    before: RunInfo
    after: RunInfo
    findings: List[ComparedFinding]                 # errors and warnings, as History counts them
    counts: CompareCounts
    values: List[ComparedValue]
    not_compared: List[str]                         # checks that did not run in both


class AcceptRequest(Model):
    id: str                                         # of a finding of the run
    reason: str
    base_revision: Optional[str] = None             # toml_revision it was read at


# ---- events of a run (the data of each Server-Sent Event, by its name) ----
class CheckId(Model):
    id: str
    group: str
    title: str


class ProgressEvent(Model):
    """`progress`: first {phase: "start", id, checks}, then {check, state: "running"} and {check, message}."""
    phase: Optional[Literal["start"]] = None
    id: Optional[str] = None
    checks: Optional[List[CheckId]] = None
    check: Optional[str] = None
    state: Optional[Literal["running"]] = None
    message: Optional[str] = None


class CheckEvent(Model):
    """`check`: one check ended."""
    id: str
    group: str
    title: str
    status: Status
    summary: str
    elapsed_s: float
    kept: bool
    findings: int
    overlays: int


class DoneEvent(Model):
    """`done`: the run ended; `cancelled` or `error` when it wrote nothing."""
    id: str
    counts: Optional[Counts] = None
    elapsed_s: Optional[float] = None
    cancelled: Optional[bool] = None
    error: Optional[str] = None
    what_if: Optional[bool] = None


# ---- point to point resistance ----
class ResistanceRequest(Model):
    a: str                                          # "REF.NUM" or "x,y,layer"
    b: str


class End(Model):
    label: str
    x: float
    y: float


class ResistanceMap(Model):
    id: str
    title: str
    layer: str
    png_base64: str
    bbox: Box
    colorbar: ColorBar


class Resistance(Model):
    net: str
    a: End
    b: End
    ohms: float
    maps: List[ResistanceMap]


# ---- KiCad ----
class KiCadStatus(Model):
    available: bool                                 # the board of this project is open in a reachable KiCad
    reason: Optional[str]                           # why not


class KiCadShowRequest(Model):
    id: str                                         # of a finding
    run: str = "latest"


class KiCadShown(Model):
    selected: int


class KiCadMarkRequest(Model):
    run: str = "latest"


class KiCadMarked(Model):
    added: int
    without_place: int                              # nothing of them is on the board
    left_out: int                                   # past the most that are put


class KiCadCleared(Model):
    removed: int


# what no route names by itself: request bodies (read by hand, for the messages) and events
EXTRA = (OpenRequest, SelectionRequest, RunRequest, WatchRequest, BugReportRequest, ResistanceRequest, KiCadShowRequest, KiCadMarkRequest, AcceptRequest, TrustRequest, ProgressEvent, CheckEvent, DoneEvent)
