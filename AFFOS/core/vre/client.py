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


def _first(body: object):
    """Creatomate's submit can return a JSON ARRAY of render objects (one per output). Take the first
    element for id/status parsing; otherwise return the body unchanged."""
    if isinstance(body, list):
        return body[0] if body else {}
    return body


def _apply_field_map(normalized: Dict[str, object], field_map: Mapping[str, str]) -> Dict[str, object]:
    """Rename OUR normalized request keys to the provider's documented field names (EndpointSpec.field_map).
    Keys with no mapping pass through unchanged. No coercion of values."""
    out: Dict[str, object] = {}
    for k, v in normalized.items():
        out[field_map.get(k, k)] = v
    return out


def _safe_path_token(job_id: str) -> str:
    """A provider job id interpolated into a URL path must be a single safe segment (no traversal)."""
    if not isinstance(job_id, str) or not job_id:
        raise ValidationError(f"job id must be a non-empty string: {job_id!r}")
    if "/" in job_id or "\\" in job_id or ".." in job_id or "\x00" in job_id or "?" in job_id or "#" in job_id:
        raise ValidationError(f"unsafe job id for URL path: {job_id!r}")
    return job_id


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

    def _normalize_status(self, provider_status: object) -> str:
        """Map a provider status onto our normalized lifecycle state. Base client is provider-neutral and
        passes the value through; a provider subclass (e.g. CreatomateProvider) overrides this with its
        documented status map."""
        return str(provider_status or "")

    def _build_url(self, endpoint, job_id: Optional[str] = None) -> str:
        path = endpoint.path
        if job_id is not None:
            tok = _safe_path_token(job_id)
            path = path.replace("{id}", tok).replace("{RENDER_ID}", tok)
        return self.config.base_url.rstrip("/") + "/" + path.lstrip("/")

    def submit(self, spec: RenderSpec) -> RenderJob:
        spec = spec.with_key()
        spec.validate()
        self._guard(OP_SUBMIT)
        est = self._estimate_cost()
        endpoint = self.config.endpoints[OP_SUBMIT]
        url = self._build_url(endpoint)
        # Build OUR normalized body, then rename keys onto the provider's documented fields (field_map).
        # For Creatomate: {"variables": ...} -> {"modifications": ...}; template_id is unchanged.
        body = _apply_field_map({"template_id": spec.template_id, "variables": spec.variables},
                                endpoint.field_map)
        req = RequestDescriptor(method=endpoint.method, url=url, headers=self._auth_headers(),
                                body=body,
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
        obj = _first(resp.body)                       # Creatomate may return a one-element array
        # Inspect the documented `errors`/`warnings`: a non-empty `errors` means the submission was
        # rejected by the provider even if the HTTP status was 2xx.
        errs = _dig(obj, "errors") if isinstance(obj, dict) else None
        if errs:
            raise ValidationError(f"provider reported submission errors: {errs!r}")
        warnings = _dig(obj, "warnings") if isinstance(obj, dict) else None
        job_id = _dig(obj, endpoint.id_path or "id")
        raw_status = _dig(obj, endpoint.status_path or "status")
        status = self._normalize_status(raw_status) if raw_status else contracts.QUEUED
        if not isinstance(job_id, str) or not job_id:
            raise ValidationError(f"submit response missing job id at id_path='{endpoint.id_path}'")
        return RenderJob(job_id=job_id, provider=self.name, status=str(status),
                         idempotency_key=spec.idempotency_key, mode=contracts.LIVE,
                         submitted_at=datetime.now(timezone.utc).isoformat(),
                         cost_meta={"estimated_usd": est, "is_mock": False,
                                    "warnings": warnings} if warnings else
                                   {"estimated_usd": est, "is_mock": False})

    def poll(self, job_id: str) -> RenderJob:
        """GET the render status (documented Creatomate mapping). Gated + inert without a transport; no
        cost is reserved (a status check is free). Status is normalized via `_normalize_status`."""
        self._guard(contracts.POLL)
        endpoint = self.config.endpoints[contracts.POLL]
        url = self._build_url(endpoint, job_id)
        req = RequestDescriptor(method=endpoint.method or "GET", url=url, headers=self._auth_headers(),
                                timeout_seconds=self.config.rate_limit.timeout_seconds)

        def _invoke(cancel):
            return self.transport(req, cancel)

        resp = self._run_attempt(_invoke, req.timeout_seconds)
        if resp.status >= 400:
            raise classify_http_status(resp.status)(f"HTTP {resp.status}", status=resp.status)
        obj = _first(resp.body)
        raw_status = _dig(obj, endpoint.status_path or "status")
        status = self._normalize_status(raw_status)
        returned_id = _dig(obj, endpoint.id_path or "id")
        artifact_url = _dig(obj, endpoint.url_path or "url")
        return RenderJob(job_id=str(returned_id or job_id), provider=self.name, status=str(status),
                         idempotency_key="", mode=contracts.LIVE,
                         cost_meta={"artifact_url": artifact_url} if artifact_url else {})

    # Artifact fetch is performed by transfer.download_and_store (SSRF-guarded, bounded, path-safe copy
    # into AFFOS storage); it is gated + inert without a transport.
    def fetch_artifact(self, job_id: str):
        self._guard(contracts.FETCH)
        raise ProviderDisabledError(
            "use transfer.download_and_store with the artifact URL from poll() — direct live fetch is "
            "performed by the SSRF-guarded transfer path under POC approval")

    def cancel(self, job_id: str) -> RenderJob:
        # Creatomate exposes no documented cancel contract; we do NOT fake one. Cancel is categorically
        # unsupported for the live provider (out of POC scope) — a provider-capability fact independent of
        # the live-ready gate, so we raise ProviderDisabledError directly rather than a ConfigError about an
        # (intentionally) UNVERIFIED cancel endpoint. We never silently pretend to cancel.
        raise ProviderDisabledError("live cancel is not a supported Creatomate contract — out of POC scope")
