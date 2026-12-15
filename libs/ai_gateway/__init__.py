"""AFFOS Universal AI Gateway — Core (WP-AIG-001 / AIG-P1).

INERT skeleton. This package performs NO network I/O and imports NO HTTP client. The only place a real
provider call could ever happen is an operator-injected transport (see `transport.py`); with no transport
(the default), every `execute()` raises before any call.

AIG-P1 scope (CEO-authorized, build-only, USD 0, no Production):
  * Unified contract: AIRequest / AIResponse / ToolSpec            (contract.py)
  * Transport abstraction (no HTTP implementation)                 (transport.py)
  * GatewayRouter composition over the EXISTING AIRouter           (router.py)
  * Adapter base + inert per-provider adapters (dry-run default)   (adapters/base.py)
  * Flag-gated, callable-not-auto-run bootstrap + per-name teardown(bootstrap.py)
  * Gateway-local TokenBucket (independent; no Kalodata import)    (util/tokenbucket.py)
  * AIUsageMeter / AIUsageLedger CONTRACTS (no persistence)        (meter.py)

Explicitly NOT in P1: real provider calls, network transport, credentials, usage persistence, DB
migrations, Docker/VPS/Nginx/Production changes, serving-entrypoint integration, AIG-P2..P7.

IMPORTANT: importing this package has NO side effects — it does NOT bootstrap/register anything. Call
`bootstrap_ai_gateway(env)` explicitly (it is a no-op unless AI_GATEWAY_ENABLED is truthy).
"""
from __future__ import annotations

from .contract import AIRequest, AIResponse, ToolSpec
from .transport import AITransport, AIRawResponse, AIRequestDescriptor
from .errors import (AIGatewayError, ProviderDisabledError, ConfigError, BudgetError,
                     TimeoutError_, TransportCancellationError, WorkerContainmentError,
                     RateLimitError, TransientError, AuthError, ValidationError,
                     classify_http_status)

__all__ = [
    "AIRequest", "AIResponse", "ToolSpec",
    "AITransport", "AIRawResponse", "AIRequestDescriptor",
    "AIGatewayError", "ProviderDisabledError", "ConfigError", "BudgetError",
    "TimeoutError_", "TransportCancellationError", "WorkerContainmentError",
    "RateLimitError", "TransientError", "AuthError", "ValidationError",
    "classify_http_status",
]

AIG_PHASE = "AIG-P1"
AIG_LIVE_IMPLEMENTED = False  # P1 ships NO live execution path.
