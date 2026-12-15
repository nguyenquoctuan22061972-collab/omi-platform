"""AFFOS AI Gateway — bootstrap / teardown (AIG-P1).

CALLABLE, NOT AUTO-RUN. Importing this module does NOTHING to the registry. A real serving entrypoint must
call `bootstrap_ai_gateway(env)` explicitly — and none exists today (R1.1 §R4: `_EXTENSIONS` is not wired
into any long-lived serving runtime; that integration is a separate, future-authorized work item).

Behavior (R1.1 §R4/§R6):
  * Feature flag AI_GATEWAY_ENABLED is OFF by default → bootstrap is a no-op (nothing registered).
  * When ON, registers the inert `ai.*` adapters into the EXISTING additive hook
    `libs.integrations.registry._EXTENSIONS` via `registry.register()` — the built-in `ADAPTERS` global is
    never mutated (register() refuses to shadow a built-in).
  * Records the EXACT names it registered and returns them. Idempotent (skips names already present).
  * Fail-safe: a failure registering one adapter never breaks startup (fail-closed — that adapter stays
    unavailable).
  * Teardown unregisters EXACTLY the recorded names, one call per name. NO wildcard (`registry.unregister`
    takes a single literal name; it has no glob support — R1.1 §R6.1).

The registry import is done lazily inside the functions so importing this module has no side effect and
no import-time dependency wiring.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional

from .adapters.base import GATEWAY_ADAPTERS

GATEWAY_FLAG = "AI_GATEWAY_ENABLED"

# Names this process registered, kept so teardown can unregister exactly those (and only those).
_REGISTERED: List[str] = []


def _truthy(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def is_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    env = env or {}
    return _truthy(env.get(GATEWAY_FLAG, ""))


def bootstrap_ai_gateway(env: Optional[Mapping[str, str]] = None) -> List[str]:
    """Flag-gated, fail-safe registration of the inert ai.* adapters. Returns names actually registered.

    No-op (returns []) unless AI_GATEWAY_ENABLED is truthy. NEVER raises. NOT run at import time.
    """
    env = env or {}
    if not is_enabled(env):
        return []
    from libs.integrations import registry as _reg  # lazy: no import-time wiring

    newly: List[str] = []
    existing_ext = _reg.registered_extensions()
    for name, cls in GATEWAY_ADAPTERS.items():
        try:
            if name in _reg.ADAPTERS:
                # Never shadow a built-in (the ai. prefix makes this impossible, but stay defensive).
                continue
            if name in existing_ext:
                # P1.1 fix #2 (ownership): the name is ALREADY an extension. Either WE registered it in a
                # prior call (it is in _REGISTERED → idempotent no-op), or ANOTHER module owns it (a
                # collision, e.g. a foreign "ai.openai"). In the foreign case we must NOT overwrite it and
                # must NOT claim ownership — we never record a name we did not register ourselves, so
                # teardown can never remove another module's extension.
                continue
            _reg.register(name, cls)
            newly.append(name)
            if name not in _REGISTERED:
                _REGISTERED.append(name)   # record ONLY names this process actually registered
        except Exception:
            # Fail-safe: an adapter that cannot register must not break startup. It stays unavailable.
            continue
    return newly


def registered_names() -> List[str]:
    """The exact adapter names this process registered via bootstrap (diagnostic)."""
    return list(_REGISTERED)


def teardown_ai_gateway(names: Optional[List[str]] = None) -> List[str]:
    """Unregister EXACTLY the Gateway's own adapter names, one per name. No wildcard. Returns names removed.

    P1.1 fix #2 (ownership): a name is unregistered ONLY if it is in `_REGISTERED` — i.e. this process
    actually registered it. Built-in adapters and extensions registered by OTHER modules (e.g. Kalodata,
    or a foreign "ai.openai") are therefore never touched, even if passed explicitly in `names`. Removal
    from `_REGISTERED` happens only on a successful unregister, keeping the ownership record in sync.
    """
    from libs.integrations import registry as _reg  # lazy
    targets = list(names) if names is not None else list(_REGISTERED)
    removed: List[str] = []
    for name in targets:
        if name not in _REGISTERED:
            continue  # ownership guard: never remove what we did not register (incl. built-ins/foreign)
        if name in _reg.ADAPTERS:
            continue  # defensive: a built-in is never in _REGISTERED, but never touch one regardless
        try:
            _reg.unregister(name)       # single literal name — no glob/wildcard
        except Exception:
            continue
        removed.append(name)
        _REGISTERED.remove(name)
    return removed
