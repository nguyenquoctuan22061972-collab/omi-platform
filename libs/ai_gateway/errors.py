"""AFFOS AI Gateway — error taxonomy (AIG-P1).

Added file (justified): R1.1 §R5 calls for a Gateway error taxonomy RE-IMPLEMENTED provider-neutral,
NOT imported from Kalodata. This mirrors the SHAPE of AFFOS/core/kalodata/errors.py (a base error with a
stable `code` and a `retryable` flag, plus an HTTP-status classifier) without importing that module — so
the Gateway never depends on the Kalodata package at runtime. Pure, no network, no I/O.
"""
from __future__ import annotations

from typing import Optional


class AIGatewayError(Exception):
    """Base for every AI Gateway error. Carries a stable `code` for structured, secret-free logging."""
    code = "ai_gateway_error"
    retryable = False

    def __init__(self, message: str = "", *, status: Optional[int] = None):
        super().__init__(message or self.code)
        self.status = status


class ProviderDisabledError(AIGatewayError):
    """Live execution requested while the provider/flag/transport is not ready. NEVER retryable."""
    code = "ai_gateway_provider_disabled"
    retryable = False


class ConfigError(AIGatewayError):
    """Missing/invalid configuration (no transport, no model, bad request shape, etc.)."""
    code = "ai_gateway_config_error"
    retryable = False


class AuthError(AIGatewayError):
    """Provider rejected authentication/authorization (401/403). Not retryable without new creds."""
    code = "ai_gateway_auth_error"
    retryable = False


class RateLimitError(AIGatewayError):
    """Provider signalled rate limiting (429). Retryable with backoff."""
    code = "ai_gateway_rate_limited"
    retryable = True


class TimeoutError_(AIGatewayError):
    """Request exceeded the bounded timeout. Retryable with backoff (bounded attempts)."""
    code = "ai_gateway_timeout"
    retryable = True


class TransientError(AIGatewayError):
    """Transient upstream failure (5xx). Retryable with backoff."""
    code = "ai_gateway_transient"
    retryable = True


class ValidationError(AIGatewayError):
    """Response did not match the expected normalized contract — reported, never silently coerced."""
    code = "ai_gateway_validation_error"
    retryable = False


class BudgetError(AIGatewayError):
    """A call would exceed the approved USD ceiling. Hard stop — never retried, never bypassed."""
    code = "ai_gateway_budget_exceeded"
    retryable = False


class TransportCancellationError(AIGatewayError):
    """A transport did not honor cancellation within the grace period. NEVER retryable."""
    code = "ai_gateway_transport_not_cancellable"
    retryable = False


class WorkerContainmentError(AIGatewayError):
    """Too many non-cooperative transport workers are still alive. FAIL CLOSED. NEVER retryable."""
    code = "ai_gateway_worker_containment"
    retryable = False


def classify_http_status(status: int) -> type[AIGatewayError]:
    """Map an HTTP status to an error class (for a future live adapter's response handler).

    Present as a contract in P1; no live adapter calls it yet (no network in P1).
    """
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
    return AIGatewayError
