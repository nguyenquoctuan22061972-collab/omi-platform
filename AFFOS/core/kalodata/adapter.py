"""AFF-KD-001 — Kalodata adapter + provider resolution (Phase 2).

KalodataAdapter subclasses libs.integrations.base.Adapter (the repo's env-only, dry-run adapter
contract). By default it resolves to the OFFLINE mock provider — dry-run-safe, zero cost. It resolves
to the inert live client ONLY when config.live_ready(...) AND an operator transport is supplied; even
then the live client refuses unless every gate passes.
"""
from __future__ import annotations

import os
import sys
from typing import Callable, List, Mapping, Optional

# Make the repo root importable so we can reuse libs.integrations.base.Adapter (no fork).
_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from libs.integrations.base import Adapter as _BaseAdapter  # noqa: E402

from . import contracts
from .client import LiveKalodataClient, Transport
from .config import KalodataConfig, load_config
from .metering import KalodataMeter
from .mock_provider import MockKalodataProvider


def resolve_provider(config: KalodataConfig, *, transport: Optional[Transport] = None,
                     env: Optional[Mapping[str, str]] = None,
                     meter: Optional[KalodataMeter] = None,
                     capability: str = contracts.PRODUCT_RANKING) -> contracts.KalodataProvider:
    """Mock unless the whole live chain is ready AND a transport is present."""
    if config.live_ready(capability, env) and transport is not None:
        return LiveKalodataClient(config, transport=transport, env=env, meter=meter)
    return MockKalodataProvider()


class KalodataAdapter(_BaseAdapter):
    """Repo-standard adapter facade for the Kalodata provider. Env-only, dry-run-safe by default."""

    name = "kalodata"

    def __init__(self, env: Optional[Mapping[str, str]] = None, *,
                 config: Optional[KalodataConfig] = None,
                 transport: Optional[Transport] = None,
                 meter: Optional[KalodataMeter] = None):
        self.required_env = []                       # no env is REQUIRED for the dry-run (mock) default
        super().__init__(env or {})
        self._env = dict(env or {})
        self.config = config or load_config(self._env)
        self._transport = transport
        self._meter = meter

    def health(self) -> dict:
        base = super().health()
        base.update(
            provider="kalodata", market=self.config.market, currency=self.config.currency,
            enabled=self.config.enabled, live=self.config.live,
            live_capable=any(self.config.live_ready(c, self._env) for c in contracts.CAPABILITIES),
            mode="live" if (self.config.live and self._transport is not None) else "dry-run/mock")
        return base

    def provider(self, capability: str = contracts.PRODUCT_RANKING) -> contracts.KalodataProvider:
        return resolve_provider(self.config, transport=self._transport, env=self._env,
                                meter=self._meter, capability=capability)

    def fetch(self, query: contracts.Query) -> contracts.ProviderResponse:
        """Resolve a provider for this capability and fetch. Mock by default (no cost, no network)."""
        return self.provider(query.capability).fetch(query)

    def capabilities(self) -> List[str]:
        return list(contracts.CAPABILITIES)
