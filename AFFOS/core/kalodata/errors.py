"""AFF-KD-001 — Error taxonomy & classification (Phase 1).

A single, explicit error hierarchy so the adapter/client can classify failures and the retry policy
can decide what is retryable WITHOUT leaking provider internals or secrets. Pure, no network, no I/O.
"""
from __future__ import annotations

from typing import Optional


class KalodataError(Exception):
    """Base for every Kalodata module error. Carries a stable `code` for structured logging."""
    code = "kalodata_error"
    retryable = False

    def __init__(self, message: str = "", *, status: Optional[int] = None):
        super().__init__(message or self.code)
        self.status = status


class ProviderDisabledError(KalodataError):
    """Live provider requested while the module/flag/credential/spec is not ready. NEVER retryable —
    retrying cannot make a disabled provider live. Mirrors runtime.provider_runner.ProvidersDisabled."""
    code = "kalodata_provider_disabled"
    retryable = False


class ConfigError(KalodataError):
    """Missing/invalid configuration (no credential, no verified EndpointSpec, bad market, etc.)."""
    code = "kalodata_config_error"
    retryable = False


class AuthError(KalodataError):
    """Authentication/authorization rejected by the provider (401/403). Not retryable without new creds."""
    code = "kalodata_auth_error"
    retryable = False


class RateLimitError(KalodataError):
    """Provider signalled rate limiting (429). Retryable with backoff."""
    code = "kalodata_rate_limited"
    retryable = True


class TimeoutError_(KalodataError):
    """Request exceeded the bounded timeout. Retryable with backoff (bounded attempts)."""
    code = "kalodata_timeout"
    retryable = True


class TransientError(KalodataError):
    """Transient upstream failure (5xx, connection reset). Retryable with backoff."""
    code = "kalodata_transient"
    retryable = True


class ValidationError(KalodataError):
    """Response did not match the expected normalized contract — reported, never silently coerced."""
    code = "kalodata_validation_error"
    retryable = False


class BudgetError(KalodataError):
    """A call would exceed the approved cost ceiling. Hard stop — never retried, never bypassed."""
    code = "kalodata_budget_exceeded"
    retryable = False


class TransportCancellationError(KalodataError):
    """A transport did not honor cancellation within the grace period. NEVER retryable — retrying could
    overlap with a still-running request, so the client refuses to start another attempt."""
    code = "kalodata_transport_not_cancellable"
    retryable = False


class WorkerContainmentError(KalodataError):
    """KD-R4-03: too many non-cooperative transport workers are still alive (they ignored cancellation and
    Python cannot forcibly terminate them). The client FAILS CLOSED and refuses to start another live
    attempt until a stuck worker actually exits and frees its slot. NEVER retryable — retrying would spawn
    yet another thread that may also hang, so the bound is a hard stop."""
    code = "kalodata_worker_containment"
    retryable = False


def classify_http_status(status: int) -> type[KalodataError]:
    """Map an HTTP status to an error class (used by the live client's response handler)."""
    if status in (401, 403):
        return AuthError
    if status == 429:
        return RateLimitError
    if status == 408:
        return TimeoutError_
    if 500 <= status < 600:
        return TransientError
    if 400 <= status < 500:
        return ValidationError
    return KalodataError
