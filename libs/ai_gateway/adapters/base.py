"""AFFOS AI Gateway — adapter base + inert per-provider adapters (AIG-P1).

Every adapter is DRY-RUN / INERT in P1:
  * credentials are read from env ONLY (no secret literals, mirrors libs/integrations/base.Adapter);
  * `capabilities()` reports everything FALSE/empty — no feature is claimed from an interface alone;
  * `execute()` REQUIRES an operator-injected cancellable transport. With none (the default in P1) it
    raises ProviderDisabledError BEFORE any call — proving inertness. No HTTP client is imported.

The five inert provider adapters (one per canonical id) live here; the design authorizes adding necessary
files under libs/ai_gateway/, but these are small and belong with the base, so they are kept in this file.
Their `required_env` is DESIGN METADATA for availability checks — reading it never performs I/O.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from ..contract import AIRequest, AIResponse
from ..errors import ProviderDisabledError, ConfigError
from ..transport import AITransport, is_cancellable


class AIAdapter:
    """Base AI provider adapter. Subclasses set `name`, `canonical`, `required_env`.

    `name` is the registry key (always `ai.`-prefixed so it can never shadow a built-in adapter).
    """
    name: str = "ai.base"
    canonical: str = "base"
    required_env: List[str] = []

    def __init__(self, env: Optional[Mapping[str, str]] = None):
        env = env or {}
        # Env-only; no secret literal accepted via code. Reading env performs no network I/O.
        self.config: Dict[str, str] = {k: env.get(k, "") for k in self.required_env}

    def is_configured(self) -> bool:
        return bool(self.required_env) and all(self.config.get(k) for k in self.required_env)

    def capabilities(self) -> Dict[str, Any]:
        """Honest default: nothing proven. A real adapter verifies these against recorded fixtures (P2+)."""
        return {"streaming": False, "tools": False, "multimodal": False,
                "reasoning": False, "usage_fields": []}

    def health(self) -> Dict[str, Any]:
        return {"adapter": self.name, "canonical": self.canonical,
                "configured": self.is_configured(),
                "missing_env": [k for k in self.required_env if not self.config.get(k)],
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
    required_env = ["OPENAI_API_KEY", "OPENAI_MODEL"]


class AnthropicGatewayAdapter(AIAdapter):
    name = "ai.anthropic"
    canonical = "anthropic"
    required_env = ["ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"]


class GeminiGatewayAdapter(AIAdapter):
    name = "ai.gemini"
    canonical = "google_gemini"
    # D3 (CEO): dual auth, config-separated. Availability is satisfied by EITHER an AI-Studio key OR the
    # Vertex ADC trio; see router.available(). required_env lists the AI-Studio path for is_configured();
    # the Vertex path is validated in the router's availability logic.
    required_env = ["GEMINI_API_KEY", "GEMINI_MODEL"]


class DeepSeekGatewayAdapter(AIAdapter):
    name = "ai.deepseek"
    canonical = "deepseek"
    required_env = ["DEEPSEEK_API_KEY", "DEEPSEEK_MODEL"]


class DashScopeGatewayAdapter(AIAdapter):
    name = "ai.dashscope"
    canonical = "dashscope"
    required_env = ["DASHSCOPE_API_KEY", "DASHSCOPE_MODEL"]


# Canonical registry of the P1 adapters (name → class). Consumed by bootstrap.py.
GATEWAY_ADAPTERS: Dict[str, type] = {
    cls.name: cls
    for cls in (
        OpenAIGatewayAdapter, AnthropicGatewayAdapter, GeminiGatewayAdapter,
        DeepSeekGatewayAdapter, DashScopeGatewayAdapter,
    )
}
