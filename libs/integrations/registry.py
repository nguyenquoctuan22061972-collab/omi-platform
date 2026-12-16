"""Registry — tra adapter theo tên (PRD-006 §2).

Additive extension point (AFF-AIG-001, Option A-min): besides the fixed built-in ADAPTERS, a runtime may
register EXTRA adapters through register()/unregister(). _EXTENSIONS is EMPTY by default — nothing registers
at import time — so the built-in behaviour, get_adapter() and list_adapters() are UNCHANGED unless something
opts in at runtime. The built-in ADAPTERS global is never mutated by these hooks.

Duplicate-registration semantics (finalized, A-min):
  * A name already present in the built-in ADAPTERS can NEVER be registered — register() raises KeyError
    (built-ins are immutable and may not be shadowed).
  * Registering an extension name that is already an extension is LAST-WINS: the slot is overwritten with
    the new class. This is deliberate and required by the AIG identity-ownership contract (a later owner
    may replace a slot; teardown only removes a slot it STILL owns by class identity).
  * register() is a primitive; higher layers (the Gateway bootstrap) add their own idempotency/ownership
    guards on top and never rely on register() to reject a duplicate.

A-min scope: get_adapter()/list_adapters() are intentionally left byte-identical to the base — a registered
extension is reachable via registered_extensions() (how the Gateway uses it), NOT via get_adapter().
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Type

from .base import Adapter
from .telegram import TelegramAdapter
from .gmail_smtp import GmailSmtpAdapter
from .zalo_oa import ZaloOaAdapter
from .facebook_messenger import FacebookMessengerAdapter
from .openai import OpenAiAdapter
from .vertex_ai import VertexAiAdapter

ADAPTERS: Dict[str, Type[Adapter]] = {
    cls.name: cls
    for cls in (
        TelegramAdapter,
        GmailSmtpAdapter,
        ZaloOaAdapter,
        FacebookMessengerAdapter,
        OpenAiAdapter,
        VertexAiAdapter,
    )
}

# Additive runtime integration point. Empty by default — nothing registers here at import time.
# The built-in ADAPTERS above are never mutated by the register/unregister hooks.
_EXTENSIONS: Dict[str, Type[Adapter]] = {}


def register(name: str, cls: Type[Adapter]) -> None:
    """Register an EXTRA adapter at runtime (opt-in). Additive only: a built-in name cannot be shadowed.
    Registering an existing EXTENSION name is last-wins (overwrite) — see module docstring."""
    if name in ADAPTERS:
        raise KeyError(f"cannot override built-in adapter: {name}")
    _EXTENSIONS[name] = cls


def unregister(name: str) -> None:
    """Remove a previously registered extra adapter (no-op if absent). Built-ins are untouched."""
    _EXTENSIONS.pop(name, None)


def registered_extensions() -> Dict[str, Type[Adapter]]:
    """A snapshot copy of the current runtime extensions (never the live dict)."""
    return dict(_EXTENSIONS)


def get_adapter(name: str, env: Mapping[str, str] | None = None) -> Adapter:
    if name not in ADAPTERS:
        raise KeyError(f"adapter không tồn tại: {name}. Có: {list(ADAPTERS)}")
    return ADAPTERS[name](env or {})


def list_adapters() -> List[str]:
    return sorted(ADAPTERS)
