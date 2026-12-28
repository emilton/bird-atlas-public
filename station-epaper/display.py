"""Shared data for the station and its e-paper renderer."""
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Report:
    id: int
    name: str
    code: str
    clock: str
    clip: str = ""
    call_offset: Optional[float] = None  # Detection time in seconds from the first WAV sample.
    scientific_name: str = ""
    detected_at: Optional[float] = None
    saved: bool = True
