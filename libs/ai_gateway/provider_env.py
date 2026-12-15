"""AFFOS AI Gateway — provider env-contract: SINGLE SOURCE OF TRUTH (AIG-P1 / P1.1).

ONE place defines which env key-sets make each canonical provider *available / authable*, so the
GatewayRouter's availability and each adapter's `is_configured()` can never drift apart
(P1.1 CTO fixes #1 and #3). Pure data + pure predicates — NO I/O, NO network, NO HTTP import, NO secret
literals. Reading env performs no I/O.

google_gemini carries BOTH auth modes (CEO decision D3), config-separated:
  * AI Studio : GEMINI_API_KEY
  * Vertex ADC: GCP_PROJECT + GCP_LOCATION + VERTEX_MODEL
A provider is available/authable if ANY one alternative key-set is fully present.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional

# Gemini dual-auth key-sets (D3). Defined once and reused below so the two auth paths are identical
# everywhere they are checked.
GEMINI_AI_STUDIO_KEYS: List[str] = ["GEMINI_API_KEY"]
GEMINI_VERTEX_ADC_KEYS: List[str] = ["GCP_PROJECT", "GCP_LOCATION", "VERTEX_MODEL"]
GEMINI_AUTH_ALTERNATIVES: List[List[str]] = [GEMINI_AI_STUDIO_KEYS, GEMINI_VERTEX_ADC_KEYS]

# canonical id -> list of ALTERNATIVE key-sets (available if ANY alternative is fully present).
CANONICAL_ENV: Dict[str, List[List[str]]] = {
    "openai": [["OPENAI_API_KEY"]],
    "anthropic": [["ANTHROPIC_API_KEY"]],
    "google_gemini": GEMINI_AUTH_ALTERNATIVES,   # D3 dual auth (shared list — can't diverge)
    "deepseek": [["DEEPSEEK_API_KEY"]],
    "dashscope": [["DASHSCOPE_API_KEY"]],
}


def _has_all(keyset: List[str], env: Mapping[str, str]) -> bool:
    return bool(keyset) and all(env.get(k) for k in keyset)


def is_available(canonical: str, env: Mapping[str, str]) -> bool:
    """True iff ANY alternative key-set for `canonical` is fully present in `env`."""
    for keyset in CANONICAL_ENV.get(canonical, []):
        if _has_all(keyset, env):
            return True
    return False


def gemini_auth_mode(env: Mapping[str, str]) -> Optional[str]:
    """Which Gemini auth path(s) are present: 'ai_studio' | 'vertex_adc' | 'both' | None (D3)."""
    studio = _has_all(GEMINI_AI_STUDIO_KEYS, env)
    vertex = _has_all(GEMINI_VERTEX_ADC_KEYS, env)
    if studio and vertex:
        return "both"
    if studio:
        return "ai_studio"
    if vertex:
        return "vertex_adc"
    return None
