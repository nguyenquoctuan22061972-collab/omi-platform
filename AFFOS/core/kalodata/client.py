"""AFF-KD-001 — Live client machinery (Phase 2; revised R1). INERT by construction — no network here.

Like runtime.provider_runner, the ONLY place a real HTTP call could happen is an injected `transport`
callable supplied by the operator. With no transport (the default), every live fetch raises before any
call. This module imports no HTTP library and performs no I/O itself; it only:
  * refuses unless config.require_live_ready(capability) passes (flag+live+budget+credential+base_url+spec),
  * ENFORCES the cost budget BEFORE the call (KD-REV-02): estimates the request cost from the
    operator-supplied unit price, refuses an unfunded/over-budget call, records usage after success,
    and distinguishes live from mock usage — never hardcoding a provider price,
  * ENFORCES a transport timeout (KD-REV-03): the configured timeout_seconds both reaches the transport
    boundary (carried on the RequestDescriptor) AND is enforced by an outer watchdog so a hung request
    terminates within the limit; retries stay bounded,
  * rate-limits + retries (bounded) + classifies errors, extracts rows via rows_path.

The credential value is read from the environment BY NAME at call time and handed to the transport;
it is never logged, never stored, never placed in committed code.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional

from . import contracts
from .config import ENV_COST_PER_REQUEST, KalodataConfig
from .errors import (ConfigError, ProviderDisabledError, TimeoutError_, ValidationError,
                     classify_http_status)
from .metering import KalodataMeter
from .ratelimit import TokenBucket, run_with_retry


@dataclass(frozen=True)
class RequestDescriptor:
    method: str
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    params: Dict[str, object] = field(default_factory=dict)
    timeout_seconds: float = 15.0            # KD-REV-03: carried to the transport boundary


@dataclass(frozen=True)
class RawHttpResponse:
    status: int
    body: object = None                      # parsed JSON (dict/list) the operator transport returns


# A transport performs ONE real HTTP request. Injected by the operator; absent => inert.
Transport = Callable[[RequestDescriptor], RawHttpResponse]
# A timeout runner calls fn() and must not exceed `timeout` seconds; injectable for deterministic tests.
TimeoutRunner = Callable[[Callable[[], object], float], object]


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


def call_with_timeout(fn: Callable[[], object], timeout: float) -> object:
    """Run fn() on a daemon thread; if it does not finish within `timeout`, abandon it and raise.

    Guarantees control returns within ~timeout even if the transport hangs (a hung daemon thread is
    abandoned, never blocking the caller). Deterministic in OUTCOME: a never-returning fn always raises.
    """
    box: Dict[str, object] = {}
    err: Dict[str, BaseException] = {}

    def _runner() -> None:
        try:
            box["v"] = fn()
        except BaseException as e:  # noqa: BLE001 — re-raised on the caller thread below
            err["e"] = e

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError_(f"transport exceeded {timeout}s timeout")
    if "e" in err:
        raise err["e"]
    return box.get("v")


class LiveKalodataClient:
    """KalodataProvider over an injected transport. Inert unless fully configured AND given a transport."""

    is_mock = False

    def __init__(self, config: KalodataConfig, *, transport: Optional[Transport] = None,
                 env: Optional[Mapping[str, str]] = None,
                 meter: Optional[KalodataMeter] = None,
                 sleeper: Callable[[float], None] = time.sleep,
                 timeout_runner: TimeoutRunner = call_with_timeout):
        self.config = config
        self.transport = transport
        self.env = env if env is not None else os.environ
        self.sleeper = sleeper
        self.timeout_runner = timeout_runner
        # Budget guard uses the approved ceiling; a real ledger can be attached by the caller's meter.
        self.meter = meter or KalodataMeter(None, budget_usd=config.budget_usd)
        rl = config.rate_limit
        self._bucket = TokenBucket(rate_per_second=rl.max_per_second, burst=rl.burst)

    def capabilities(self) -> List[str]:
        return [c for c in contracts.CAPABILITIES if self.config.endpoint_verified(c)]

    def _auth_headers(self) -> Dict[str, str]:
        # Read credential by name at call time; never logged. Transport decides the exact scheme.
        key = self.env.get(self.config.credential_env, "")
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _estimate_cost(self) -> float:
        """KD-REV-02: the per-request cost MUST come from operator-supplied pricing evidence.
        If none is configured, a live paid call cannot be metered and is refused — no price is invented."""
        cpr = self.config.cost_per_request_usd
        if cpr is None:
            raise ConfigError(
                f"no evidence-based per-request cost configured ({ENV_COST_PER_REQUEST}); a live paid "
                f"call cannot be metered and is refused — provider prices are never hardcoded")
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

    def fetch(self, query: contracts.Query) -> contracts.ProviderResponse:
        # Gate: refuses unless every live prerequisite is satisfied (raises ConfigError otherwise).
        self.config.require_live_ready(query.capability, self.env)
        if self.transport is None:
            raise ProviderDisabledError(
                "no transport injected — live Kalodata client is inert until an operator wires a "
                "real HTTP transport (with approved budget and verified endpoint spec)")

        # KD-REV-02: determine cost and enforce the budget BEFORE any network call.
        est = self._estimate_cost()
        self.meter.check_budget(est)                         # refuses unfunded / over-budget calls

        spec = self.config.endpoints[query.capability]
        req = self._build_request(query)
        timeout_s = self.config.rate_limit.timeout_seconds

        def _once() -> RawHttpResponse:
            if not self._bucket.allow():
                self.sleeper(self._bucket.wait_time())
            # KD-REV-03: the only real call, bounded by the configured timeout at the transport boundary.
            resp = self.timeout_runner(lambda: self.transport(req), timeout_s)
            if resp.status >= 400:
                raise classify_http_status(resp.status)(f"HTTP {resp.status}", status=resp.status)
            return resp

        resp = run_with_retry(_once, self.config.rate_limit, sleeper=self.sleeper)

        # KD-REV-02: record actual estimated usage AFTER success, marked as LIVE (not mock).
        self.meter.record_fetch(query.capability, estimated_usd=est, is_mock=False)

        rows = _dig(resp.body, spec.rows_path)
        if not isinstance(rows, list):
            raise ValidationError(f"expected a list of rows at rows_path='{spec.rows_path}'")
        next_cursor = _dig(resp.body, "next_cursor") if isinstance(resp.body, dict) else None
        return contracts.ProviderResponse(
            capability=query.capability, market=query.market, rows=list(rows),
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            observation_period=query.period,
            next_cursor=next_cursor if isinstance(next_cursor, str) else None,
            page=query.page, is_mock=False)
