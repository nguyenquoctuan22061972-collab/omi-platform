"""AFFOS AI Gateway — GatewayRouter (composition over the existing AIRouter) (AIG-P1).

R1.1 §R1 decision: GatewayRouter COMPOSITION (not Option A, not subclass-mutation). GatewayRouter HOLDS an
`AIRouter` instance and keeps it as the routing policy/order authority for the four providers it already
knows. The Gateway adds (a) availability for canonical providers — including deepseek/dashscope that
`AIRouter.available()` would reject — from its OWN env-contract table, and (b) a place for provider
execution (which AIRouter does not have; `AIRouter.route()` is dry-run only).

This module NEVER modifies `libs/ai_router/router.py`, its `PROVIDERS` dict, or the wrapped AIRouter's
policy. It only READS them. Importing this module has no side effects.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from libs.ai_router.router import AIRouter, RoutingPolicy  # read-only use; never mutated

# Canonical provider ids owned by the Gateway (design §R1 / Addendum Exhibit B).
CANONICAL_IDS = ("openai", "anthropic", "google_gemini", "deepseek", "dashscope")

# Default Gateway policy order (mirrors AIRouter's spirit; new providers appended).
CANONICAL_ORDER: List[str] = ["openai", "anthropic", "google_gemini", "deepseek", "dashscope"]

# Availability env-contract. Each canonical maps to a list of ALTERNATIVE key-sets; the provider is
# available if ANY alternative is fully present. google_gemini carries BOTH auth modes (CEO decision D3).
CANONICAL_ENV: Dict[str, List[List[str]]] = {
    "openai": [["OPENAI_API_KEY"]],
    "anthropic": [["ANTHROPIC_API_KEY"]],
    "google_gemini": [["GEMINI_API_KEY"], ["GCP_PROJECT", "GCP_LOCATION", "VERTEX_MODEL"]],  # D3: dual auth
    "deepseek": [["DEEPSEEK_API_KEY"]],
    "dashscope": [["DASHSCOPE_API_KEY"]],
}

# Canonical → registry adapter name (always ai.-prefixed).
ADAPTER_NAME: Dict[str, str] = {
    "openai": "ai.openai", "anthropic": "ai.anthropic", "google_gemini": "ai.gemini",
    "deepseek": "ai.deepseek", "dashscope": "ai.dashscope",
}

# Canonical → the AIRouter key(s) the stock router already knows (for delegation / provenance).
ROUTER_KEYS: Dict[str, List[str]] = {
    "openai": ["openai"], "anthropic": ["claude"], "google_gemini": ["gemini", "vertex"],
    "deepseek": [], "dashscope": [],
}


class GatewayRouter:
    """Compose over an AIRouter; add canonical availability + a (future) execution tier. Inert in P1."""

    def __init__(self, env: Optional[Mapping[str, str]] = None, *,
                 airouter: Optional[AIRouter] = None,
                 order: Optional[List[str]] = None):
        self.env = dict(env or {})
        # Composition: hold an AIRouter; it stays the policy authority for its four known providers.
        self.airouter = airouter or AIRouter(env=self.env)
        self.order = list(order) if order is not None else list(CANONICAL_ORDER)

    # ---- availability (Gateway-owned; does NOT consult router.PROVIDERS) ----
    def available(self, canonical: str) -> bool:
        alts = CANONICAL_ENV.get(canonical, [])
        for keyset in alts:
            if keyset and all(self.env.get(k) for k in keyset):
                return True
        return False

    def gemini_auth_mode(self) -> Optional[str]:
        """D3 reporting: which Gemini auth path(s) are configured (config-separated)."""
        studio = bool(self.env.get("GEMINI_API_KEY"))
        vertex = all(self.env.get(k) for k in ("GCP_PROJECT", "GCP_LOCATION", "VERTEX_MODEL"))
        if studio and vertex:
            return "both"
        if studio:
            return "ai_studio"
        if vertex:
            return "vertex_adc"
        return None

    def adapter_name(self, canonical: str) -> str:
        return ADAPTER_NAME[canonical]

    def select(self) -> Optional[str]:
        """First canonical in policy order that is available."""
        for c in self.order:
            if self.available(c):
                return c
        return None

    def fallback_chain(self) -> List[str]:
        return [c for c in self.order if self.available(c)]

    def delegated_router_primary(self) -> Optional[str]:
        """What the WRAPPED AIRouter would select, mapped to a canonical id — provenance only, read-only.
        Confirms the Gateway defers to AIRouter policy for the providers AIRouter knows."""
        r = self.airouter.select()
        if r is None:
            return None
        inv = {"openai": "openai", "claude": "anthropic", "gemini": "google_gemini", "vertex": "google_gemini"}
        return inv.get(r)

    def route(self, prompt_or_request: Any) -> Dict[str, Any]:
        """Return a DRY-RUN plan. No HTTP, no provider call, no execution (AIG-P1 is inert)."""
        chain = self.fallback_chain()
        primary = chain[0] if chain else None
        policy: RoutingPolicy = self.airouter.policy  # router keeps retry/timeout authority (read-only)
        return {
            "status": "dry-run",
            "phase": "AIG-P1",
            "primary": primary,
            "primary_adapter": self.adapter_name(primary) if primary else None,
            "fallback": chain[1:],
            "fallback_adapters": [self.adapter_name(c) for c in chain[1:]],
            "retries": policy.retries,
            "timeout_s": policy.timeout_s,
            "ready": bool(primary),
            "gemini_auth_mode": self.gemini_auth_mode(),
            "note": "gateway routing dry-run — AIG-P1 inert; no API call; execution not implemented",
        }
