"""Structured JSON progress emitter for streaming updates to the macOS GUI."""

from __future__ import annotations

import json
import sys


def emit_progress(percent: float | None, message: str) -> None:
    """Emit a single-line JSON progress record on stderr so stdout stays pure JSON."""
    payload: dict[str, object] = {
        "opengame_event": "progress",
        "message": message,
    }
    if percent is not None:
        payload["percent"] = round(max(0.0, min(100.0, percent)), 1)
    sys.stderr.write(json.dumps(payload) + "\n")
    sys.stderr.flush()


def emit_log(message: str) -> None:
    """Emit a structured log line on stderr."""
    payload = {"opengame_event": "log", "message": message}
    sys.stderr.write(json.dumps(payload) + "\n")
    sys.stderr.flush()
