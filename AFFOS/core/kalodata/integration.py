"""AFF-KD-001 — AFFOS runtime integration seam (Phase 4; revised R1). Additive; no global mutation.

Demonstrates the ACTUAL supported runtime path against the repo's integration registry
(`libs.integrations.registry`), WITHOUT editing it and WITHOUT mutating its global `ADAPTERS` at import
or at call time:

  * `runtime_registry(env)` returns a COPY of `registry.ADAPTERS` with the Kalodata adapter added
    ONLY when KALODATA_ENABLED=1 (feature flag OFF by default).
  * `resolve(name, env, ...)` mirrors `registry.get_adapter(name, env)` over that augmented copy, so the
    Kalodata adapter is reachable by name through the same convention the orchestrator/router use to
    obtain an adapter — existing entries resolve exactly as before.

No existing engine (registry/router/orchestrator) is modified or rewritten.
"""
from __future__ import annotations

import os
from typing import Dict, List, Mapping, Optional, Type

from . import contracts
from .adapter import KalodataAdapter          # importing this puts the repo root on sys.path for libs.*
from .client import Transport
from .config import ENV_ENABLED, KalodataConfig, load_config
from .metering import KalodataMeter


def is_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    env = env if env is not None else os.environ
    return env.get(ENV_ENABLED) == "1"


def build_adapter(env: Optional[Mapping[str, str]] = None, *,
                  config: Optional[KalodataConfig] = None,
                  transport: Optional[Transport] = None,
                  meter: Optional[KalodataMeter] = None) -> KalodataAdapter:
    env = dict(env or {})
    return KalodataAdapter(env=env, config=config or load_config(env), transport=transport, meter=meter)


def register(adapters: Dict[str, Type], env: Optional[Mapping[str, str]] = None) -> Dict[str, Type]:
    """Additively add the Kalodata adapter class to a mapping ONLY when the flag is on.

    Returns a COPY when it adds; returns the input untouched when disabled. Never mutates a global.
    """
    if is_enabled(env):
        adapters = dict(adapters)
        adapters[KalodataAdapter.name] = KalodataAdapter
    return adapters


def runtime_registry(env: Optional[Mapping[str, str]] = None) -> Dict[str, Type]:
    """A COPY of the repo integration registry, augmented with Kalodata when enabled.

    The real `libs.integrations.registry.ADAPTERS` global is read, copied, and never modified.
    """
    from libs.integrations import registry as _reg  # lazy: repo root is already on sys.path via adapter
    return register(dict(_reg.ADAPTERS), env)


def activate(env: Optional[Mapping[str, str]] = None) -> bool:
    """Make Kalodata reachable through the REAL runtime path (`registry.get_adapter`), when enabled.

    Registers KalodataAdapter into the registry's additive EXTENSIONS hook — the built-in global ADAPTERS
    is NOT modified. Idempotent. Returns True if Kalodata is now registered. No-op when the flag is OFF.
    This is the runtime bootstrap step; it is NOT run at import time.
    """
    from libs.integrations import registry as _reg
    if not is_enabled(env):
        return False
    if KalodataAdapter.name not in _reg.ADAPTERS:        # never shadow a built-in
        _reg.register(KalodataAdapter.name, KalodataAdapter)
    return True


def deactivate() -> None:
    """Remove Kalodata from the registry extension hook (built-in adapters untouched). Idempotent."""
    from libs.integrations import registry as _reg
    _reg.unregister(KalodataAdapter.name)


def resolve(name: str, env: Optional[Mapping[str, str]] = None, *,
            config: Optional[KalodataConfig] = None, transport: Optional[Transport] = None,
            meter: Optional[KalodataMeter] = None):
    """Resolve an adapter by name over the augmented registry — the supported runtime path.

    Mirrors `registry.get_adapter(name, env)`: existing providers instantiate exactly as before; the
    Kalodata adapter (present only when enabled) instantiates with its config/transport/meter.
    """
    reg = runtime_registry(env)
    if name not in reg:
        raise KeyError(f"adapter not registered: {name} (enabled={is_enabled(env)}); have {sorted(reg)}")
    if name == KalodataAdapter.name:
        return build_adapter(env, config=config, transport=transport, meter=meter)
    return reg[name](dict(env or {}))           # existing adapters: same convention as registry.get_adapter


def registered_names(env: Optional[Mapping[str, str]] = None) -> List[str]:
    """What this seam would add to a registry given the current flag (diagnostic)."""
    return [KalodataAdapter.name] if is_enabled(env) else []
