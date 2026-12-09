"""AFFOS-VRE-001 — Error taxonomy & HTTP classification. Pure; no network, no I/O.

A single explicit hierarchy so the adapter/client classify failures and the retry policy decides what is
retryable WITHOUT leaking provider internals or secrets. Mirrors the accepted Kalodata taxonomy shape.
"""
from __future__ import annotations

from typing import Optional, Type


class RenderError(Exception):
    """Base for every VRE error. Carries a stable `code` for structured logging."""
    code = "vre_error"
    retryable = False

    def __init__(self, message: str = "", *, status: Optional[int] = None):
        super().__init__(message or self.code)
        self.status = status


class ProviderDisabledError(RenderError):
    """Live provider requested while module/flag/credential/spec/transport is not ready. NEVER retryable."""
    code = "vre_provider_disabled"
    retryable = False


class ConfigError(RenderError):
    """Missing/invalid configuration (no credential, no verified EndpointSpec, bad provider, etc.)."""
    code = "vre_config_error"
    retryable = False


class AuthError(RenderError):
    """Provider rejected auth (401/403). Not retryable without new credentials."""
    code = "vre_auth_error"
    retryable = False


class RateLimitError(RenderError):
    """Provider signalled rate limiting (429). Retryable with backoff."""
    code = "vre_rate_limited"
    retryable = True


class TimeoutError_(RenderError):
    """Request exceeded the bounded timeout. Retryable with backoff (bounded attempts)."""
    code = "vre_timeout"
    retryable = True


class TransientError(RenderError):
    """Transient upstream failure (5xx, connection reset). Retryable with backoff."""
    code = "vre_transient"
    retryable = True


class ValidationError(RenderError):
    """Response/spec did not match the expected contract — reported, never silently coerced."""
    code = "vre_validation_error"
    retryable = False


class WebhookSignatureError(RenderError):
    """Render-completion webhook failed signature/auth verification. Never retryable; never trusted."""
    code = "vre_webhook_signature_error"
    retryable = False


class BudgetError(RenderError):
    """A paid render would exceed (or lacks) an approved budget. Never retryable."""
    code = "vre_budget_error"
    retryable = False


class WorkerCapacityError(RenderError):
    """Bounded worker pool exhausted — fail closed rather than spawn unbounded threads. Not retryable here."""
    code = "vre_worker_capacity"
    retryable = False


class TransportCancellationError(RenderError):
    """A timed-out attempt could not be confirmed cancelled (worker still running). Not retryable — a
    retry must never overlap a running request."""
    code = "vre_transport_not_cancellable"
    retryable = False


class PersistenceError(RenderError):
    """Artifact persistence to AFFOS-controlled storage failed. Retryable with backoff (bounded)."""
    code = "vre_persistence_error"
    retryable = True


def classify_http_status(status: int) -> Type[RenderError]:
    """Map an HTTP status to the error class the retry policy understands."""
    if status in (401, 403):
        return AuthError
    if status == 429:
        return RateLimitError
    if 500 <= status <= 599:
        return TransientError
    return ValidationError
