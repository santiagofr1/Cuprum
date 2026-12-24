"""The schema of cuprum.toml: one definition of every key, with its unit, meaning and limits.

The dataclasses are what the program works with. Pydantic reads the same annotations to validate a value
(`problem`) and to describe the file (`json_schema`). Reading a file is lenient (`declared_from_dict`): unknown
keys are ignored. Strictness applies to what is saved from a client (config_validate.py)."""
from dataclasses import dataclass, field, fields
from functools import lru_cache
from typing import Dict, List, Literal, Optional, Union, get_args, get_type_hints

from pydantic import ConfigDict, Field, TypeAdapter, ValidationError
from typing_extensions import Annotated, Required, TypedDict

SCHEMA = 1                       # the version of the file that this program writes

Kind = Literal["power", "ground", "switching", "analog", "highspeed", "signal"]     # the order the form lists them in
Airflow = Literal["natural", "forced"]
Fab = Literal["generic", "jlcpcb", "pcbway"]
Assembly = Literal["bare", "assembled", "assembled_coated"]
Mesh = Literal["triangles", "grid"]
RegulatorType = Literal["linear", "switching", "isolated"]
MaterialGroup = Literal["I", "II", "IIIa", "IIIb"]
Category = Literal["I", "II", "III", "IV"]
Insulation = Literal["functional", "basic", "reinforced"]
Side = Literal["front", "back"]

_NOTE = "Keys of this table whose value was proposed (by an agent or an accepted suggestion) and is not confirmed yet."


@dataclass(frozen=True)
class Msg:
    """What to say of a value that does not fit; `range` when it is of the right type but out of limits. Both are
    formatted with the limits of the schema: {ge}, {le}, {gt}, {choices} and {listed}."""
    bad: str
    range: Optional[str] = None


@dataclass(frozen=True)
class Unset:
    """What a value is when the file does not say (None: it depends on another one)."""
    value: Optional[float]


def _num(description, message, out=None, **limits):
    return Annotated[float, Field(strict=True, allow_inf_nan=False, description=description, **limits), Msg(message, out)]


def _text(description, message, **limits):
    return Annotated[str, Field(strict=True, description=description, **limits), Msg(message)]


Proposed = Annotated[List[str], Field(description=_NOTE)]
CopperUm = _num("Copper thickness of one layer, µm.", "Must be a finite number > {gt}", gt=0)
SoaValue = _num("Volts or amps.", "Must be a finite number", ge=0)
SoaPoint = Annotated[List[SoaValue], Field(min_length=2, max_length=2)]
WhatIfCopper = _num("Copper thickness of one layer, µm.", "Must be above {gt} and at most {le}", "Must be above {gt} and at most {le}",
                    gt=0, le=500)
WhatIfDielectric = _num("Thickness of one dielectric, mm.", "Must be above {gt} and at most {le}", "Must be above {gt} and at most {le}",
                        gt=0, le=10)
PadName = Annotated[str, Field(strict=True, pattern=r"\S")]
Amps = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0)]


def _pads(description):
    return Annotated[List[PadName], Field(min_length=1, description=description), Msg("Must be a list of pads (REF.NUM) of one net")]


def _volts(description):
    return _num(description, "Must be a finite number > {gt}", gt=0)


def _length(description, **limits):
    limits = limits or {"ge": 0}
    out = "Must be above {gt}" if "gt" in limits else "Must be a finite number ≥ {ge}"
    return _num(description, out, **limits)


def _side():
    return Annotated[Side, Field(description="Face of the board."), Msg("Must be {choices}")]


def _area(description):
    coordinate = Annotated[float, Field(strict=True, allow_inf_nan=False)]
    return Annotated[List[coordinate], Field(min_length=4, max_length=4, description=description),
                     Msg("Must be [x1, y1, x2, y2] in board millimetres")]


def _percent(description):
    return _num(description, "Must be between {ge} and {le}", "Must be between {ge} and {le}", ge=0, le=50)


ACCURACY = "Accuracy of the voltage, ± %; 0 when absent."

_FINITE = "Must be a finite number"
_FINITE_MIN = "Must be a finite number ≥ {ge}"
_table = ConfigDict(extra="forbid")


def _proposed():
    return field(default_factory=list)


@dataclass
class Environment:
    """[environment]: where the board works."""
    __pydantic_config__ = _table
    ambient_c: _num("Ambient air temperature, °C.", _FINITE, "Must be ≥ {ge}", ge=-100) = None
    airflow: Annotated[Airflow, Field(description="Cooling: natural convection or forced air."),
                       Msg("Must be {choices}")] = None
    air_speed_ms: _num("Air speed over the board when the airflow is forced, m/s.", _FINITE, "Must be ≥ {ge}", ge=0) = None
    copper_rise_c: _num("Allowed temperature rise of the copper over ambient, °C.", _FINITE, "Must be ≥ {ge}", ge=0) = None
    fab: Annotated[Fab, Field(description="Manufacturing rule set."), Msg("Must be {choices}")] = None
    copper_um: Annotated[Dict[str, CopperUm], Field(description="Copper thickness by layer name, µm; overrides the stackup."),
                         Msg("Must be an object {{layer: µm}}")] = None
    assembly: Annotated[Assembly, Field(description="Board that the clearance by voltage is judged for: the bare board, or assembled "
                                                    "with or without conformal coating."), Msg("Must be {choices}")] = None
    plane_edge_mm: _num("A fast track closer than this to the edge of its reference plane is reported, mm; 0 skips it.",
                        _FINITE_MIN, ge=0) = None
    stitch_mm: _num("Farthest a stitching via or capacitor may be from a via that changes the reference plane, mm.",
                    _FINITE_MIN, ge=0) = None
    stub_mm: _num("Longest stub tolerated on a fast net, mm.", _FINITE_MIN, ge=0) = None
    pair_mismatch_mm: _num("Largest length difference between the two nets of a differential pair, mm.", _FINITE_MIN, ge=0) = None
    pair_uncoupled_mm: _num("Longest length of a differential pair that may run uncoupled, mm.", _FINITE_MIN, ge=0) = None
    sense_area_mm: _num("Margin around the analog nets and their parts that makes the sensing area, mm.", _FINITE_MIN, ge=0) = None
    return_offset_mv: _num("Largest voltage the power return may put between the grounds of two sensing parts, mV.",
                           _FINITE_MIN, ge=0) = None
    return_offset_pct: _num("The same limit as a percentage of the smallest signal on a shunt, %; the stricter one applies.",
                            _FINITE_MIN, ge=0) = None
    convection_factor: _num("Factor on the convection correlations of the thermal solve (no unit); fitted by `cuprum calibrate`.",
                            "Must be between {ge} and {le}", "Must be between {ge} and {le}", ge=0.1, le=10) = None
    emissivity: _num("Emissivity of the board and the part cases, 0 to 1 (no unit).", "Must be between {ge} and {le}",
                     "Must be between {ge} and {le}", ge=0, le=1) = None
    calibration_source: _text("Where the convection factor and emissivity come from: the fit or the measurement behind them.",
                              "Must be text") = None
    proposed: Proposed = _proposed()


@dataclass
class Corners:
    """[corners]: the worst case the checks also run with."""
    __pydantic_config__ = _table
    copper_tolerance_pct: Annotated[_num("Copper thinner than nominal by this much, %.", "Must be between {ge} and {le}",
                                         ge=0, le=50), Unset(0)] = None
    ambient_max_c: Annotated[_num("Highest ambient temperature, °C.", "Must be between {ge} and {le}", ge=-100, le=300),
                             Unset(None)] = None
    current_factor: Annotated[_num("Factor on every declared current (no unit).", "Must be between {ge} and {le}", ge=1, le=10),
                              Unset(1)] = None
    resistivity_factor: Annotated[_num("Factor on the resistivity of the copper (no unit).", "Must be between {ge} and {le}",
                                       ge=1, le=2), Unset(1)] = None
    proposed: Proposed = _proposed()


@dataclass
class NetSettings:
    """[nets."name"]: one net."""
    __pydantic_config__ = _table
    kind: Annotated[Kind, Field(description="What the net is for."), Msg("Invalid kind: {listed}")] = None
    v_max: _num("Highest voltage of the net relative to ground, V.", _FINITE_MIN, ge=0) = None
    v_min: _num("Lowest voltage of the net relative to ground, V; not above v_max.",
                "Must be a finite number, not above v_max") = None
    moves_with: _text("Another net that rises and falls together with this one.", "Must be another net of the board") = None
    pair: _text("The other net of its differential pair, when their names do not say it.", "Must be another net of the board") = None
    proposed: Proposed = _proposed()


class Injection(TypedDict, total=False):
    """A point where current enters (amps > 0) or leaves (amps < 0): a pad, or x, y and layer."""
    __pydantic_config__ = _table
    pad: _text("Pad as REF.NUM.", "Must be a pad of the board")
    x: _num("Board coordinate, mm.", "Coordinates must be finite numbers")
    y: _num("Board coordinate, mm.", "Coordinates must be finite numbers")
    layer: _text("Copper layer of the point.", "Must be a layer of the board")
    amps: Required[_num("Current, A: positive enters the net, negative leaves it.", _FINITE)]


@dataclass
class CurrentCase:
    """[[currents]]: one DC current case on one net; the injections add up to 0."""
    __pydantic_config__ = _table
    name: _text("Name of the case, unique.", "The case needs a name", pattern=r"\S") = ""
    net: _text("Net that carries the current.", "Must be a net of the board") = ""
    injections: Annotated[List[Injection], Field(description="Entry and exit points of the current."),
                          Msg("Must be a list")] = field(default_factory=list)
    fault_amps: _num("Short-circuit current for the fusing check, A; 0 skips it.", _FINITE_MIN, ge=0) = 0
    scenario: _text("Cases of one scenario happen at the same time.", "The scenario needs a name", pattern=r"\S") = "main"
    proposed: Proposed = _proposed()


@dataclass
class PartSettings:
    """[parts.REF]: one part."""
    __pydantic_config__ = _table
    power_w: _num("Power the part dissipates, W.", _FINITE_MIN, ge=0) = None
    heatsink: Annotated[bool, Field(strict=True, description="The part sheds its heat on a heatsink, not into the board."),
                        Msg("Must be true or false")] = None
    theta_jb: _num("Thermal resistance junction to board, K/W; 0 reports the board temperature only.", _FINITE_MIN, ge=0) = None
    theta_jc: _num("Thermal resistance junction to case, K/W: of a heatsinked part, to the face on the heatsink; of one on the board with "
                  "θjb, to the top of the case (two-resistor model).", _FINITE_MIN, ge=0) = None
    theta_cs: _num("Thermal resistance case to heatsink (interface), K/W.", _FINITE_MIN, ge=0) = None
    sink: _text("Name of its heatsink; absent: one of its own, named after the ref.", "Must be a heatsink name",
                pattern=r"\S") = None
    t_max_c: _num("Highest temperature the part stands, °C.", _FINITE) = None
    sense_ref: _text("Of a shunt: the ground pad (REF.NUM) its low side is measured from.", "Must be a pad of the board") = None
    soa: Annotated[List[SoaPoint], Field(description="DC safe operating area from the datasheet: [V, A] points."),
                   Msg("Must be a list of [V, A] pairs ≥ 0")] = None
    height_mm: _length("Height of the part above its side of the board, mm.") = None
    v_rated: _num("Voltage the part is rated for, V.", "Must be above {gt}", gt=0) = None
    p_rated_w: _num("Power the part is rated for, W.", "Must be above {gt}", gt=0) = None
    cite: Annotated[Dict[str, str], Field(description="Where the value of a key comes from, by key."),
                    Msg("Must be a table {{key = text}}")] = None
    proposed: Proposed = _proposed()


@dataclass
class HeatsinkSettings:
    """[heatsinks.name]: one heatsink."""
    __pydantic_config__ = _table
    theta_sa: _num("Thermal resistance heatsink to ambient, K/W, with the airflow there is.", _FINITE_MIN, ge=0) = None
    side: _side() = None
    area: _area("What of the board the heatsink covers, [x1, y1, x2, y2] in board mm.") = None
    clear_height_mm: _length("Tallest part that fits under the heatsink inside its area, mm.") = None
    proposed: Proposed = _proposed()


@dataclass
class EnclosureSettings:
    """[enclosure.name]: one zone of the enclosure, with the height it leaves over the board."""
    __pydantic_config__ = _table
    side: _side() = None
    max_height_mm: _length("Height the enclosure leaves over that face of the board, mm.") = None
    area: _area("The zone, [x1, y1, x2, y2] in board mm; absent: the whole face.") = None
    proposed: Proposed = _proposed()


@dataclass
class MountingSettings:
    """[mounting]: the screws that hold the board."""
    __pydantic_config__ = _table
    head_mm: _length("Outer diameter of the screw head or washer (the larger one), mm; 0: no screw head.") = None
    chassis_v: _num("Voltage of the screws and the chassis relative to ground, V; 0 when absent.", _FINITE) = None
    proposed: Proposed = _proposed()


@dataclass
class HoleSettings:
    """[holes.REF]: one mounting hole."""
    __pydantic_config__ = _table
    head_mm: _length("Outer diameter of its screw head or washer, mm; absent: that of [mounting]; 0: no screw head.") = None
    proposed: Proposed = _proposed()


@dataclass
class MeasurementSettings:
    """[measurements.name]: one temperature measured on the real board, at a point of it or on top of a part."""
    __pydantic_config__ = _table
    temp_c: _num("Measured temperature, °C.", _FINITE) = None
    x: _num("Board coordinate, mm.", _FINITE) = None
    y: _num("Board coordinate, mm.", _FINITE) = None
    layer: _text("Outer copper layer of the side measured.", "Must be a layer of the board") = None
    ref: _text("Instead of x, y and layer: the part whose case top was measured (two-resistor parts).",
               "Must be a part of the board") = None
    ambient_c: _num("Air temperature while measuring, °C; absent: [environment] ambient_c.", _FINITE, "Must be ≥ {ge}", ge=-100) = None
    scenario: _text("The scenario the board was running; absent: main.", "The scenario needs a name", pattern=r"\S") = None
    source: _text("How it was measured: instrument, date.", "Must be text") = None
    proposed: Proposed = _proposed()


class Accept(TypedDict, total=False):
    """[[accept]]: a finding accepted with a reason, named by its id, or by rule and optionally part and net."""
    id: _text("Id of the finding.", "Must be text")
    rule: _text("Rule of the finding.", "Must be text")
    ref: _text("Only for this part.", "Must be text")
    net: _text("Only for this net.", "Must be text")
    reason: _text("Why it is accepted; without it the entry does nothing.", "Must be text")


@dataclass
class SourceSettings:
    """[sources.name]: where the power comes into the board."""
    __pydantic_config__ = _table
    supply: _pads("Pads (REF.NUM) the current enters the board through.") = None
    ground: _pads("Pads it goes back through.") = None
    volts: _volts("Voltage of the source, V.") = None
    accuracy_pct: _percent(ACCURACY) = None
    proposed: Proposed = _proposed()


@dataclass
class RegulatorSettings:
    """[regulators.REF]: one regulator; what is absent is inferred from the schematic where possible."""
    __pydantic_config__ = _table
    type: Annotated[RegulatorType, Field(description="Kind of regulator; an isolated one has two grounds."),
                    Msg("Must be {choices}")] = None
    input: _pads("Pads the input current goes into the regulator through.") = None
    output: _pads("Pads the output current comes out of (of a switching one: the inductor pads on the output net).") = None
    ground: _pads("Ground pads (isolated: of the input side).") = None
    output_ground: _pads("Ground pads of the output side; isolated only.") = None
    volts: _volts("Output voltage, V.") = None
    efficiency: _num("Efficiency of a switching or isolated regulator, 0 to 1 (no unit); 0.85 when absent.",
                     "Must be above {gt} and at most {le}", gt=0, le=1) = None
    quiescent_a: _num("Current a linear regulator draws for itself, A; 0 when absent.", _FINITE_MIN, ge=0) = None
    accuracy_pct: _percent(ACCURACY) = None
    sense: _pads("Remote sense: supply pads where the regulator holds its voltage, instead of its output pads.") = None
    sense_ground: _pads("Remote sense: ground pads that voltage is measured from, instead of its ground pads.") = None
    proposed: Proposed = _proposed()


@dataclass
class LoadSettings:
    """[loads.name]: something that draws current."""
    __pydantic_config__ = _table
    supply: _pads("Pads the load takes its current from.") = None
    ground: _pads("Pads it returns it through.") = None
    amps: Annotated[Union[Amps, Annotated[Dict[str, Amps], Field(min_length=1)]],
                    Field(description="Current, A: one number, or a table {scenario = A}."),
                    Msg("Must be a number ≥ 0, or a table {{scenario = A}}")] = None
    tolerance_pct: _percent("How far from the nominal voltage the load may be, ± %.") = None
    v_min: _volts("Lowest voltage the load works with, between its supply and ground pads, V.") = None
    proposed: Proposed = _proposed()


@dataclass
class LinkSettings:
    """[links.REF]: a part that passes DC current from one net to another; what is absent is taken from the schematic."""
    __pydantic_config__ = _table
    a: _pads("Pads of one side of the part; absent on both sides for a part with two terminals.") = None
    b: _pads("Pads of the other side.") = None
    ohms: _num("DC resistance, Ω; absent: the Cuprum_R field, or the value of a resistor.", _FINITE_MIN, ge=0) = None
    enabled: Annotated[bool, Field(strict=True, description="false removes a link found in the schematic."),
                       Msg("Must be true or false")] = None
    proposed: Proposed = _proposed()


def _net_list(description):
    return Annotated[List[PadName], Field(min_length=1, description=description), Msg("Must be a list of nets of the board")]


@dataclass
class InsulationSettings:
    """[insulation]: what the isolation barriers share, for IEC 60664-1."""
    __pydantic_config__ = _table
    pollution_degree: Annotated[Literal[1, 2, 3], Field(description="Pollution degree around the board."),
                                Msg("Must be {choices}")] = None
    material_group: Annotated[MaterialGroup, Field(description="Material group of the board, by its CTI."),
                              Msg("Must be {choices}")] = None
    altitude_m: _num("Highest altitude the product is used at, m above sea level.", "Must be between {ge} and {le}",
                     "Must be between {ge} and {le}", ge=0, le=20000) = None
    overvoltage_category: Annotated[Category, Field(description="Overvoltage category of the equipment."),
                                    Msg("Must be {choices}")] = None
    mains_v: _num("Nominal voltage line to neutral of the mains that feeds the equipment, V r.m.s.",
                  "Must be above {gt} and at most {le}", "Must be above {gt} and at most {le}", gt=0, le=1000) = None
    proposed: Proposed = _proposed()


@dataclass
class BarrierSettings:
    """[barriers.name]: one isolation barrier between two groups of nets."""
    __pydantic_config__ = _table
    a: _net_list("Nets on one side.") = None
    b: _net_list("Nets on the other side.") = None
    insulation: Annotated[Insulation, Field(description="Kind of insulation the barrier gives."), Msg("Must be {choices}")] = None
    working_v_rms: _num("Working voltage across the barrier, V r.m.s.; absent: from the net voltages.", _FINITE_MIN, ge=0) = None
    working_v_peak: _num("Peak working voltage across the barrier, V; absent: from the net voltages.", _FINITE_MIN, ge=0) = None
    transient_v: _num("Impulse voltage basic insulation must withstand here, V; absent: from [insulation] category and mains.",
                      _FINITE_MIN, ge=0) = None
    off_mains: Annotated[bool, Field(strict=True, description="true: the circuit of the barrier is not connected to the mains, "
                                     "so the mains temporary overvoltage does not apply."),
                         Msg("Must be true or false")] = None
    proposed: Proposed = _proposed()


def _patterns(description):
    return Annotated[List[PadName], Field(min_length=1, description=description), Msg("Must be a list of patterns (selector:glob)")]


@dataclass
class FilterSettings:
    """[filters."check.id"]: which nets or parts one check judges."""
    __pydantic_config__ = _table
    include: _patterns("Only these are judged: `net:`, `kind:`, `class:` (of a net), `ref:`, `value:`, `field:NAME` or "
                       "`field:NAME=value` (of a part), each followed by a glob.") = None
    exclude: _patterns("These are not judged, whatever include says; the same patterns.") = None
    proposed: Proposed = _proposed()


@dataclass
class RunSettings:
    """[run]: how to run the checks."""
    __pydantic_config__ = _table
    checks: Annotated[List[str], Field(description="Ids of the checks to run; absent: all.")] = None
    jobs: Annotated[int, Field(strict=True, ge=1, description="Worker processes of a run.")] = None
    memory_gb: _num("Memory the workers may use together, GB.", _FINITE_MIN, ge=0.5) = None
    keep: Annotated[int, Field(strict=True, ge=1, description="Runs kept in cuprum-results.")] = None
    mesh: Annotated[Mesh, Field(description="How the currents are solved: on triangles or on a grid.")] = None


@dataclass
class WhatIf:
    """[what_if]: thicknesses to try in a separate run; the runs of the real board never use them."""
    __pydantic_config__ = _table
    copper_um: Annotated[Dict[str, WhatIfCopper], Field(description="Copper thickness by layer name, µm."),
                         Msg("Must be an object {{layer: µm}}")] = None
    dielectric_mm: Annotated[Dict[str, WhatIfDielectric], Field(description="Thickness of a dielectric by name, mm."),
                             Msg("Must be an object {{name: mm}}")] = None


@dataclass
class Settings:
    """A whole cuprum.toml."""
    __pydantic_config__ = _table
    schema: Annotated[int, Field(strict=True, ge=0, le=SCHEMA, description="Version of the file format.")] = SCHEMA
    environment: Environment = None
    corners: Corners = None
    nets: Annotated[Dict[str, NetSettings], Field(description="By net name.")] = None
    currents: Annotated[List[CurrentCase], Field(description="DC current cases.")] = None
    parts: Annotated[Dict[str, PartSettings], Field(description="By reference.")] = None
    heatsinks: Annotated[Dict[str, HeatsinkSettings], Field(description="By name.")] = None
    sources: Annotated[Dict[str, SourceSettings], Field(description="Power tree: the sources, by name.")] = None
    regulators: Annotated[Dict[str, RegulatorSettings], Field(description="Power tree: the regulators, by reference.")] = None
    loads: Annotated[Dict[str, LoadSettings], Field(description="Power tree: the loads, by name.")] = None
    links: Annotated[Dict[str, LinkSettings], Field(description="Power tree: parts that join two nets, by reference.")] = None
    insulation: InsulationSettings = None
    barriers: Annotated[Dict[str, BarrierSettings], Field(description="Isolation barriers, by name.")] = None
    filters: Annotated[Dict[str, FilterSettings], Field(description="Which nets and parts each check judges, by check id.")] = None
    measurements: Annotated[Dict[str, MeasurementSettings], Field(description="Temperatures measured on the real board, by name.")] = None
    enclosure: Annotated[Dict[str, EnclosureSettings], Field(description="Zones of the enclosure, by name.")] = None
    mounting: MountingSettings = None
    holes: Annotated[Dict[str, HoleSettings], Field(description="Mounting holes, by reference.")] = None
    accept: Annotated[List[Accept], Field(description="Accepted findings.")] = None
    run: RunSettings = None
    what_if: WhatIf = None


# ---- what the schema says ----
def names(cls):
    """The keys of a table, without `proposed`."""
    return [f.name for f in fields(cls) if f.name != "proposed"]


def proposable(cls):
    return ["injections", "fault_amps"] if cls is CurrentCase else [k for k in names(cls) if k != "cite"]


@lru_cache(maxsize=None)
def _adapter(hint):
    return TypeAdapter(hint)


def _hint(cls, key):
    hints = get_type_hints(cls, include_extras=True)
    hint = hints[key]
    return get_args(hint)[0] if getattr(hint, "__origin__", None) is Required else hint


def limits(cls, key) -> dict:
    """The JSON Schema of one value: minimum, maximum, enum..."""
    return TypeAdapter(_hint(cls, key)).json_schema()


def message(hint, value) -> Optional[str]:
    """Why a value does not fit the annotation, or None when it does."""
    try:
        _adapter(hint).validate_python(value)
        return None
    except ValidationError as e:
        kind = e.errors()[0]["type"]
    msg = next(m for m in reversed(hint.__metadata__) if isinstance(m, Msg))
    s = _adapter(hint).json_schema()
    choices = [str(c) for c in s.get("enum", [])]
    text = msg.range if msg.range and kind in ("greater_than", "greater_than_equal", "less_than_equal") else msg.bad
    return text.format(ge=s.get("minimum"), le=s.get("maximum"), gt=s.get("exclusiveMinimum"), listed=", ".join(choices),
                       choices=" or ".join(filter(None, [", ".join(choices[:-1]), choices[-1]])) if choices else "")


def problem(cls, key, value) -> Optional[str]:
    return message(_hint(cls, key), value)


def json_schema() -> dict:
    """JSON Schema of a whole file."""
    def clean(node):
        if isinstance(node, dict):
            return {k: clean(v) for k, v in node.items() if not (k == "default" and v is None)}
        return [clean(v) for v in node] if isinstance(node, list) else node
    return clean(TypeAdapter(Settings).json_schema())


# [corners] -> (least, most, what it is when it is not declared)
CORNER_FIELDS = {k: (limits(Corners, k)["minimum"], limits(Corners, k)["maximum"],
                     next(m for m in _hint(Corners, k).__metadata__ if isinstance(m, Unset)).value) for k in names(Corners)}
RUN_FIELDS = {k: limits(RunSettings, k)["minimum"] for k in ("jobs", "memory_gb", "keep")}     # [run] -> its least value
MESHES = get_args(Mesh)


# ---- what a file declares ----
def source_of(table, key) -> str:
    """Provenance of a value of a declared table."""
    return "proposed" if table is not None and key in table.proposed else "declared"


@dataclass
class Declared:
    environment: Environment = field(default_factory=Environment)
    nets: Dict[str, NetSettings] = field(default_factory=dict)
    currents: List[CurrentCase] = field(default_factory=list)
    parts: Dict[str, PartSettings] = field(default_factory=dict)
    checks: Optional[List[str]] = None   # [run] checks: ids of the checks to run (None = all); not part of the form
    heatsinks: Dict[str, HeatsinkSettings] = field(default_factory=dict)
    accepted: List[dict] = field(default_factory=list)   # [[accept]]: {rule, ref?, net?, reason} or {id, reason}; not part of the form
    corners: dict = field(default_factory=dict) # the worst case, keys of CORNER_FIELDS
    run: dict = field(default_factory=dict)     # the rest of [run], of RUN_FIELDS, and mesh; not part of the form
    corners_proposed: List[str] = field(default_factory=list)
    sources: Dict[str, SourceSettings] = field(default_factory=dict)
    regulators: Dict[str, RegulatorSettings] = field(default_factory=dict)
    loads: Dict[str, LoadSettings] = field(default_factory=dict)
    links: Dict[str, LinkSettings] = field(default_factory=dict)
    what_if: dict = field(default_factory=dict)   # [what_if]: {copper_um: {layer: um}, dielectric_mm: {name: mm}}
    what_if_run: bool = False                     # never written: this is the copy of a run with the what-if
    insulation: InsulationSettings = field(default_factory=InsulationSettings)
    barriers: Dict[str, BarrierSettings] = field(default_factory=dict)
    filters: Dict[str, FilterSettings] = field(default_factory=dict)
    measurements: Dict[str, MeasurementSettings] = field(default_factory=dict)
    enclosure: Dict[str, EnclosureSettings] = field(default_factory=dict)
    mounting: MountingSettings = field(default_factory=MountingSettings)
    holes: Dict[str, HoleSettings] = field(default_factory=dict)

    def to_dict(self):
        def clean(o):
            values = {k: v for k, v in vars(o).items() if k != "proposed" and v is not None and v != {}}
            return marked(values, o.proposed)

        def marked(values, proposed):
            keys = [k for k in proposed if k in values]
            return values | ({"proposed": keys} if keys else {})

        def case(c):
            return marked({k: v for k, v in vars(c).items() if k != "proposed" and (k != "scenario" or v != "main")}, c.proposed)
        def tables(group):
            return {n: clean(s) for n, s in group.items() if clean(s)}
        optional = {k: tables(getattr(self, k)) for k in ("heatsinks", *TREE)}
        if tables(self.barriers):
            optional["barriers"] = tables(self.barriers)
        if tables(self.measurements):
            optional["measurements"] = tables(self.measurements)
        if tables(self.filters):
            optional["filters"] = tables(self.filters)
        for key in ("enclosure", "holes"):
            if tables(getattr(self, key)):
                optional[key] = tables(getattr(self, key))
        if clean(self.mounting):
            optional["mounting"] = clean(self.mounting)
        if clean(self.insulation):
            optional["insulation"] = clean(self.insulation)
        return {**{k: v for k, v in optional.items() if v},
                **({"what_if": {k: dict(v) for k, v in self.what_if.items()}} if self.what_if else {}),
                **({"corners": marked(dict(self.corners), self.corners_proposed)} if self.corners else {}),
                "environment": clean(self.environment),
                "nets": {n: clean(s) for n, s in self.nets.items() if clean(s)},
                "currents": [case(c) for c in self.currents],
                "parts": {r: clean(s) for r, s in self.parts.items() if clean(s)}}


TREE = ("sources", "regulators", "loads", "links")     # the tables of the power tree
TREE_TABLES = {"sources": SourceSettings, "regulators": RegulatorSettings, "loads": LoadSettings, "links": LinkSettings}


def valid_corners(values):
    """The fields of [corners] that make sense; the others are as if they were not there."""
    return {k: values[k] for k, (least, most, _d) in CORNER_FIELDS.items()
            if type(values.get(k)) in (int, float) and least <= values[k] <= most}


def _run_values(run):
    """The values of [run] but its checks; one that makes no sense is as if it was not there."""
    out = {k: run[k] for k, least in RUN_FIELDS.items() if type(run.get(k)) in (int, float) and run[k] >= least
           and (k == "memory_gb" or type(run[k]) is int)}
    return out | ({"mesh": run["mesh"]} if run.get("mesh") in MESHES else {})


def _valid_what_if(table):
    """The thicknesses of [what_if] that make sense; the others are as if they were not there."""
    if not isinstance(table, dict):
        return {}
    out = {}
    for key, hint in (("copper_um", WhatIfCopper), ("dielectric_mm", WhatIfDielectric)):
        values = table.get(key)
        kept = {str(n): v for n, v in values.items() if message(hint, v) is None} if isinstance(values, dict) else {}
        if kept:
            out[key] = kept
    return out


def _marks(cls, table):
    given = table.get("proposed")
    allowed = proposable(cls)
    return [k for k in dict.fromkeys(map(str, given)) if k in allowed] if isinstance(given, list) else []


def _make(cls, table):
    return cls(**{k: v for k, v in table.items() if k in names(cls)}, proposed=_marks(cls, table))


def _make_filter(table):
    """A [filters] table; what is not a list of texts is as if it was not there."""
    kept = {k: [p for p in v if isinstance(p, str)] for k, v in table.items() if k in ("include", "exclude") and isinstance(v, list)}
    return FilterSettings(**{k: v for k, v in kept.items() if v}, proposed=_marks(FilterSettings, table))


def declared_from_dict(d: dict) -> Declared:
    """Build Declared from the structure of the file, or of an already validated request."""
    cur = [CurrentCase(name=c.get("name", ""), net=c.get("net", ""),
                       injections=[{k: v for k, v in i.items() if k in Injection.__annotations__} for i in c.get("injections", [])],
                       fault_amps=c.get("fault_amps", 0), scenario=c.get("scenario") or "main", proposed=_marks(CurrentCase, c))
           for c in d.get("currents", [])]
    run = d.get("run")
    checks = run.get("checks") if isinstance(run, dict) else None
    corners = d["corners"] if isinstance(d.get("corners"), dict) else {}
    valid = valid_corners(corners)
    return Declared(_make(Environment, d.get("environment", {})),
                    {n: _make(NetSettings, s) for n, s in d.get("nets", {}).items()},
                    cur,
                    {r: _make(PartSettings, s) for r, s in d.get("parts", {}).items()},
                    [str(i) for i in checks] if isinstance(checks, list) else None,
                    {n: _make(HeatsinkSettings, s) for n, s in d.get("heatsinks", {}).items()},
                    [dict(a) for a in d.get("accept", []) if isinstance(a, dict)],
                    valid,
                    _run_values(run) if isinstance(run, dict) else {},
                    [k for k in _marks(Corners, corners) if k in valid],
                    **{k: {n: _make(cls, s) for n, s in d.get(k, {}).items()} for k, cls in TREE_TABLES.items()},
                    what_if=_valid_what_if(d.get("what_if")),
                    insulation=_make(InsulationSettings, d.get("insulation", {})),
                    barriers={n: _make(BarrierSettings, s) for n, s in d.get("barriers", {}).items()},
                    filters={n: _make_filter(s) for n, s in d.get("filters", {}).items()},
                    measurements={n: _make(MeasurementSettings, s) for n, s in d.get("measurements", {}).items()},
                    enclosure={n: _make(EnclosureSettings, s) for n, s in d.get("enclosure", {}).items()},
                    mounting=_make(MountingSettings, d.get("mounting", {})),
                    holes={n: _make(HoleSettings, s) for n, s in d.get("holes", {}).items()})
