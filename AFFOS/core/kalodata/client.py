"""AFF-KD-001 — Live client machinery (hardened R2). INERT by construction — no network in committed code.

The ONLY place a real HTTP call could happen is an injected transport supplied by the operator. With no
transport (the default), every live fetch raises before any call. This module imports no HTTP library
and performs no I/O itself.

R2 contract changes:
  * TRANSPORT CANCELLATION (KD-R2-03): the transport is called as `transport(request, cancel_event)` and
    MUST honor both `request.timeout_seconds` and the cancel Event. On timeout the client sets the cancel
    Event and waits a bounded grace for the request to wind down; a retry only starts once the previous
    attempt is confirmed finished (no overlapping requests, no uncontrolled background request). A
    transport that does not declare `cancellable = True`, or ignores cancellation, is REFUSED for live
    execution.
  * COST RESERVATION (KD-R2-02): the request cost (validated finite > 0, operator-supplied) is reserved
    against the budget BEFORE the call; on success it is committed (billed), and on ANY failure it is
    settled conservatively (possibly billed) — never under-counting the budget.

R4 contract changes:
  * RESERVATION SAFETY FOR ALL EXCEPTIONS (KD-R4-02): the per-attempt reservation is reconciled exactly
    once on EVERY exit path — not only on KalodataError. A transport that raises a non-Kalodata error
    (OSError, RuntimeError, etc.) no longer leaks a reservation: the attempt's reservation is settled
    conservatively (possibly billed) before the error propagates, and only a *retryable KalodataError*
    is ever retried.
  * NON-COOPERATIVE WORKER CONTAINMENT (KD-R4-03): Python cannot forcibly terminate a thread that ignores
    cancellation. When a transport worker is still alive after the cancel grace, the client records it as a
    leaked (non-cooperative) worker and reaps it only when it actually exits. A hard bound caps how many
    such workers may be outstanding; once the bound is reached the client FAILS CLOSED with a typed
    WorkerContainmentError and starts no further live attempt until a stuck worker frees its slot.
"""
from __future__ import annotations

import math
import os
import threading
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Protocol, runtime_checkable

from . import contracts
from .config import ENV_COST_PER_REQUEST, KalodataConfig
from .errors import (ConfigError, KalodataError, ProviderDisabledError, TimeoutError_,
                     TransportCancellationError, ValidationError, WorkerContainmentError,
                     classify_http_status)
from .metering import KalodataMeter
from .ratelimit import TokenBucket, backoff_delay


@dataclass(frozen=True)
class RequestDescriptor:
    method: str
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    params: Dict[str, object] = field(default_factory=dict)
    timeout_seconds: float = 15.0            # carried to the transport boundary (real socket timeout)


@dataclass(frozen=True)
class RawHttpResponse:
    status: int
    body: object = None                      # parsed JSON (dict/list) the operator transport returns


@runtime_checkable
class CancellableTransport(Protocol):
    """A transport that supports real timeout + cancellation. `cancellable` must be True."""
    cancellable: bool
    def __call__(self, request: RequestDescriptor, cancel: "threading.Event") -> RawHttpResponse: ...


class CancellableHttpTransport:
    """Wrap a `(request, cancel_event) -> RawHttpResponse` function as a cancellable transport.

    The wrapped function MUST return promptly when `cancel` is set and MUST honor
    `request.timeout_seconds`. Operators supply the real implementation (e.g. requests/httpx with a
    socket timeout and a cancel check); none is shipped here.
    """
    cancellable = True

    def __init__(self, fn: Callable[[RequestDescriptor, "threading.Event"], RawHttpResponse]):
        self._fn = fn

    def __call__(self, request: RequestDescriptor, cancel: "threading.Event") -> RawHttpResponse:
        return self._fn(request, cancel)


# Back-compat type alias (the transport contract is now the cancellable one).
Transport = CancellableTransport


def _is_cancellable(transport) -> bool:
    return bool(getattr(transport, "cancellable", False))


def call_with_timeout(fn: Callable[[], object], timeout: float) -> object:
    """Utility watchdog: run fn() on a daemon thread; raise TimeoutError_ if it overruns `timeout`.
    NOTE: this does NOT cancel the underlying work — the live client uses the cancellable path below."""
    box: Dict[str, object] = {}
    err: Dict[str, BaseException] = {}

    def _runner() -> None:
        try:
            box["v"] = fn()
        except BaseException as e:  # noqa: BLE001
            err["e"] = e

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError_(f"operation exceeded {timeout}s timeout")
    if "e" in err:
        raise err["e"]
    return box.get("v")


def _dig(body: object, dotted: str) -> object:
    if not dotted:
        return body
    cur = body
    for part in dotted.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


class LiveKalodataClient:
    """KalodataProvider over an injected cancellable transport. Inert unless fully configured."""

    is_mock = False

    def __init__(self, config: KalodataConfig, *, transport=None,
                 env: Optional[Mapping[str, str]] = None,
                 meter: Optional[KalodataMeter] = None,
                 sleeper: Callable[[float], None] = time.sleep,
                 cancel_grace_seconds: float = 2.0,
                 max_noncooperative_workers: int = 2):
        self.config = config
        self.transport = transport
        self.env = env if env is not None else os.environ
        self.sleeper = sleeper
        self._cancel_grace = cancel_grace_seconds
        self.meter = meter or KalodataMeter(None, budget_usd=config.budget_usd)
        rl = config.rate_limit
        self._bucket = TokenBucket(rate_per_second=rl.max_per_second, burst=rl.burst)
        # KD-R4-03: bounded containment for transport workers that ignore cancellation. Python cannot kill
        # such a thread, so we only cap how many may be outstanding and fail closed past the bound.
        self._max_noncoop = max(0, int(max_noncooperative_workers))
        self._leaked_lock = threading.Lock()
        self._leaked_workers = 0

    def capabilities(self) -> List[str]:
        return [c for c in contracts.CAPABILITIES if self.config.endpoint_verified(c)]

    def _auth_headers(self) -> Dict[str, str]:
        key = self.env.get(self.config.credential_env, "")
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _estimate_cost(self) -> float:
        """KD-R2-02: per-request cost from operator pricing evidence; reject missing/zero/neg/NaN/inf."""
        cpr = self.config.cost_per_request_usd
        if cpr is None:
            raise ConfigError(
                f"no evidence-based per-request cost configured ({ENV_COST_PER_REQUEST}); a live paid "
                f"call cannot be metered and is refused — provider prices are never hardcoded")
        if isinstance(cpr, bool) or not isinstance(cpr, (int, float)) or not math.isfinite(cpr) or cpr <= 0:
            raise ConfigError(f"invalid per-request price: {cpr!r} (must be finite and > 0)")
        return float(cpr)

    def _build_request(self, query: contracts.Query) -> RequestDescriptor:
        spec = self.config.endpoints[query.capability]
        url = self.config.base_url.rstrip("/") + "/" + spec.path.lstrip("/")
        params = {"market": query.market, "page": query.page, "page_size": query.page_size}
        if query.period:
            params["period"] = query.period
        if query.category:
            params["category"] = query.category
        if query.entity_id:
            params["id"] = query.entity_id
        if query.cursor:
            params["cursor"] = query.cursor
        params.update(query.filters)
        return RequestDescriptor(method=spec.method, url=url, headers=self._auth_headers(),
                                 params=params, timeout_seconds=self.config.rate_limit.timeout_seconds)

    def _noncooperative_count(self) -> int:
        """KD-R4-03: how many leaked (still-alive, cancellation-ignoring) workers are outstanding."""
        with self._leaked_lock:
            return self._leaked_workers

    def _assert_worker_slot_available(self) -> None:
        """KD-R4-03 gate: fail closed BEFORE starting a worker if the containment bound is reached.
        Raised before any reservation is taken, so no cost is ever reserved for an attempt we refuse."""
        with self._leaked_lock:
            if self._leaked_workers >= self._max_noncoop:
                raise WorkerContainmentError(
                    f"non-cooperative worker bound reached ({self._leaked_workers}/{self._max_noncoop}); "
                    f"refusing to start another live attempt until a stuck transport thread exits — Python "
                    f"cannot forcibly terminate it")

    def _register_noncooperative(self, th: "threading.Thread") -> None:
        """KD-R4-03: record a worker that ignored cancellation, and release its slot only when it actually
        exits. A reaper daemon joins the stuck thread (no timeout) and decrements the count when — and only
        when — the thread really finishes. A thread that never finishes holds its slot forever, so a
        persistently broken transport eventually exhausts the bound and all further live calls fail closed."""
        with self._leaked_lock:
            self._leaked_workers += 1

        def _reap() -> None:
            th.join()                                      # wait as long as it takes for the real exit
            with self._leaked_lock:
                self._leaked_workers -= 1

        threading.Thread(target=_reap, daemon=True).start()

    def _run_cancellable(self, req: RequestDescriptor) -> RawHttpResponse:
        """Run one transport attempt with a real timeout + cancellation; never overlap a retry.

        On timeout the cancel Event is set and we wait a bounded grace for the attempt to finish. If it
        finishes (cancelled), we raise a RETRYABLE TimeoutError_ — safe, because the worker has joined so
        a retry cannot overlap. If it does NOT finish, the worker is recorded for bounded containment
        (KD-R4-03) and we raise a NON-retryable TransportCancellationError so no second request is ever
        started alongside a still-running one.
        """
        cancel = threading.Event()
        box: Dict[str, object] = {}
        err: Dict[str, BaseException] = {}

        def worker() -> None:
            try:
                box["r"] = self.transport(req, cancel)
            except BaseException as e:  # noqa: BLE001
                err["e"] = e

        th = threading.Thread(target=worker, daemon=True)
        th.start()
        th.join(req.timeout_seconds)
        if th.is_alive():
            cancel.set()                                   # request actual cancellation
            th.join(self._cancel_grace)
            if th.is_alive():
                self._register_noncooperative(th)          # KD-R4-03: track + reap only on real exit
                raise TransportCancellationError(
                    "transport did not honor cancellation within grace; refusing to start a retry that "
                    "would overlap a still-running request")
            raise TimeoutError_("request timed out and was cancelled")
        if "e" in err:
            raise err["e"]
        return box["r"]  # type: ignore[return-value]

    def fetch(self, query: contracts.Query) -> contracts.ProviderResponse:
        # Gate: refuses unless every live prerequisite is satisfied.
        self.config.require_live_ready(query.capability, self.env)
        if self.transport is None:
            raise ProviderDisabledError(
                "no transport injected — live Kalodata client is inert until an operator wires a "
                "real cancellable transport (with approved budget and verified endpoint spec)")
        if not _is_cancellable(self.transport):
            raise ConfigError(
                "transport does not declare cancellable=True — refused for live execution (KD-R2-03 "
                "requires a transport that supports real timeout + cancellation)")

        est = self._estimate_cost()
        spec = self.config.endpoints[query.capability]
        req = self._build_request(query)
        cfg = self.config.rate_limit
        attempts = max(1, cfg.max_retries)

        # KD-R3-02: reserve PER potentially-billable attempt. Each transport attempt that could reach the
        # provider gets its OWN reservation BEFORE it runs, and is settled conservatively (counted as
        # possibly billed) on any failure/timeout. When the budget cannot fund the NEXT attempt,
        # reserve() raises BudgetError and we stop retrying — so the sum of paid attempts can never exceed
        # the approved budget, and one reservation is never reused across multiple paid attempts.
        last: Optional[BaseException] = None
        for attempt in range(1, attempts + 1):
            # KD-R4-03: fail closed BEFORE reserving cost if too many non-cooperative workers are stuck.
            # Raised here (pre-reservation) so a refused attempt never leaves a dangling reservation.
            self._assert_worker_slot_available()
            token = self.meter.reserve(query.capability, est)   # atomic ceiling check; BudgetError stops retries
            committed = False
            try:
                if not self._bucket.allow():
                    self.sleeper(self._bucket.wait_time())
                resp = self._run_cancellable(req)               # real timeout + cancellation (never overlaps)
                if resp.status >= 400:
                    raise classify_http_status(resp.status)(f"HTTP {resp.status}", status=resp.status)

                rows = _dig(resp.body, spec.rows_path)
                if not isinstance(rows, list):
                    raise ValidationError(f"expected a list of rows at rows_path='{spec.rows_path}'")
                next_cursor = _dig(resp.body, "next_cursor") if isinstance(resp.body, dict) else None

                self.meter.commit(token)                        # billed (success)
                committed = True
                return contracts.ProviderResponse(
                    capability=query.capability, market=query.market, rows=list(rows),
                    retrieved_at=datetime.now(timezone.utc).isoformat(),
                    observation_period=query.period,
                    next_cursor=next_cursor if isinstance(next_cursor, str) else None,
                    page=query.page, is_mock=False)
            except BaseException as e:                          # KD-R4-02: reconcile on EVERY exit path
                last = e
                if not committed:
                    # Conservative: this attempt may have reached the provider despite the error/timeout
                    # (including a non-Kalodata error like OSError/RuntimeError). settle_uncertain is
                    # idempotent, so this reconciles the reservation exactly once — no leak, no double-count.
                    self.meter.settle_uncertain(token)
                # Retry ONLY a retryable KalodataError with attempts left; anything else (ConfigError,
                # BudgetError, OSError, RuntimeError, KeyboardInterrupt, …) propagates immediately. The NEXT
                # loop's reserve() re-checks that a retry is funded (else BudgetError stops us — never over
                # budget).
                if not (isinstance(e, KalodataError) and e.retryable) or attempt >= attempts:
                    raise
                self.sleeper(backoff_delay(attempt, cfg))
        # The loop always returns or raises; this is a definite-failure backstop.
        if last is not None:
            raise last
        raise RuntimeError("kalodata fetch: no attempt was made")
