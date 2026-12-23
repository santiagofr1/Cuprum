"""A value with its provenance: declared | field | proposed | inferred | default | missing | what-if."""
from dataclasses import dataclass
from typing import Any

SOURCES = ("declared", "field", "proposed", "inferred", "default", "missing", "what-if")
WHY_DECLARED = "declared in cuprum.toml"
WHY_PROPOSED = "proposed by an agent or an accepted suggestion, not confirmed yet"


@dataclass
class Value:
    value: Any = None
    source: str = "missing"
    why: str = ""

    def to_dict(self):
        return {"value": self.value, "source": self.source, "why": self.why}

    @property
    def known(self):
        return self.value is not None


def stated(value, proposed=False) -> dict:
    """A value of cuprum.toml with its provenance; a proposed one is used like a declared one until it is confirmed."""
    return {"value": value, "source": "proposed" if proposed else "declared", "why": WHY_PROPOSED if proposed else WHY_DECLARED}


WHY_WHAT_IF = "what-if stackup of cuprum.toml, not the real board"


def fmt(v, digits=3):
    """Number with a decimal point and no trailing zeros: 3.3 -> '3.3'."""
    if v is None:
        return "?"
    s = f"{v:.{digits}g}" if abs(v) < 1e5 else f"{v:.0f}"
    return s
