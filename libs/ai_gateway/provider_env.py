"""AFFOS AI Gateway — provider env-contract: SINGLE SOURCE OF TRUTH (AIG-P1 / P1.1 / P1.2).

ONE place defines which env key-sets make each canonical provider *available / authable*, so the
GatewayRouter's availability and EVERY adapter's `is_configured()` can never drift apart
(P1.1 fixes #1/#3; P1.2 fix #1 extends this to ALL FIVE providers). Pure data + pure predicates — NO I/O,
NO network, NO HTTP import, NO secret literals. Reading env performs no I/O.

MODEL SCOPE DECISION (P1.2 fix #1) — the model name is REQUEST-LEVEL, not an availability/auth gate:
  * `AIRequest.model` is mandatory and explicit per call (see contract.py). The model to use is chosen
    per request, so a provider is "available" and an adapter "is_configured" on CREDENTIALS ALONE. This
    resolves the "API key present but model env missing" state: such a provider is BOTH available and
    configured; the request still must name a model.
  * The optional `*_MODEL` env vars (OPENAI_MODEL, ANTHROPIC_MODEL, GEMINI_MODEL, DEEPSEEK_MODEL,
    DASHSCOPE_MODEL) are REQUEST-LEVEL DEFAULTS only — never part of CANONICAL_ENV, never gate availability.
  * EXCEPTION (documented): Vertex ADC's `VERTEX_MODEL` is a deployed-model *resource identifier* that is
    part of the Vertex credential path (mirrors AIRouter's `vertex` requirement), so it stays in the
    Vertex key-set below. It is NOT the per-request model name.

google_gemini carries BOTH auth modes (CEO decision D3), config-separated:
  * AI Studio : GEMINI_API_KEY
  * Vertex ADC: GCP_PROJECT + GCP_LOCATION + VERTEX_MODEL
A provider is available/authable if ANY one alternative key-set is fully present.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional

MODEL_SCOPE = "request-level"  # the model name travels on AIRequest, not env; *_MODEL env = default only.

# Gemini dual-auth key-sets (D3). Defined once and reused below so the two auth paths are identical
# everywhere they are checked.
GEMINI_AI_STUDIO_KEYS: List[str] = ["GEMINI_API_KEY"]
GEMINI_VERTEX_ADC_KEYS: List[str] = ["GCP_PROJECT", "GCP_LOCATION", "VERTEX_MODEL"]
GEMINI_AUTH_ALTERNATIVES: List[List[str]] = [GEMINI_AI_STUDIO_KEYS, GEMINI_VERTEX_ADC_KEYS]

# canonical id -> list of ALTERNATIVE credential key-sets (available if ANY alternative is fully present).
# Credentials ONLY — no per-request model key appears here (see MODEL SCOPE above).
CANONICAL_ENV: Dict[str, List[List[str]]] = {
    "openai": [["OPENAI_API_KEY"]],
    "anthropic": [["ANTHROPIC_API_KEY"]],
    "google_gemini": GEMINI_AUTH_ALTERNATIVES,   # D3 dual auth (shared list — can't diverge)
    "deepseek": [["DEEPSEEK_API_KEY"]],
    "dashscope": [["DASHSCOPE_API_KEY"]],
}

# canonical id -> OPTIONAL default-model env var (request-level default; NOT an auth gate). google_gemini
# default is only meaningful for the AI-Studio path; Vertex uses VERTEX_MODEL (a deployment id, above).
DEFAULT_MODEL_ENV: Dict[str, str] = {
    "openai": "OPENAI_MODEL",
    "anthropic": "ANTHROPIC_MODEL",
    "google_gemini": "GEMINI_MODEL",
    "deepseek": "DEEPSEEK_MODEL",
    "dashscope": "DASHSCOPE_MODEL",
}


def _has_all(keyset: List[str], env: Mapping[str, str]) -> bool:
    return bool(keyset) and all(env.get(k) for k in keyset)


def is_available(canonical: str, env: Mapping[str, str]) -> bool:
    """True iff ANY alternative credential key-set for `canonical` is fully present in `env`."""
    for keyset in CANONICAL_ENV.get(canonical, []):
        if _has_all(keyset, env):
            return True
    return False


def auth_keys(canonical: str) -> List[str]:
    """Flat, de-duplicated list of every credential env key across all alternatives for `canonical`."""
    out: List[str] = []
    for keyset in CANONICAL_ENV.get(canonical, []):
        for k in keyset:
            if k not in out:
                out.append(k)
    return out


def missing_env(canonical: str, env: Mapping[str, str]) -> List[str]:
    """[] if available; otherwise a human-readable description of the credential alternative(s) still
    needed. Never lists a model env var (model is request-level)."""
    if is_available(canonical, env):
        return []
    alts = CANONICAL_ENV.get(canonical, [])
    if not alts:
        return [f"(unknown provider: {canonical})"]
    parts = ["+".join(k for k in ks if not env.get(k)) for ks in alts]
    return [" OR ".join(p for p in parts if p)] if any(parts) else []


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
