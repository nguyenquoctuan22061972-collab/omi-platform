"""AFF-KD-001 — AFFOS integration seam (Phase 4). Additive; does NOT edit registry/router/orchestrator.

The repo's integration registry (libs.integrations.registry.ADAPTERS) is left untouched. This module
provides an explicit, feature-flagged seam an operator uses to register the Kalodata adapter into a
registry mapping AT RUNTIME — only when KALODATA_ENABLED=1. Disabled by default: register() is a no-op
unless the flag is set. No existing engine is modified or rewritten.
"""
from __future__ import annotations

import os
from typing import Dict, Mapping, Optional, Type

from .adapter import KalodataAdapter
from .client import Transport
from .config import ENV_ENABLED, KalodataConfig, load_config


def is_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    env = env if env is not None else os.environ
    return env.get(ENV_ENABLED) == "1"


def build_adapter(env: Optional[Mapping[str, str]] = None, *,
                  config: Optional[KalodataConfig] = None,
                  transport: Optional[Transport] = None) -> KalodataAdapter:
    env = dict(env or {})
    return KalodataAdapter(env=env, config=config or load_config(env), transport=transport)


def register(adapters: Dict[str, Type], env: Optional[Mapping[str, str]] = None) -> Dict[str, Type]:
    """Additively register the Kalodata adapter class into a COPY-friendly mapping.

    Mutates and returns the given `adapters` dict ONLY when the feature flag is on. Pass a copy of the
    repo registry (never the global) — this never touches libs.integrations.registry at import time.
    """
    if is_enabled(env):
        adapters = dict(adapters)
        adapters[KalodataAdapter.name] = KalodataAdapter
    return adapters


def registered_names(env: Optional[Mapping[str, str]] = None) -> list:
    """What this seam would add to a registry given the current flag (diagnostic)."""
    return [KalodataAdapter.name] if is_enabled(env) else []
