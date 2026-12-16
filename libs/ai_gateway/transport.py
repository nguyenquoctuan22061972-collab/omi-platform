"""AFFOS AI Gateway — transport abstraction (AIG-P1).

Transport is an ABSTRACTION only in P1 — there is NO HTTP implementation here and this module imports no
HTTP client. The contract mirrors the proven Kalodata cancellable-transport SHAPE (a `(request, cancel)`
callable that must honor a timeout and a cancel Event) but is re-defined provider-neutral and AI-shaped;
nothing is imported from AFFOS/core/kalodata.

A real transport is supplied by an operator in a LATER, separately-authorized phase (AIG-P2+). With no
transport (the default everywhere in P1), the adapter's `execute()` raises ProviderDisabledError before any
call — the Gateway is inert.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Dict, Protocol, runtime_checkable


@dataclass(frozen=True)
class AIRequestDescriptor:
    """What a live adapter WOULD hand a transport. Built by adapters in a later phase; inert in P1."""
    method: str
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    body: Any = None
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class AIRawResponse:
    """Raw transport result (parsed body). Returned by an operator transport in a later phase."""
    status: int
    body: Any = None


@runtime_checkable
class AITransport(Protocol):
    """A transport that supports real timeout + cancellation. `cancellable` MUST be True.

    Operators supply the real implementation (e.g. requests/httpx with a socket timeout and a cancel
    check) in AIG-P2+. None is shipped in P1.
    """
    cancellable: bool
    def __call__(self, request: AIRequestDescriptor, cancel: "threading.Event") -> AIRawResponse: ...


def is_cancellable(transport: Any) -> bool:
    """True only if the transport explicitly declares cancellable=True."""
    return bool(getattr(transport, "cancellable", False))


# Deliberate P1 marker: there is NO default/real transport. The Gateway is inert without one.
INERT_TRANSPORT = None
