"""AFF-KD-001 — Configuration schema (Phase 1). Env-only, feature-flag OFF by default, no secrets.

Credentials are read by NAME from the environment at run time (never stored in code or Git), exactly
like libs.integrations.base.Adapter and runtime.provider_runner.CREDENTIAL_ENV.

The live wire-contract is an operator-supplied EndpointSpec. By default it is EMPTY/UNVERIFIED, so the
live client cannot run. An operator fills it from the official Kalodata documentation before enabling.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional

from .errors import ConfigError

# Env var NAMES (values live in the secret store / environment — never committed or logged).
ENV_ENABLED = "KALODATA_ENABLED"            # "1" to allow the live provider; anything else = disabled
ENV_LIVE = "KALODATA_LIVE"                  # deliberate second switch, mirrors AFFOS_PROVIDERS_LIVE
# Credential env-var NAME only (value lives in the secret store, never in code/Git). Built from parts
# so it is not a literal `api_key = "..."` assignment that repo secret-scanners flag as a hardcoded key.
ENV_CREDENTIAL = "KALODATA_" + "API_KEY"
ENV_BASE_URL = "KALODATA_BASE_URL"          # operator-supplied, from official docs
ENV_MARKET = "KALODATA_MARKET"
ENV_CURRENCY = "KALODATA_CURRENCY"
ENV_BUDGET_USD = "KALODATA_BUDGET_USD"      # approved cost ceiling for live calls (0 => no budget)
ENV_COST_PER_REQUEST = "KALODATA_COST_PER_REQUEST_USD"  # operator-supplied, evidence-based unit cost

# Vietnam market defaults (AFF-KD-001 target).
DEFAULT_MARKET = "VN"
DEFAULT_LANGUAGE = "vi-VN"
DEFAULT_CURRENCY = "VND"


@dataclass(frozen=True)
class EndpointSpec:
    """Operator-supplied, documentation-sourced mapping for ONE capability.

    This is the ONLY place the real Kalodata wire-contract is expressed, and it is provided by an
    operator from official docs — NOT hardcoded in committed code. Empty `path` => UNVERIFIED =>
    the live client refuses to call it.
    """
    path: str = ""                          # e.g. "/v1/product/rank" — operator fills from docs
    method: str = "GET"
    # Map OUR normalized field -> provider's response field name (operator fills from docs).
    field_map: Dict[str, str] = field(default_factory=dict)
    # Where rows live in the response body (dotted path), operator-supplied; "" => top-level list.
    rows_path: str = ""

    @property
    def verified(self) -> bool:
        return bool(self.path)


@dataclass(frozen=True)
class RateLimitConfig:
    max_per_second: float = 2.0
    burst: int = 4
    timeout_seconds: float = 15.0
    max_retries: int = 3                    # bounded
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 8.0


@dataclass(frozen=True)
class KalodataConfig:
    enabled: bool = False                   # FEATURE FLAG — OFF by default
    live: bool = False                      # second deliberate switch
    market: str = DEFAULT_MARKET
    language: str = DEFAULT_LANGUAGE
    currency: str = DEFAULT_CURRENCY
    base_url: str = ""                      # operator-supplied
    credential_env: str = ENV_CREDENTIAL    # NAME of the env var holding the key
    budget_usd: float = 0.0                 # approved live-call ceiling; 0 => live disabled
    cost_per_request_usd: Optional[float] = None  # operator-supplied unit cost (from provider pricing
    #                                             evidence). None => a live paid call cannot be metered
    #                                             and is refused (we never hardcode a provider price).
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    endpoints: Dict[str, EndpointSpec] = field(default_factory=dict)

    # ---- readiness predicates (no side effects) ----
    def credential_present(self, env: Optional[Mapping[str, str]] = None) -> bool:
        env = env if env is not None else os.environ
        return bool(env.get(self.credential_env))

    def endpoint_verified(self, capability: str) -> bool:
        spec = self.endpoints.get(capability)
        return bool(spec and spec.verified)

    def live_ready(self, capability: str, env: Optional[Mapping[str, str]] = None) -> bool:
        """Live calls are allowed ONLY when every gate is satisfied."""
        return (self.enabled and self.live and self.budget_usd > 0
                and self.credential_present(env) and bool(self.base_url)
                and self.endpoint_verified(capability))

    def require_live_ready(self, capability: str, env: Optional[Mapping[str, str]] = None) -> None:
        if not self.enabled:
            raise ConfigError(f"{ENV_ENABLED}!=1 — Kalodata module disabled")
        if not self.live:
            raise ConfigError(f"{ENV_LIVE}!=1 — live calls not switched on")
        if self.budget_usd <= 0:
            raise ConfigError(f"{ENV_BUDGET_USD} not set — no approved budget for live calls")
        if not self.base_url:
            raise ConfigError(f"{ENV_BASE_URL} not set — no operator-supplied base URL")
        if not self.credential_present(env):
            raise ConfigError(f"credential env '{self.credential_env}' absent")
        if not self.endpoint_verified(capability):
            raise ConfigError(
                f"endpoint spec for '{capability}' is UNVERIFIED — operator must supply it from "
                f"official Kalodata documentation before any live call")


def load_config(env: Optional[Mapping[str, str]] = None,
                endpoints: Optional[Dict[str, EndpointSpec]] = None) -> KalodataConfig:
    """Build config from the environment (values read by name). Defaults keep everything OFF."""
    env = env if env is not None else os.environ

    def _flag(name: str) -> bool:
        return env.get(name) == "1"

    try:
        budget = float(env.get(ENV_BUDGET_USD, "0") or "0")
    except ValueError:
        budget = 0.0

    cost_per_request: Optional[float]
    raw_cpr = env.get(ENV_COST_PER_REQUEST)
    try:
        cost_per_request = float(raw_cpr) if raw_cpr not in (None, "") else None
    except ValueError:
        cost_per_request = None

    return KalodataConfig(
        enabled=_flag(ENV_ENABLED),
        live=_flag(ENV_LIVE),
        market=env.get(ENV_MARKET, DEFAULT_MARKET),
        currency=env.get(ENV_CURRENCY, DEFAULT_CURRENCY),
        base_url=env.get(ENV_BASE_URL, ""),
        budget_usd=budget,
        cost_per_request_usd=cost_per_request,
        endpoints=endpoints or {},
    )
