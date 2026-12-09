"""AFFOS-VRE-001 — Live render client machinery. INERT by construction — no network in committed code.

The ONLY place a real HTTP call could happen is an injected transport supplied by the operator. With no
transport (the default), every live call raises before any network I/O. This module imports no HTTP
library and performs no I/O itself.

Carries forward the accepted Kalodata hardening:
  * TRANSPORT CANCELLATION: the transport is called as `transport(request, cancel_event)` and MUST honor
    both `request.timeout_seconds` and the cancel Event. A transport that does not declare
    `cancellable = True` is REFUSED for live execution (no overlapping retries, no abandoned requests).
  * COST RESERVATION: the per-render cost (validated finite > 0, operator-supplied) is reserved against
    the budget BEFORE the call; committed on success, settled conservatively on any failure after the
    call, released if no call was made.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, Mapping, Optional, Protocol, runtime_checkable

from . import contracts
from .config import ENV_COST_PER_RENDER, OP_SUBMIT, VreConfig
from .contracts import RenderJob, RenderSpec
from .errors import (ConfigError, ProviderDisabledError, ValidationError, classify_http_status)
from .metering import VreMeter
from .ratelimit import TokenBucket, run_with_retry
from .worker import BoundedWorkerPool


@dataclass(frozen=True)
class RequestDescriptor:
    method: str
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    body: Dict[str, object] = field(default_factory=dict)
    params: Dict[str, object] = field(default_factory=dict)
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class RawHttpResponse:
    status: int
    body: object = None


@runtime_checkable
class CancellableTransport(Protocol):
    cancellable: bool
    def __call__(self, request: RequestDescriptor, cancel) -> RawHttpResponse: ...


def _is_cancellable(transport) -> bool:
    return bool(getattr(transport, "cancellable", False))


def _dig(body: object, dotted: str):
    if not dotted:
        return body
    cur = body
    for part in dotted.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


class LiveRenderClient:
    """A render provider over an injected cancellable transport. Inert unless fully configured.

    This is the base live client; the Creatomate adapter supplies operation→EndpointSpec mapping via
    config.endpoints. No provider endpoints/signatures are hardcoded — they are operator-supplied.
    """

    is_mock = False

    def __init__(self, config: VreConfig, *, transport=None, env: Optional[Mapping[str, str]] = None,
                 meter: Optional[VreMeter] = None, sleeper: Callable[[float], None] = time.sleep,
                 cancel_grace_seconds: float = 2.0, name: str = "creatomate"):
        self.config = config
        self.transport = transport
        self.env = env if env is not None else os.environ
        self.sleeper = sleeper
        self.name = name
        self._cancel_grace = cancel_grace_seconds
        self.meter = meter or VreMeter(None, budget_usd=config.budget_usd, provider=name)
        rl = config.rate_limit
        self._bucket = TokenBucket(rl.max_per_second, rl.burst)
        self._pool = BoundedWorkerPool(rl.max_workers)

    @property
    def live_workers(self) -> int:
        return self._pool.live_workers

    def mode(self) -> str:
        return contracts.LIVE

    def _auth_headers(self) -> Dict[str, str]:
        key = self.env.get(self.config.credential_env, "")
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _estimate_cost(self) -> float:
        cpr = self.config.cost_per_render_usd
        if cpr is None:
            raise ConfigError(
                f"no evidence-based per-render cost configured ({ENV_COST_PER_RENDER}); a paid render "
                f"cannot be metered and is refused — provider prices are never hardcoded")
        import math
        if isinstance(cpr, bool) or not isinstance(cpr, (int, float)) or not math.isfinite(cpr) or cpr <= 0:
            raise ConfigError(f"invalid per-render price: {cpr!r} (must be finite and > 0)")
        return float(cpr)

    def _guard(self, operation: str) -> None:
        self.config.require_live_ready(operation, self.env)
        if self.transport is None:
            raise ProviderDisabledError(
                "no transport injected — live render client is inert until an operator wires a real "
                "cancellable transport (with approved budget and verified endpoint spec)")
        if not _is_cancellable(self.transport):
            raise ConfigError(
                "transport does not declare cancellable=True — refused for live execution (a live "
                "transport must support real timeout + cancellation)")

    def _run_attempt(self, invoke, timeout: float) -> RawHttpResponse:
        return self._pool.run(invoke, timeout=timeout, grace=self._cancel_grace)

    def submit(self, spec: RenderSpec) -> RenderJob:
        spec = spec.with_key()
        spec.validate()
        self._guard(OP_SUBMIT)
        est = self._estimate_cost()
        endpoint = self.config.endpoints[OP_SUBMIT]
        url = self.config.base_url.rstrip("/") + "/" + endpoint.path.lstrip("/")
        req = RequestDescriptor(method=endpoint.method, url=url, headers=self._auth_headers(),
                                body={"template_id": spec.template_id, "variables": spec.variables},
                                timeout_seconds=self.config.rate_limit.timeout_seconds)

        def _once() -> RawHttpResponse:
            if not self._bucket.allow():
                self.sleeper(self._bucket.wait_time())
            token = self.meter.reserve(OP_SUBMIT, est, run_id=spec.idempotency_key)
            attempted = {"v": False}
            reconciled = False

            def _invoke(cancel):
                attempted["v"] = True
                return self.transport(req, cancel)

            try:
                resp = self._run_attempt(_invoke, req.timeout_seconds)
                if resp.status >= 400:
                    raise classify_http_status(resp.status)(f"HTTP {resp.status}", status=resp.status)
                self.meter.commit(token)
                reconciled = True
                return resp
            except BaseException:
                if not reconciled:
                    if attempted["v"]:
                        self.meter.settle_uncertain(token)
                    else:
                        self.meter.release(token)
                    reconciled = True
                raise

        resp = run_with_retry(_once, self.config.rate_limit, sleeper=self.sleeper)
        job_id = _dig(resp.body, endpoint.id_path or "id")
        status = _dig(resp.body, endpoint.status_path or "status") or contracts.QUEUED
        if not isinstance(job_id, str) or not job_id:
            raise ValidationError(f"submit response missing job id at id_path='{endpoint.id_path}'")
        return RenderJob(job_id=job_id, provider=self.name, status=str(status),
                         idempotency_key=spec.idempotency_key, mode=contracts.LIVE,
                         submitted_at=datetime.now(timezone.utc).isoformat(),
                         cost_meta={"estimated_usd": est, "is_mock": False})

    # poll/fetch/cancel follow the same gated pattern; left as explicit NotImplemented until an operator
    # supplies the verified poll/fetch/cancel EndpointSpecs and this path is exercised under POC approval.
    def poll(self, job_id: str) -> RenderJob:
        self._guard(contracts.POLL)
        raise ProviderDisabledError("live poll not exercised — awaiting verified EndpointSpec + POC approval")

    def fetch_artifact(self, job_id: str):
        self._guard(contracts.FETCH)
        raise ProviderDisabledError("live fetch not exercised — awaiting verified EndpointSpec + POC approval")

    def cancel(self, job_id: str) -> RenderJob:
        self._guard(contracts.CANCEL)
        raise ProviderDisabledError("live cancel not exercised — awaiting verified EndpointSpec + POC approval")
