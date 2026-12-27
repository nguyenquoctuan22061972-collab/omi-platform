"""IDEA → RESEARCH → SCRIPT (offline, deterministic).

Reuses libs/prompts PromptRegistry for the template surface. In this P0 build the script text is
produced OFFLINE (template + provided facts) — the AI Gateway is the documented integration point for
LLM-generated text (see MINIMUM_VIDEO_PIPELINE_DESIGN), but running it LIVE needs P1 transport + budget,
which this sprint does NOT use (no LIVE, no cost). Deterministic: same (topic, facts, seed) → same script.
"""
from __future__ import annotations

import os
import sys
import textwrap
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Reuse the existing prompt registry (does not modify it).
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, _ROOT)
try:
    from libs.prompts.registry import PromptRegistry  # noqa: E402
except Exception:  # pragma: no cover - registry is present in-repo
    PromptRegistry = None  # type: ignore


@dataclass
class Script:
    topic: str
    title: str
    segments: List[str]          # one line per slide / caption / voiced sentence
    source: str = "offline_template_v1"
    facts: List[str] = field(default_factory=list)

    @property
    def narration(self) -> str:
        return " ".join(self.segments)


def _wrap(s: str, width: int = 38) -> str:
    return "\n".join(textwrap.wrap(s, width=width)) or s


def research(topic: str, facts: Optional[List[str]] = None) -> List[str]:
    """RESEARCH stage: use ONLY facts explicitly provided (no fabrication, no network)."""
    return list(facts or [])


def build_script(topic: str, facts: Optional[List[str]] = None, product: Optional[Dict] = None,
                 max_segments: int = 5) -> Script:
    """Deterministic script for a short faceless explainer promoting one product.

    No invented numbers: price/commission only appear if present in `product`.
    """
    facts = research(topic, facts)
    title = f"{topic} — Review nhanh"[:100]
    segs: List[str] = []
    segs.append(f"Hôm nay mình review nhanh: {topic}.")
    for f in facts[: max_segments - 2]:
        segs.append(str(f))
    if product and product.get("title"):
        segs.append(f"Sản phẩm gợi ý: {product['title']}.")
    segs.append("Link ở phần mô tả bên dưới. Cảm ơn đã xem!")
    segs = segs[:max_segments]
    # categories available in the reused registry (for provenance/trace only)
    if PromptRegistry is not None:
        _ = PromptRegistry().categories()
    return Script(topic=topic, title=title, segments=segs, facts=facts)


def slides_text(script: Script) -> List[str]:
    """Wrapped slide text (one per segment) for the renderer."""
    return [_wrap(s) for s in script.segments]
