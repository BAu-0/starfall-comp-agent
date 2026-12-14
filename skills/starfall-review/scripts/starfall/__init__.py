"""Starfall Compensation Review deterministic backend package."""

from __future__ import annotations

MODEL_VERSION = "1.0.0"


class StopError(Exception):
    """Fail-closed STOP condition that halts the run cleanly."""

    def __init__(self, message: str, code: str = "STOP", details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}
