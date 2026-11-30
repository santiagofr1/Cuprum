"""A value with its provenance: declared | field | inferred | default | missing."""
from dataclasses import dataclass
from typing import Any

SOURCES = ("declared", "field", "inferred", "default", "missing")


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


def fmt(v, digits=3):
    """Number in Spanish notation without trailing zeros: 3.3 -> '3,3'."""
    if v is None:
        return "?"
    s = f"{v:.{digits}g}" if abs(v) < 1e5 else f"{v:.0f}"
    return s.replace(".", ",")
