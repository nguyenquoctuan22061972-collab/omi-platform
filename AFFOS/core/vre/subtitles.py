"""AFFOS-VRE-001 — Vietnamese subtitle/timing contract + quality harness.

Builds a provider-neutral subtitle request from a SubtitleSpec. Crucially, this module NEVER asserts
Vietnamese transcription/timing accuracy — per Issue #19 that claim must be MEASURED (Stage D POC), not
assumed. `assess_quality` returns a structured verdict that is UNVERIFIED unless real measured samples
(reference vs produced, with timing offsets) are supplied; it never fabricates an accuracy number.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from .contracts import SubtitleSpec

SUPPORTED_LANGUAGES = ("vi-VN", "en-US")


def build_subtitle_request(spec: SubtitleSpec) -> Dict:
    """Return the normalized subtitle directive for a render spec. No accuracy claim is made."""
    return {
        "enabled": bool(spec.enabled),
        "language": spec.language,
        "source": spec.source,                 # "transcription" | "provided"
        "has_provided_text": spec.provided_text is not None,
        "supported": spec.language in SUPPORTED_LANGUAGES,
        "accuracy_status": "UNVERIFIED",        # never assert quality from configuration alone
    }


@dataclass(frozen=True)
class SubtitleSample:
    """One measured sample: the reference text and what the provider produced, with timing offsets (s)."""
    reference: str
    produced: str
    timing_offsets_s: List[float]


def assess_quality(samples: Optional[List[SubtitleSample]] = None) -> Dict:
    """Return a subtitle-quality verdict.

    With no measured samples (the committed/default case) the verdict is UNVERIFIED — no accuracy number
    is invented. With real samples, it reports exact-match rate and worst/mean timing offset as MEASURED
    evidence (to be gathered in the Stage D POC). This function performs no transcription itself.
    """
    if not samples:
        return {"status": "UNVERIFIED", "measured": False,
                "note": "Vietnamese subtitle/timing accuracy is not asserted; requires Stage D POC samples"}
    exact = sum(1 for s in samples if s.reference.strip() == s.produced.strip())
    offs = [abs(o) for s in samples for o in s.timing_offsets_s]
    return {
        "status": "MEASURED",
        "measured": True,
        "samples": len(samples),
        "exact_match_rate": round(exact / len(samples), 4),
        "worst_timing_offset_s": round(max(offs), 3) if offs else None,
        "mean_timing_offset_s": round(sum(offs) / len(offs), 3) if offs else None,
    }
