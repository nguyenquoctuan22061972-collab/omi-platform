"""Subtitle Engine — Vietnamese WITH diacritics, per-sentence, synced to scene durations.

Produces an .srt (and timing list). Burned into the video by composition.py via the libass
`subtitles` filter. Style (font/size/color/position) is parameterized per profile.
"""
from __future__ import annotations

from typing import List, Tuple


def _t(sec: float) -> str:
    h = int(sec // 3600); m = int((sec % 3600) // 60); s = int(sec % 60); ms = int(round((sec - int(sec)) * 1000))
    if ms == 1000:
        s += 1; ms = 0
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(lines: List[str], durations: List[float], srt_path: str) -> List[Tuple[float, float]]:
    """Write an SRT (keeps Vietnamese diacritics). Returns [(start,end)] spans. Synced to scene cuts."""
    spans: List[Tuple[float, float]] = []
    out: List[str] = []
    t = 0.0
    for i, (ln, d) in enumerate(zip(lines, durations), 1):
        start, end = t, t + d
        spans.append((start, end))
        out.append(str(i))
        out.append(f"{_t(start)} --> {_t(end)}")
        out.append(ln.strip())
        out.append("")
        t = end
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return spans


def force_style(profile) -> str:
    """libass force_style string for the subtitles filter, sized for the profile (readable on phone)."""
    return (f"FontName=Segoe UI,Fontsize={profile.sub_fontsize},"
            f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,"
            f"Alignment=2,MarginV={profile.sub_margin_v}")
