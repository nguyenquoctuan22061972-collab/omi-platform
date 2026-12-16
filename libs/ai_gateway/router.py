"""AFFOS AI Gateway — GatewayRouter (composition over the existing AIRouter) (AIG-P1 / P1.1).

R1.1 §R1 decision: GatewayRouter COMPOSITION (not Option A, not subclass-mutation). GatewayRouter HOLDS an
`AIRouter` instance and keeps it as the routing policy/order authority for the four providers it already
knows. The Gateway adds (a) availability for canonical providers — including deepseek/dashscope that
`AIRouter.available()` would reject — from a shared env-contract (provider_env), and (b) a place for
provider execution (which AIRouter does not have; `AIRouter.route()` is dry-run only).

P1.1 CTO fix #1: the Gateway now TRULY defers to AIRouter's policy for the providers AIRouter knows.
The default canonical order is DERIVED from `airouter.policy.order` (mapped to canonical ids, de-duplicated),
with the canonical-only providers (deepseek, dashscope) appended afterwards. So if the wrapped AIRouter is
constructed with a custom RoutingPolicy order, the Gateway's select()/fallback_chain() honor it.
`route()` also forwards the wrapped router's retries/timeout. Availability for the four shared providers is
the SAME predicate the router would apply (provider_env mirrors AIRouter.PROVIDERS for them).

This module NEVER modifies `libs/ai_router/router.py`, its `PROVIDERS` dict, or the wrapped AIRouter's
policy. It only READS them. Importing this module has no side effects.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from libs.ai_router.router import AIRouter, RoutingPolicy  # read-only use; never mutated

from . import provider_env  # single source of truth for availability (shared with the adapters)
from .errors import ConfigError, ProviderDisabledError

# Canonical provider ids owned by the Gateway (design §R1 / Addendum Exhibit B).
CANONICAL_IDS = ("openai", "anthropic", "google_gemini", "deepseek", "dashscope")

# Fallback canonical order used only for providers the wrapped AIRouter does NOT know (deepseek,
# dashscope), and as the base when a policy has no known-provider entries. The RELATIVE order of the
# four shared providers is taken from the wrapped AIRouter's policy (see _derive_order).
CANONICAL_ORDER: List[str] = ["openai", "anthropic", "google_gemini", "deepseek", "dashscope"]

# Availability env-contract (shared, single source). google_gemini carries BOTH auth modes (D3).
CANONICAL_ENV: Dict[str, List[List[str]]] = provider_env.CANONICAL_ENV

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

# AIRouter policy-order key → canonical id (reverse of ROUTER_KEYS; gemini & vertex both → google_gemini).
_ROUTER_KEY_TO_CANONICAL: Dict[str, str] = {
    "openai": "openai", "claude": "anthropic", "gemini": "google_gemini", "vertex": "google_gemini",
}


class GatewayRouter:
    """Compose over an AIRouter; add canonical availability + a (future) execution tier. Inert in P1."""

    def __init__(self, env: Optional[Mapping[str, str]] = None, *,
                 airouter: Optional[AIRouter] = None,
                 order: Optional[List[str]] = None):
        self.env = dict(env or {})
        # Composition: hold an AIRouter; it stays the policy authority for its four known providers.
        self.airouter = airouter or AIRouter(env=self.env)
        # Order: honor the wrapped AIRouter's policy order for shared providers unless explicitly overridden.
        self.order = list(order) if order is not None else self._derive_order()

    def _derive_order(self) -> List[str]:
        """Canonical order DERIVED from the wrapped AIRouter's policy order (fix #1: true delegation).

        Walk `airouter.policy.order`, map each router key to its canonical id (de-duplicated), then append
        any canonical the router does not know (deepseek, dashscope) in CANONICAL_ORDER. This makes the
        Gateway follow the router's policy/order for the providers the router owns.
        """
        derived: List[str] = []
        try:
            router_order = list(self.airouter.policy.order)
        except Exception:
            router_order = []
        for rk in router_order:
            c = _ROUTER_KEY_TO_CANONICAL.get(rk)
            if c and c not in derived:
                derived.append(c)
        for c in CANONICAL_ORDER:
            if c not in derived:
                derived.append(c)
        return derived

    # ---- availability (shared contract; mirrors AIRouter for the 4 known providers) ----
    # P1.2 fix #1: availability is CREDENTIAL-ONLY and is the EXACT predicate every adapter's
    # is_configured() uses (provider_env.is_available) for all five providers. The per-request model name
    # is request-level (AIRequest.model); *_MODEL env vars are optional defaults, never an availability gate.
    def available(self, canonical: str) -> bool:
        return provider_env.is_available(canonical, self.env)

    def gemini_auth_mode(self) -> Optional[str]:
        """D3 reporting: which Gemini auth path(s) are configured (config-separated)."""
        return provider_env.gemini_auth_mode(self.env)

    def adapter_name(self, canonical: str) -> str:
        return ADAPTER_NAME[canonical]

    def select(self) -> Optional[str]:
        """First canonical in policy order (derived from AIRouter) that is available."""
        for c in self.order:
            if self.available(c):
                return c
        return None

    def fallback_chain(self) -> List[str]:
        return [c for c in self.order if self.available(c)]

    def delegated_router_order(self) -> List[str]:
        """The canonical order the WRAPPED AIRouter policy implies — provenance for fix #1 (read-only)."""
        return self._derive_order()

    def delegated_router_primary(self) -> Optional[str]:
        """What the WRAPPED AIRouter would select, mapped to a canonical id — provenance only, read-only.
        Confirms the Gateway defers to AIRouter policy for the providers AIRouter knows."""
        r = self.airouter.select()
        if r is None:
            return None
        return _ROUTER_KEY_TO_CANONICAL.get(r)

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
            "order": list(self.order),
            "ready": bool(primary),
            "gemini_auth_mode": self.gemini_auth_mode(),
            "note": "gateway routing dry-run — plan only; live call requires GatewayRouter.execute(...)",
        }

    def adapter_for(self, canonical: str):
        """Construct the inert adapter instance for a canonical id (built from this router's env)."""
        if canonical not in CANONICAL_IDS:
            raise ConfigError(f"unknown canonical provider id: {canonical!r}")
        from .adapters.base import GATEWAY_ADAPTERS  # local import avoids any import-time cycle
        return GATEWAY_ADAPTERS[self.adapter_name(canonical)](self.env)

    def execute(self, request: Any, transport: Any, cancel: Any = None):
        """Route `request` (an AIRequest; request.provider is a canonical id) to its adapter and execute
        it through the operator-injected cancellable `transport` (AIG-P2). The Gateway performs no I/O
        itself. Refuses an unknown or unconfigured provider before any transport call."""
        canonical = getattr(request, "provider", None)
        if canonical not in CANONICAL_IDS:
            raise ConfigError(f"request.provider must be a canonical id; got {canonical!r}")
        if not self.available(canonical):
            raise ProviderDisabledError(
                f"{canonical}: not configured (missing credentials) — refused before any transport call")
        return self.adapter_for(canonical).execute(request, transport=transport, cancel=cancel)
