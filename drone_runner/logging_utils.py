"""Lightweight logging helpers."""

from __future__ import annotations

import time


def ts() -> str:
    """Return a compact wall-clock timestamp."""
    return time.strftime("%H:%M:%S")


def log(message: str) -> None:
    """Print one timestamped log line."""
    print(f"[{ts()}] {message}")
