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
from .. import provider_spec  # per-provider protocol spec (AIG-P2)
from ..execution import run_live  # live execution engine (AIG-P2)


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

    def spec(self) -> "provider_spec.ProviderSpec":
        """The provider protocol spec (dialect, endpoint, auth) for this adapter's canonical id."""
        return provider_spec.spec_for(self.canonical)

    def capabilities(self) -> Dict[str, Any]:
        """Honest AIG-P2 capabilities: what the ADAPTER CODE implements, verified by MOCK tests only —
        NOT verified against a live provider. Unsupported features are reported False, never simulated."""
        return {"streaming": False,          # not implemented in P2 (serialize refuses stream=True)
                "tools": True,               # request/response tool shape implemented (mock-verified)
                "multimodal": False,         # text-only messages in P2 (serialize refuses non-text)
                "reasoning": False,          # not modeled in P2
                "usage_fields": ["input_tokens", "output_tokens", "total_tokens", "cached_input_tokens"],
                "verified": "mock-only",     # no live provider call has validated these
                "dialect": self.spec().dialect}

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
        """Execute one call via an operator-injected cancellable transport (AIG-P2).

        Guard order (preserved from P1, mirrors the proven Kalodata pattern — refuse before any attempt):
          * transport is None            -> ProviderDisabledError (Gateway stays inert without a transport)
          * transport not cancellable    -> ConfigError (refused)
        With a cancellable transport, AIG-P2 performs the real request/response flow: serialize the request,
        hand the descriptor to the transport (which does the I/O — the Gateway imports NO HTTP client),
        then normalize the response or map the error. No credential or network is used by the Gateway here;
        in tests the transport is a mock returning canned bodies.
        """
        if transport is None:
            raise ProviderDisabledError(
                f"{self.name}: no transport injected — the Gateway performs no I/O itself. Live execution "
                f"requires an operator-wired cancellable transport (and, for real use, approved budget and "
                f"a verified endpoint). Not activated in Production.")
        if not is_cancellable(transport):
            raise ConfigError(
                f"{self.name}: transport does not declare cancellable=True — refused for live execution.")
        return run_live(self.name, self.spec(), self.config, req, transport, cancel)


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
