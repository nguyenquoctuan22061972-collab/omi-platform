"""Composition profiles — per aspect-ratio LAYOUT (not a resize). Additive; no existing file changed.

Two independent profiles. Each defines its own canvas, safe-area, typography sizes and element
positions so a scene is composed differently for 9:16 vs 16:9 (title/body/subtitle placement, font
sizes, asset crop). Resolution may step down on weak hardware but the RATIO is always preserved.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Tuple


@dataclass(frozen=True)
class Profile:
    key: str
    width: int
    height: int
    # typography
    title_size: int
    body_size: int
    subtitle_size: int
    # vertical anchors (y as fraction of height)
    title_y: float
    body_y: float
    # safe-area inset (px) for text wrapping width
    margin: int
    # subtitle style (libass)
    sub_fontsize: int
    sub_margin_v: int          # bottom margin for subtitle (safe area)
    wrap_chars_title: int
    wrap_chars_body: int

    @property
    def ratio(self) -> str:
        return f"{self.width}:{self.height}"

    def dims(self) -> Tuple[int, int]:
        return self.width, self.height


VERTICAL_9_16 = Profile(
    key="VERTICAL_9_16", width=1080, height=1920,
    title_size=64, body_size=46, subtitle_size=40,
    title_y=0.16, body_y=0.46, margin=90,
    sub_fontsize=18, sub_margin_v=260,         # keep subtitle above phone UI / product area
    wrap_chars_title=20, wrap_chars_body=26,
)

HORIZONTAL_16_9 = Profile(
    key="HORIZONTAL_16_9", width=1920, height=1080,
    title_size=72, body_size=48, subtitle_size=40,
    title_y=0.18, body_y=0.52, margin=140,
    sub_fontsize=22, sub_margin_v=70,
    wrap_chars_title=34, wrap_chars_body=52,
)

PROFILES: Dict[str, Profile] = {p.key: p for p in (VERTICAL_9_16, HORIZONTAL_16_9)}


def both() -> list:
    return [VERTICAL_9_16, HORIZONTAL_16_9]
