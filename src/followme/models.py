from dataclasses import dataclass
from enum import Enum
from typing import Any


class State(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class CellContext:
    address: str
    cell_type: str
    value: Any
    has_formula: bool
    formula: str | None
    is_error: bool
    value2_raw: Any
    display_text: str
    error_text: str | None = None

    def value_signature(self):
        return self.cell_type, self.value, self.error_text


class SkipRead(Exception):
    """No cell values were read because the selection was outside policy."""
