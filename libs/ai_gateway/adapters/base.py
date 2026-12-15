"""AFFOS AI Gateway — adapter base + inert per-provider adapters (AIG-P1 / P1.2).

Every adapter is DRY-RUN / INERT in P1:
  * credentials are read from env ONLY (no secret literals, mirrors libs/integrations/base.Adapter);
  * `capabilities()` reports everything FALSE/empty — no feature is claimed from an interface alone;
  * `execute()` REQUIRES an operator-injected cancellable transport. With none (the default in P1) it
    raises ProviderDisabledError BEFORE any call — proving inertness. No HTTP client is imported.

P1.2 fix #1 — UNIFIED env contract for ALL FIVE providers: every adapter's `is_configured()` is the
EXACT same predicate as `GatewayRouter.available()` — `provider_env.is_available(canonical, env)` —
so availability and configuration can never disagree. The per-request model name is REQUEST-LEVEL
(`AIRequest.model`, mandatory); the optional `*_MODEL` env var is only a default and NEVER gates
configuration (see provider_env.MODEL SCOPE). google_gemini keeps dual-auth D3 (handled by the shared
contract). The five inert provider adapters (one per canonical id) live here with the base.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from ..contract import AIRequest, AIResponse
from ..errors import ProviderDisabledError, ConfigError
from ..transport import AITransport, is_cancellable
from .. import provider_env  # single source of truth for auth/availability (P1.1/P1.2 sync)


class AIAdapter:
    """Base AI provider adapter. Subclasses set `name`, `canonical` (and optionally `model_env`).

    `name` is the registry key (always `ai.`-prefixed so it can never shadow a built-in adapter).
    `canonical` is the Gateway provider id used to look up the shared credential contract.
    `model_env` is an OPTIONAL default-model env var (request-level default; NOT an auth/config gate).
    """
    name: str = "ai.base"
    canonical: str = "base"
    model_env: Optional[str] = None

    def __init__(self, env: Optional[Mapping[str, str]] = None):
        env = env or {}
        # Capture ONLY this provider's relevant env keys (credentials + optional default-model). Env-only;
        # no secret literal accepted via code. Reading env performs no network I/O.
        relevant: List[str] = list(provider_env.auth_keys(self.canonical))
        if self.model_env and self.model_env not in relevant:
            relevant.append(self.model_env)
        self.config: Dict[str, str] = {k: env.get(k, "") for k in relevant}

    def is_configured(self) -> bool:
        # Credentials ONLY — IDENTICAL predicate to GatewayRouter.available(canonical). Model is
        # request-level and never gates this (P1.2 fix #1).
        return provider_env.is_available(self.canonical, self.config)

    def default_model(self) -> Optional[str]:
        """The optional request-level default model from env, if the subclass declares one and it is set."""
        if not self.model_env:
            return None
        return self.config.get(self.model_env) or None

    def capabilities(self) -> Dict[str, Any]:
        """Honest default: nothing proven. A real adapter verifies these against recorded fixtures (P2+)."""
        return {"streaming": False, "tools": False, "multimodal": False,
                "reasoning": False, "usage_fields": []}

    def health(self) -> Dict[str, Any]:
        return {"adapter": self.name, "canonical": self.canonical,
                "configured": self.is_configured(),
                "missing_env": provider_env.missing_env(self.canonical, self.config),
                "default_model": self.default_model(),
                "model_scope": provider_env.MODEL_SCOPE,   # model travels on the request, not env
                "mode": "dry-run", "is_live": False}

    def dry_run(self, req: AIRequest) -> AIResponse:
        """Describe what WOULD be sent, without sending. Never labelled live."""
        return AIResponse(
            provider=req.provider, model=req.model,
            text=None, finish_reason="dry-run",
            usage={}, cost={"estimated_usd": None, "actual_usd": None, "source": "ESTIMATED"},
            raw_meta={"mode": "dry-run", "adapter": self.name},
            is_live=False,
        )

    def execute(self, req: AIRequest, transport: Optional[AITransport] = None,
                cancel: Any = None) -> AIResponse:
        """Execute a real call via an injected cancellable transport.

        AIG-P1 is INERT: no transport is ever supplied, so this always raises here. The guard order matches
        the proven Kalodata pattern (refuse before any attempt). No HTTP is performed and none is imported.
        """
        if transport is None:
            raise ProviderDisabledError(
                f"{self.name}: no transport injected — the AI Gateway is inert in AIG-P1. Live provider "
                f"execution requires an operator-wired cancellable transport, approved budget and verified "
                f"endpoint spec, authorized only in a later phase (AIG-P2+).")
        if not is_cancellable(transport):
            raise ConfigError(
                f"{self.name}: transport does not declare cancellable=True — refused for live execution.")
        # P1 ships NO live request/response implementation. Even with a (hypothetical) transport, execution
        # is not implemented until its phase is authorized.
        raise ProviderDisabledError(
            f"{self.name}: live execution not implemented in AIG-P1 (contract/skeleton only).")


class OpenAIGatewayAdapter(AIAdapter):
    name = "ai.openai"
    canonical = "openai"
    model_env = "OPENAI_MODEL"      # optional request-level default; NOT an auth gate


class AnthropicGatewayAdapter(AIAdapter):
    name = "ai.anthropic"
    canonical = "anthropic"
    model_env = "ANTHROPIC_MODEL"


class GeminiGatewayAdapter(AIAdapter):
    name = "ai.gemini"
    canonical = "google_gemini"
    # D3 (CEO): dual auth, config-separated. is_configured() inherits the shared either/or contract
    # (AI-Studio key OR Vertex ADC trio) → identical to GatewayRouter.available("google_gemini").
    model_env = "GEMINI_MODEL"      # optional default for the AI-Studio path (Vertex uses VERTEX_MODEL)

    def auth_mode(self) -> Optional[str]:
        """Which Gemini auth path(s) are configured: 'ai_studio' | 'vertex_adc' | 'both' | None."""
        return provider_env.gemini_auth_mode(self.config)

    def health(self) -> Dict[str, Any]:
        h = super().health()
        h["auth_mode"] = self.auth_mode()
        return h


class DeepSeekGatewayAdapter(AIAdapter):
    name = "ai.deepseek"
    canonical = "deepseek"
    model_env = "DEEPSEEK_MODEL"


class DashScopeGatewayAdapter(AIAdapter):
    name = "ai.dashscope"
    canonical = "dashscope"
    model_env = "DASHSCOPE_MODEL"


# Canonical registry of the P1 adapters (name → class). Consumed by bootstrap.py.
GATEWAY_ADAPTERS: Dict[str, type] = {
    cls.name: cls
    for cls in (
        OpenAIGatewayAdapter, AnthropicGatewayAdapter, GeminiGatewayAdapter,
        DeepSeekGatewayAdapter, DashScopeGatewayAdapter,
    )
}
