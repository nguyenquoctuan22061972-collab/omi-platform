"""Registry — tra adapter theo tên (PRD-006 §2).

Additive extension point (AFF-KD-001 KD-R2-01): besides the fixed built-in ADAPTERS, a runtime may
register EXTRA adapters through register()/unregister(). The EXTENSIONS map is EMPTY by default, so the
built-in behaviour and list_adapters() output are unchanged unless something opts in at runtime. The
built-in ADAPTERS global is never modified by these hooks.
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
    """Register an EXTRA adapter at runtime (opt-in; e.g. a feature-flagged module). Additive only:
    a name already built in cannot be shadowed."""
    if name in ADAPTERS:
        raise KeyError(f"cannot override built-in adapter: {name}")
    _EXTENSIONS[name] = cls


def unregister(name: str) -> None:
    """Remove a previously registered extra adapter (no-op if absent). Built-ins are untouched."""
    _EXTENSIONS.pop(name, None)


def registered_extensions() -> Dict[str, Type[Adapter]]:
    return dict(_EXTENSIONS)


def get_adapter(name: str, env: Mapping[str, str] | None = None) -> Adapter:
    cls = ADAPTERS.get(name) or _EXTENSIONS.get(name)
    if cls is None:
        raise KeyError(f"adapter không tồn tại: {name}. Có: {list(ADAPTERS) + list(_EXTENSIONS)}")
    return cls(env or {})


def list_adapters() -> List[str]:
    return sorted(set(ADAPTERS) | set(_EXTENSIONS))
