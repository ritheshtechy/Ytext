"""Shared data models."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Segment:
    start: float
    end: float
    speaker: str
    text: str


@dataclass
class Frame:
    time: float
    path: str
    caption: str = ""


@dataclass
class Section:
    title: str
    start: float
    end: float
    explanation: str
    key_points: list[str] = field(default_factory=list)
    visual_reason: str = ""
    frames: list[Frame] = field(default_factory=list)


@dataclass
class Result:
    url: str
    title: str
    duration: float
    segments: list[Segment]
    video_path: Optional[str] = None
    overview: dict = field(default_factory=dict)  # video_type, summary, speaker_names
    sections: list[Section] = field(default_factory=list)


def fmt_time(sec: float) -> str:
    sec = int(max(0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
