"""AFFOS AI Gateway — live execution engine (AIG-P2).

Orchestrates ONE provider call through an operator-injected cancellable transport:
  serialize(request) -> transport(descriptor, cancel) -> (HTTP-status check -> typed error) OR normalize.

The Gateway performs NO network I/O itself and imports NO HTTP client — the transport does the I/O. In
tests the transport is a MOCK returning canned provider bodies, so no real network call or credential is
ever used. Timeout, cancellation and transport failures are mapped to the typed AIG error taxonomy.

Security (CEO AIG-P2 §4): this module NEVER logs. Error messages carry only the provider id, HTTP status
and a secret-free provider message — never headers, body, credentials or request content.
"""
from __future__ import annotations

import threading
from typing import Any, Optional

from .contract import AIRequest, AIResponse
from .errors import (AIGatewayError, ConfigError, TimeoutError_, TransientError,
                     TransportCancellationError, ValidationError, classify_http_status)
from .normalization import normalize, extract_error_message
from .provider_spec import ProviderSpec
from .serialization import serialize
from .transport import AITransport, is_cancellable


def run_live(provider_id: str, spec: ProviderSpec, config, req: AIRequest,
             transport: AITransport, cancel: Optional[threading.Event] = None) -> AIResponse:
    """Execute one call. `transport` MUST be cancellable. Returns a normalized, live AIResponse.

    Raises the typed error taxonomy: ConfigError (unsupported/misconfigured), AuthError/RateLimitError/
    TransientError/ValidationError (mapped from HTTP status), TimeoutError_ (timeout),
    TransportCancellationError (transport ignored a requested cancel).
    """
    if transport is None:
        raise ConfigError(f"{provider_id}: no transport")
    if not is_cancellable(transport):
        raise ConfigError(f"{provider_id}: transport does not declare cancellable=True")
    cancel = cancel or threading.Event()

    # Cancellation requested BEFORE the call starts: do not invoke the transport at all. The Gateway's
    # single cancellation signal is TransportCancellationError (the taxonomy has no separate "cancelled"
    # type); here it means "the call was cancelled before any provider I/O began".
    if cancel.is_set():
        raise TransportCancellationError(
            f"{provider_id}: cancel was requested before the call started (transport not invoked)")

    descriptor = serialize(req, spec, config)   # may raise ConfigError (unsupported feature / cred gap)

    try:
        raw = transport(descriptor, cancel)
    except AIGatewayError:
        raise                                   # already typed/secret-free
    except TimeoutError:
        raise TimeoutError_(f"{provider_id}: provider call timed out", status=408) from None
    except Exception as e:
        # Never leak the underlying message (could contain a URL/token); keep only the class name.
        raise TransientError(f"{provider_id}: transport failure ({type(e).__name__})") from None

    if cancel.is_set():
        # Transport returned a result after cancellation was requested — treat as non-cancellation.
        raise TransportCancellationError(
            f"{provider_id}: transport returned after cancel was requested")

    status = getattr(raw, "status", None)
    if not isinstance(status, int):
        raise ValidationError(f"{provider_id}: transport returned no HTTP status")
    if status < 200 or status >= 300:
        err_cls = classify_http_status(status)
        msg = extract_error_message(getattr(raw, "body", None))
        raise err_cls(f"{provider_id}: provider error {status}: {msg}", status=status)

    return normalize(getattr(raw, "body", None), spec, req)
