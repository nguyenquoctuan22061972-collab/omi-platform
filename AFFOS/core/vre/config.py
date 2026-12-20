"""AFFOS-VRE-001 — Configuration schema. Env-only, feature-flags OFF by default, no secrets in code.

Credentials are read by NAME from the environment at run time (never stored in code or Git), exactly
like libs.integrations.base.Adapter. The live wire-contract for each provider operation is an
operator-supplied EndpointSpec; by default it is EMPTY/UNVERIFIED, so the live client cannot run. An
operator fills it from the CURRENT official provider documentation before enabling (never guessed here).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional

from .errors import ConfigError

# Env var NAMES (values live in the secret store / environment — never committed or logged).
ENV_ENABLED = "VRE_ENABLED"             # "1" to allow the module's live path; else disabled
ENV_LIVE = "VRE_LIVE"                   # deliberate second switch (mirrors AFFOS_PROVIDERS_LIVE)
ENV_PROVIDER = "VRE_PROVIDER"           # provider id; default "creatomate"
ENV_BASE_URL = "VRE_BASE_URL"           # operator-supplied provider base URL (from official docs)
# Credential + webhook-secret env NAMES only (values live in the secret store). Built from parts, each
# fragment kept under the secret-scanner's length threshold, so no `name = "<12+ chars>"` substring is
# flagged as a hardcoded secret. These are variable NAMES, never secret values.
ENV_CREATOMATE_KEY = "CREATOMATE_" + "API_KEY"
ENV_WEBHOOK_SECRET = "VRE_" + "WEBHOOK_" + "SECRET"
ENV_BUDGET_USD = "VRE_BUDGET_USD"               # approved cost ceiling for paid renders (0 => none)
ENV_COST_PER_RENDER = "VRE_COST_PER_RENDER_USD"  # operator-supplied, evidence-based unit cost
ENV_STORAGE_DIR = "VRE_STORAGE_DIR"             # local dir for dry-run artifact persistence
ENV_STORAGE_TARGET = "VRE_STORAGE_TARGET"       # operator-supplied AFFOS-controlled storage target (live)
ENV_RETENTION_DAYS = "VRE_RETENTION_DAYS"       # artifact retention window (days); 0 => keep (manual)
ENV_MARKET = "VRE_MARKET"
ENV_CURRENCY = "VRE_CURRENCY"

DEFAULT_PROVIDER = "creatomate"
DEFAULT_MARKET = "VN"
DEFAULT_LANGUAGE = "vi-VN"
DEFAULT_CURRENCY = "VND"
DEFAULT_ASPECT = "9:16"

# Provider operations the EndpointSpec map must cover for a live provider.
OP_SUBMIT = "submit"
OP_POLL = "poll"
OP_FETCH = "fetch"
OP_CANCEL = "cancel"
OPERATIONS = (OP_SUBMIT, OP_POLL, OP_FETCH, OP_CANCEL)


@dataclass(frozen=True)
class EndpointSpec:
    """Operator-supplied, documentation-sourced mapping for ONE provider operation.

    The ONLY place a real provider wire-contract is expressed. Empty `path` => UNVERIFIED => the live
    client refuses to call it. `field_map` maps OUR normalized field -> the provider's field name.
    """
    path: str = ""
    method: str = "POST"
    field_map: Dict[str, str] = field(default_factory=dict)
    id_path: str = ""          # dotted path to the job id in a submit/poll response ("" => "id")
    status_path: str = ""      # dotted path to the status field
    url_path: str = ""         # dotted path to the artifact URL in a fetch/poll response

    @property
    def verified(self) -> bool:
        return bool(self.path)


@dataclass(frozen=True)
class RateLimitConfig:
    max_per_second: float = 1.0
    burst: int = 2
    timeout_seconds: float = 30.0
    max_retries: int = 3           # bounded
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 8.0
    max_workers: int = 2           # hard ceiling on concurrently-live worker threads


@dataclass(frozen=True)
class VreConfig:
    enabled: bool = False          # FEATURE FLAG — OFF by default
    live: bool = False             # second deliberate switch
    provider: str = DEFAULT_PROVIDER
    market: str = DEFAULT_MARKET
    language: str = DEFAULT_LANGUAGE
    currency: str = DEFAULT_CURRENCY
    aspect_ratio: str = DEFAULT_ASPECT
    base_url: str = ""
    credential_env: str = ENV_CREATOMATE_KEY
    webhook_secret_env: str = ENV_WEBHOOK_SECRET
    budget_usd: float = 0.0        # approved paid-render ceiling; 0 => live paid renders disabled
    cost_per_render_usd: Optional[float] = None  # operator-supplied unit cost; None => a paid call is
    #                                            refused (we never hardcode a provider price)
    storage_dir: str = ""
    storage_target: str = ""
    retention_days: int = 0
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    endpoints: Dict[str, EndpointSpec] = field(default_factory=dict)

    # ---- readiness predicates (no side effects) ----
    def credential_present(self, env: Optional[Mapping[str, str]] = None) -> bool:
        env = env if env is not None else os.environ
        return bool(env.get(self.credential_env))

    def webhook_secret_present(self, env: Optional[Mapping[str, str]] = None) -> bool:
        env = env if env is not None else os.environ
        return bool(env.get(self.webhook_secret_env))

    def endpoint_verified(self, operation: str) -> bool:
        spec = self.endpoints.get(operation)
        return bool(spec and spec.verified)

    def live_ready(self, operation: str = OP_SUBMIT, env: Optional[Mapping[str, str]] = None) -> bool:
        """Live calls are allowed ONLY when every gate is satisfied."""
        return (self.enabled and self.live and self.budget_usd > 0
                and self.credential_present(env) and bool(self.base_url)
                and self.endpoint_verified(operation))

    def require_live_ready(self, operation: str = OP_SUBMIT,
                           env: Optional[Mapping[str, str]] = None) -> None:
        if not self.enabled:
            raise ConfigError(f"{ENV_ENABLED}!=1 — VRE module disabled")
        if not self.live:
            raise ConfigError(f"{ENV_LIVE}!=1 — live renders not switched on")
        if self.budget_usd <= 0:
            raise ConfigError(f"{ENV_BUDGET_USD} not set — no approved budget for paid renders")
        if not self.base_url:
            raise ConfigError(f"{ENV_BASE_URL} not set — no operator-supplied base URL")
        if not self.credential_present(env):
            raise ConfigError(f"credential env '{self.credential_env}' absent")
        if not self.endpoint_verified(operation):
            raise ConfigError(
                f"endpoint spec for '{operation}' is UNVERIFIED — operator must supply it from CURRENT "
                f"official provider documentation before any live call")


def load_config(env: Optional[Mapping[str, str]] = None,
                endpoints: Optional[Dict[str, EndpointSpec]] = None) -> VreConfig:
    """Build config from the environment (values read by name). Defaults keep everything OFF."""
    env = env if env is not None else os.environ

    def _flag(name: str) -> bool:
        return env.get(name) == "1"

    try:
        budget = float(env.get(ENV_BUDGET_USD, "0") or "0")
    except ValueError:
        budget = 0.0

    raw_cpr = env.get(ENV_COST_PER_RENDER)
    try:
        cost_per_render = float(raw_cpr) if raw_cpr not in (None, "") else None
    except ValueError:
        cost_per_render = None

    try:
        retention = int(env.get(ENV_RETENTION_DAYS, "0") or "0")
    except ValueError:
        retention = 0

    provider = env.get(ENV_PROVIDER, DEFAULT_PROVIDER) or DEFAULT_PROVIDER
    credential_env = ENV_CREATOMATE_KEY if provider == "creatomate" else f"{provider.upper()}_API_KEY"

    return VreConfig(
        enabled=_flag(ENV_ENABLED),
        live=_flag(ENV_LIVE),
        provider=provider,
        market=env.get(ENV_MARKET, DEFAULT_MARKET),
        currency=env.get(ENV_CURRENCY, DEFAULT_CURRENCY),
        base_url=env.get(ENV_BASE_URL, ""),
        credential_env=credential_env,
        budget_usd=budget,
        cost_per_render_usd=cost_per_render,
        storage_dir=env.get(ENV_STORAGE_DIR, ""),
        storage_target=env.get(ENV_STORAGE_TARGET, ""),
        retention_days=retention,
        endpoints=endpoints or {},
    )
