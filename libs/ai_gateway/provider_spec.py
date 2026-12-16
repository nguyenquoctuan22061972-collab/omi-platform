"""AFFOS AI Gateway — per-provider protocol specs (AIG-P2).

Static, declarative metadata describing HOW each canonical provider's request is shaped and authenticated.
Pure data — NO network, NO HTTP import, NO secret literals. Base URLs are documented endpoints (design §R2,
access 2026-12-15); the Gateway itself performs no I/O — an operator-injected transport does (AIG-P2+).

Two dialects:
  * "chat_completions" — OpenAI-style Chat Completions. Used by OpenAI, DeepSeek, Alibaba DashScope
    (international compatible-mode), and Google Gemini via its OpenAI-compatible endpoint (AI-Studio key).
  * "anthropic"        — Anthropic native Messages API (system split out, x-api-key + version header).

Auth schemes construct a header from a configuration value (an env-provided API key in P2). No real
credential is embedded; the value comes from the adapter's env-sourced config at call time.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

DIALECT_CHAT = "chat_completions"
DIALECT_ANTHROPIC = "anthropic"

# Current Anthropic version header (design R1.1 §R2; legacy 2023-06-01 also valid).
ANTHROPIC_VERSION = "2026-10-21"


@dataclass(frozen=True)
class ProviderSpec:
    canonical: str
    dialect: str
    base_url: str              # documented default endpoint; operator transport may route elsewhere
    path: str                  # request path appended to base_url
    auth_scheme: str           # "bearer" | "x-api-key"
    api_key_env: str           # which env key holds the credential (read from adapter config)
    base_url_env: str          # optional operator override env var (e.g. a local mock/proxy base)
    api_version: Optional[str] = None  # anthropic only

    def endpoint(self, config: Dict[str, str]) -> str:
        base = (config.get(self.base_url_env) or self.base_url).rstrip("/")
        return base + self.path


_SPECS: Dict[str, ProviderSpec] = {
    "openai": ProviderSpec(
        canonical="openai", dialect=DIALECT_CHAT,
        base_url="https://api.openai.com/v1", path="/chat/completions",
        auth_scheme="bearer", api_key_env="OPENAI_API_KEY", base_url_env="OPENAI_BASE_URL"),
    "deepseek": ProviderSpec(
        canonical="deepseek", dialect=DIALECT_CHAT,
        base_url="https://api.deepseek.com/v1", path="/chat/completions",
        auth_scheme="bearer", api_key_env="DEEPSEEK_API_KEY", base_url_env="DEEPSEEK_BASE_URL"),
    "dashscope": ProviderSpec(
        canonical="dashscope", dialect=DIALECT_CHAT,
        base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1", path="/chat/completions",
        auth_scheme="bearer", api_key_env="DASHSCOPE_API_KEY", base_url_env="DASHSCOPE_BASE_URL"),
    "google_gemini": ProviderSpec(
        # AI-Studio key path via Google's OpenAI-compatible endpoint. The Vertex ADC path needs an
        # operator-minted access token and is a documented capability gap in AIG-P2 (see serialization).
        canonical="google_gemini", dialect=DIALECT_CHAT,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai", path="/chat/completions",
        auth_scheme="bearer", api_key_env="GEMINI_API_KEY", base_url_env="GEMINI_BASE_URL"),
    "anthropic": ProviderSpec(
        canonical="anthropic", dialect=DIALECT_ANTHROPIC,
        base_url="https://api.anthropic.com", path="/v1/messages",
        auth_scheme="x-api-key", api_key_env="ANTHROPIC_API_KEY", base_url_env="ANTHROPIC_BASE_URL",
        api_version=ANTHROPIC_VERSION),
}


def spec_for(canonical: str) -> ProviderSpec:
    try:
        return _SPECS[canonical]
    except KeyError:
        raise KeyError(f"no provider spec for canonical id: {canonical!r}")


def all_specs() -> Dict[str, ProviderSpec]:
    return dict(_SPECS)
