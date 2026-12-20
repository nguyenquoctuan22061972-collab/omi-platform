"""AFFOS AI Gateway — bootstrap / teardown (AIG-P1).

CALLABLE, NOT AUTO-RUN. Importing this module does NOTHING to the registry. A real serving entrypoint must
call `bootstrap_ai_gateway(env)` explicitly — and none exists today (R1.1 §R4: `_EXTENSIONS` is not wired
into any long-lived serving runtime; that integration is a separate, future-authorized work item).

Behavior (R1.1 §R4/§R6):
  * Feature flag AI_GATEWAY_ENABLED is OFF by default → bootstrap is a no-op (nothing registered).
  * When ON, registers the inert `ai.*` adapters into the EXISTING additive hook
    `libs.integrations.registry._EXTENSIONS` via `registry.register()` — the built-in `ADAPTERS` global is
    never mutated (register() refuses to shadow a built-in).
  * Records the EXACT (name → class) it registered and returns the names. Idempotent (skips names already
    present).
  * Fail-safe: a failure registering one adapter never breaks startup (fail-closed — that adapter stays
    unavailable).
  * Teardown unregisters EXACTLY the recorded names, one call per name, and ONLY when the live registry
    entry is STILL the exact class the Gateway registered (P1.2 fix #2 — identity ownership). If another
    module has replaced the name with a different class, the Gateway does NOT unregister it (the foreign
    adapter is left intact) and drops its own stale record. NO wildcard (`registry.unregister` takes a
    single literal name; it has no glob support — R1.1 §R6.1).

The registry import is done lazily inside the functions so importing this module has no side effect and
no import-time dependency wiring.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional

from .adapters.base import GATEWAY_ADAPTERS

GATEWAY_FLAG = "AI_GATEWAY_ENABLED"

# (name -> class) this process registered, kept so teardown can unregister exactly those — and only while
# the live registry entry is STILL that exact class (identity ownership, P1.2 fix #2).
_REGISTERED: Dict[str, type] = {}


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
            _REGISTERED[name] = cls   # record (name -> class) ONLY for what this process actually registered
        except Exception:
            # Fail-safe: an adapter that cannot register must not break startup. It stays unavailable.
            continue
    return newly


def registered_names() -> List[str]:
    """The exact adapter names this process registered via bootstrap (diagnostic)."""
    return list(_REGISTERED.keys())


def teardown_ai_gateway(names: Optional[List[str]] = None) -> List[str]:
    """Unregister EXACTLY the Gateway's own adapters, one per name. No wildcard. Returns names removed.

    P1.2 fix #2 (identity ownership): a name is unregistered ONLY if BOTH hold —
      (1) it is in `_REGISTERED` (this process registered it), AND
      (2) the LIVE registry entry is STILL the exact class we registered (`registered_extensions()[name]
          is our class`).
    If another module replaced the name with a different class, condition (2) fails: the foreign adapter
    is LEFT INTACT and we drop our now-stale ownership record. Built-ins and foreign extensions are never
    touched, even if passed explicitly in `names`.
    """
    from libs.integrations import registry as _reg  # lazy
    targets = list(names) if names is not None else list(_REGISTERED.keys())
    live_ext = _reg.registered_extensions()
    removed: List[str] = []
    for name in targets:
        owned_cls = _REGISTERED.get(name)
        if owned_cls is None:
            continue  # ownership guard: we never registered this name (foreign/built-in) — leave it
        if name in _reg.ADAPTERS:
            continue  # defensive: a built-in is never in _REGISTERED, but never touch one regardless
        if live_ext.get(name) is not owned_cls:
            # Another module replaced our class at this name → do NOT remove the foreign adapter.
            _REGISTERED.pop(name, None)   # drop our stale claim; we no longer own this name
            continue
        try:
            _reg.unregister(name)       # single literal name — no glob/wildcard
        except Exception:
            continue
        removed.append(name)
        _REGISTERED.pop(name, None)
    return removed
