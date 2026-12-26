"""Finding model shared by every preflight check."""

from __future__ import annotations

from dataclasses import dataclass

ERROR = "error"
WARNING = "warning"
INFO = "info"


@dataclass(frozen=True)
class Finding:
    severity: str  # error | warning | info
    check: str     # references | scaffold | models | walk
    subject: str
    message: str
