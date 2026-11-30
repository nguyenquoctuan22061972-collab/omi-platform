"""AFF-KD-001 — Live client machinery (Phase 2). INERT by construction — no network in committed code.

Like runtime.provider_runner, the ONLY place a real HTTP call could happen is an injected `transport`
callable supplied by the operator. With no transport (the default), every live fetch raises before any
call. This module imports no HTTP library and performs no I/O itself; it only:
  * refuses unless config.require_live_ready(capability) passes (flag+live+budget+credential+base_url+spec),
  * builds a RequestDescriptor from the operator-supplied EndpointSpec,
  * rate-limits + retries (bounded) + classifies errors,
  * extracts rows via the spec's rows_path and returns a ProviderResponse(is_mock=False).

The credential value is read from the environment BY NAME at call time and handed to the transport;
it is never logged, never stored, never placed in committed code.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional

from . import contracts
from .config import KalodataConfig
from .errors import ProviderDisabledError, ValidationError, classify_http_status
from .ratelimit import TokenBucket, run_with_retry


@dataclass(frozen=True)
class RequestDescriptor:
    method: str
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    params: Dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class RawHttpResponse:
    status: int
    body: object = None                      # parsed JSON (dict/list) the operator transport returns


# A transport performs ONE real HTTP request. Injected by the operator; absent => inert.
Transport = Callable[[RequestDescriptor], RawHttpResponse]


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
    """KalodataProvider over an injected transport. Inert unless fully configured AND given a transport."""

    is_mock = False

    def __init__(self, config: KalodataConfig, *, transport: Optional[Transport] = None,
                 env: Optional[Mapping[str, str]] = None,
                 sleeper: Callable[[float], None] = time.sleep):
        self.config = config
        self.transport = transport
        self.env = env if env is not None else os.environ
        self.sleeper = sleeper
        rl = config.rate_limit
        self._bucket = TokenBucket(rate_per_second=rl.max_per_second, burst=rl.burst)

    def capabilities(self) -> List[str]:
        return [c for c in contracts.CAPABILITIES if self.config.endpoint_verified(c)]

    def _auth_headers(self) -> Dict[str, str]:
        # Read credential by name at call time; never logged. Transport decides the exact scheme.
        key = self.env.get(self.config.credential_env, "")
        return {"Authorization": f"Bearer {key}"} if key else {}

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
        return RequestDescriptor(method=spec.method, url=url, headers=self._auth_headers(), params=params)

    def fetch(self, query: contracts.Query) -> contracts.ProviderResponse:
        # Gate: refuses unless every live prerequisite is satisfied (raises ConfigError otherwise).
        self.config.require_live_ready(query.capability, self.env)
        if self.transport is None:
            raise ProviderDisabledError(
                "no transport injected — live Kalodata client is inert until an operator wires a "
                "real HTTP transport (with approved budget and verified endpoint spec)")

        spec = self.config.endpoints[query.capability]
        req = self._build_request(query)

        def _once() -> RawHttpResponse:
            if not self._bucket.allow():
                self.sleeper(self._bucket.wait_time())
            resp = self.transport(req)                       # the ONLY real call, operator-supplied
            if resp.status >= 400:
                raise classify_http_status(resp.status)(f"HTTP {resp.status}", status=resp.status)
            return resp

        resp = run_with_retry(_once, self.config.rate_limit, sleeper=self.sleeper)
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
