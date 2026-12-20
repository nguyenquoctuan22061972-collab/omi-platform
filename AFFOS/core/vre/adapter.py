"""AFFOS-VRE-001 — Provider-neutral Render Adapter facade + provider registry.

RenderAdapter subclasses libs.integrations.base.Adapter (the repo's env-only, dry-run adapter contract).
By default it resolves to the OFFLINE mock provider — dry-run-safe, zero cost. It resolves to the inert
live provider (Creatomate first) ONLY when config.live_ready(...) AND an operator transport is supplied;
even then the live client refuses unless every gate passes.

Creatomate is the FIRST adapter but the interface stays provider-neutral: a second provider plugs in via
the same registry (currently a conformance stub — no paid second provider).
"""
from __future__ import annotations

import os
import sys
from typing import Callable, List, Mapping, Optional

# Make the repo root importable so we reuse libs.integrations.base.Adapter (no fork).
_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from libs.integrations.base import Adapter as _BaseAdapter  # noqa: E402

from . import contracts
from .config import OP_SUBMIT, VreConfig, load_config
from .contracts import Artifact, RenderJob, RenderProvider, RenderSpec
from .creatomate_adapter import PROVIDER_ID as CREATOMATE, CreatomateProvider
from .metering import VreMeter
from .mock_provider import MockRenderProvider

# Live provider constructors by id. Creatomate is first; others are not implemented live (stub only).
LIVE_PROVIDERS = {CREATOMATE: CreatomateProvider}


def resolve_provider(config: VreConfig, *, transport=None, env: Optional[Mapping[str, str]] = None,
                     meter: Optional[VreMeter] = None,
                     operation: str = OP_SUBMIT) -> RenderProvider:
    """Mock unless the whole live chain is ready AND a transport is present AND the provider is known."""
    if (config.live_ready(operation, env) and transport is not None
            and config.provider in LIVE_PROVIDERS):
        ctor = LIVE_PROVIDERS[config.provider]
        return ctor(config, transport=transport, env=env, meter=meter)
    return MockRenderProvider()


class RenderAdapter(_BaseAdapter):
    """Repo-standard adapter facade for the VRE. Env-only, dry-run-safe (mock) by default."""

    name = "vre"

    def __init__(self, env: Optional[Mapping[str, str]] = None, *, config: Optional[VreConfig] = None,
                 transport=None, meter: Optional[VreMeter] = None):
        self.required_env = []                       # no env is REQUIRED for the dry-run (mock) default
        super().__init__(env or {})
        self._env = dict(env or {})
        self.config = config or load_config(self._env)
        self._transport = transport
        self._meter = meter
        self._cached = None            # resolved provider, cached so job state persists across calls

    def health(self) -> dict:
        base = super().health()
        base.update(
            provider=self.config.provider, market=self.config.market, currency=self.config.currency,
            enabled=self.config.enabled, live=self.config.live,
            live_capable=self.config.live_ready(OP_SUBMIT, self._env) and self._transport is not None,
            known_providers=sorted(LIVE_PROVIDERS),
            mode="live" if (self.config.live and self._transport is not None
                            and self.config.provider in LIVE_PROVIDERS) else "dry-run/mock")
        return base

    def provider(self, operation: str = OP_SUBMIT) -> RenderProvider:
        # Cache the resolved provider so the mock's in-process job state persists across
        # submit -> poll -> fetch -> cancel on this adapter instance.
        if self._cached is None:
            self._cached = resolve_provider(self.config, transport=self._transport, env=self._env,
                                            meter=self._meter, operation=operation)
        return self._cached

    # ---- provider-neutral lifecycle delegation ----
    def submit(self, spec: RenderSpec) -> RenderJob:
        return self.provider(OP_SUBMIT).submit(spec)

    def poll(self, job_id: str) -> RenderJob:
        return self.provider(contracts.POLL).poll(job_id)

    def fetch_artifact(self, job_id: str) -> Artifact:
        return self.provider(contracts.FETCH).fetch_artifact(job_id)

    def cancel(self, job_id: str) -> RenderJob:
        return self.provider(contracts.CANCEL).cancel(job_id)

    def capabilities(self) -> List[str]:
        return list(contracts.CAPABILITIES)
