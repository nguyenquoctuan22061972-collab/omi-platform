"""AFFOS Internal VRE API (AFFOS-VRE-001) — additive, MOCK-ONLY, feature-flagged OFF by default.

Wired into runtime/server.py:
  GET  /affos/vre/health   — VRE readiness (mock vs live), SEPARATE from /health (no store).
  POST /affos/vre/submit   — submit a render (MOCK); returns a deterministic job lifecycle handle.
  GET  /affos/vre/status   — poll a render job (MOCK); on success returns + persists artifact metadata.
  POST /affos/vre/webhook  — render-completion webhook; HMAC-signature verified, idempotent.

Invariants (per Issue #19):
  - AuthZ reuses revenue_api JWT HS256 + RBAC: 'vre:read' (health/status), 'vre:write' (submit).
    Unauthenticated -> 401, unauthorized -> 403. The webhook is provider-called: NOT JWT, but its HMAC
    signature is verified against VRE_WEBHOOK_SECRET; a bad/missing signature -> 401.
  - Feature flag VRE_ENABLED is OFF by default -> a disabled response WITHOUT invoking the adapter.
  - MOCK ONLY: never a live/paid render. Health never reports live readiness in this build.
  - Reuses the cost reservation meter + the existing cost_ledger audit; records an execution_id per call.
    No revenue recognition; Economics Engine untouched; no credentials exposed.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from typing import Callable, Dict, Mapping, Optional, Tuple

_HERE = os.path.dirname(__file__)
_CORE = os.path.abspath(os.path.join(_HERE, "..", "core"))
for _p in (_HERE, _CORE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import revenue_api  # noqa: E402  (reuse auth: bearer_from_header, _default_verify, AuthFailure)

VRE_READ_PERMISSION = "vre:read"
VRE_WRITE_PERMISSION = "vre:write"
_MARKET_DEFAULT = "VN"
_INTEGRITY = ("MOCK — synthetic render artifact, NOT a verified production video; "
              "Vietnamese subtitle/voice accuracy UNVERIFIED (requires Stage D POC)")

# Process-global mock adapter so submit -> status share in-process job state within one server process.
_MOCK_ADAPTER = None
# Process-global webhook dedup store so (provider, job_id, status) is deduplicated ACROSS HTTP requests
# within this process. NOTE: process-local only — NOT durable across restarts/replicas (a DB/ledger-keyed
# dedup is a documented follow-up). The webhook is non-mutating, so this is a reporting guard, not state.
_WEBHOOK_SEEN: set = set()


def _enabled(env: Mapping[str, str]) -> bool:
    return env.get("VRE_ENABLED") == "1"


def _mock_adapter(env: Mapping[str, str]):
    global _MOCK_ADAPTER
    if _MOCK_ADAPTER is None:
        from vre.adapter import RenderAdapter
        _MOCK_ADAPTER = RenderAdapter(env=dict(env))   # mock by default (no transport, flags irrelevant)
    return _MOCK_ADAPTER


def _authorize(headers, env, permission, *, verify):
    secret = env.get("AUTH_SECRET", "")
    token = revenue_api.bearer_from_header(headers.get("Authorization", ""))
    return verify(token, secret, permission, env)      # raises AuthFailure(401|403)


def _meter_for(store, provider: str):
    """Durable cost audit only when a usable store is supplied; else in-memory (never silently 'durable')."""
    from vre.metering import VreMeter
    ledger = None
    if store is not None and getattr(store, "conn", None) is not None:
        import cost_ledger
        ledger = cost_ledger.CostLedger(store.conn, getattr(store, "ph", "?"))
    return VreMeter(ledger, budget_usd=0.0, provider=provider)


def _audit_mode(meter) -> str:
    return "durable" if getattr(meter, "ledger", None) is not None else "in-memory"


def _disabled() -> Tuple[int, Dict]:
    return 404, {"status": "disabled", "feature": "vre", "note": "VRE_ENABLED is off"}


def handle_health(query, headers, env=None, *, store=None, verify=None) -> Tuple[int, Dict]:
    env = dict(env if env is not None else os.environ)
    verify = verify or revenue_api._default_verify
    try:
        _authorize(headers, env, VRE_READ_PERMISSION, verify=verify)
    except revenue_api.AuthFailure as e:
        return e.code, {"error": e.message}
    from vre.config import DEFAULT_PROVIDER
    return 200, {
        "status": "ok", "feature": "vre",
        "enabled": _enabled(env),
        "mode": "mock",
        "live_ready": False,                       # NEVER report live readiness in a mock-only build
        "provider": env.get("VRE_PROVIDER", DEFAULT_PROVIDER),
        "market": env.get("VRE_MARKET", _MARKET_DEFAULT),
        "note": "mock mode only; live transport disabled (no verified EndpointSpec / credential)",
    }


def handle_submit(raw_body: bytes, headers, env=None, *, store=None, verify=None) -> Tuple[int, Dict]:
    env = dict(env if env is not None else os.environ)
    verify = verify or revenue_api._default_verify
    try:
        _authorize(headers, env, VRE_WRITE_PERMISSION, verify=verify)
    except revenue_api.AuthFailure as e:
        return e.code, {"error": e.message}
    if not _enabled(env):
        return _disabled()
    from vre.contracts import RenderSpec, SubtitleSpec
    from vre.errors import RenderError
    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (ValueError, UnicodeDecodeError):
        return 400, {"error": "invalid JSON body"}
    if not isinstance(body, dict) or not body.get("template_id"):
        return 400, {"error": "template_id is required"}
    # Type-guard the request shape at the boundary so a malformed body is 400, never 500.
    variables = body.get("variables")
    if variables is None:
        variables = {}
    if not isinstance(variables, dict):
        return 400, {"error": "variables must be an object"}
    assets = body.get("assets")
    if assets is None:
        assets = []
    if not isinstance(assets, list):
        return 400, {"error": "assets must be a list"}
    sub = body.get("subtitles")
    if sub is None:
        sub = {}
    if not isinstance(sub, dict):
        return 400, {"error": "subtitles must be an object"}
    spec = RenderSpec(
        template_id=str(body["template_id"]),
        variables=variables,
        aspect_ratio=str(body.get("aspect_ratio") or "9:16"),
        duration_s=body.get("duration_s"),
        assets=assets,
        subtitles=SubtitleSpec(enabled=bool(sub.get("enabled", False)),
                               language=str(sub.get("language") or "vi-VN"),
                               source=str(sub.get("source") or "transcription")),
        output_format=str(body.get("output_format") or "mp4"),
        market=str(body.get("market") or env.get("VRE_MARKET") or _MARKET_DEFAULT))
    execution_id = "vrx_" + uuid.uuid4().hex[:16]
    adapter = _mock_adapter(env)
    try:
        job = adapter.submit(spec)            # submit validates the spec; RenderError -> 400
    except RenderError as e:
        return 400, {"error": str(e)}
    meter = _meter_for(store, adapter.config.provider)
    meter.record_render("submit", estimated_usd=0.0, run_id=execution_id, is_mock=True)
    return 200, {
        "status": "ok", "mode": "mock", "execution_id": execution_id,
        "job_id": job.job_id, "idempotency_key": job.idempotency_key, "state": job.status,
        "provider": job.provider, "progress": job.progress, "integrity": _INTEGRITY,
        "audit": _audit_mode(meter),
    }


def handle_status(query, headers, env=None, *, store=None, verify=None) -> Tuple[int, Dict]:
    env = dict(env if env is not None else os.environ)
    verify = verify or revenue_api._default_verify
    try:
        _authorize(headers, env, VRE_READ_PERMISSION, verify=verify)
    except revenue_api.AuthFailure as e:
        return e.code, {"error": e.message}
    if not _enabled(env):
        return _disabled()
    from vre import contracts
    job_id = str(query.get("job_id") or "")
    if not job_id:
        return 400, {"error": "job_id is required"}
    from vre.errors import RenderError
    adapter = _mock_adapter(env)
    try:
        job = adapter.poll(job_id)
    except RenderError as e:
        return 404, {"error": str(e)}
    out = {"status": "ok", "mode": "mock", "job_id": job.job_id, "state": job.status,
           "progress": job.progress, "provider": job.provider, "integrity": _INTEGRITY}
    if job.status == contracts.SUCCEEDED:
        from vre.storage import ArtifactStore
        art = adapter.fetch_artifact(job_id)
        store_dir = env.get("VRE_STORAGE_DIR", "")
        try:
            retention = int(env.get("VRE_RETENTION_DAYS", "0") or "0")
        except ValueError:
            retention = 0
        art = ArtifactStore(store_dir, retention).persist(art)
        out["artifact"] = {"url": art.url, "width": art.width, "height": art.height,
                           "duration_s": art.duration_s, "bytes": art.bytes, "is_mock": art.is_mock,
                           "stored_ref": art.stored_ref}
    elif job.status == contracts.FAILED:
        out["error"] = job.error
    return 200, out


def handle_webhook(raw_body: bytes, headers, env=None, *, store=None) -> Tuple[int, Dict]:
    env = dict(env if env is not None else os.environ)
    if not _enabled(env):
        return _disabled()
    from vre.config import ENV_WEBHOOK_SECRET, DEFAULT_PROVIDER
    from vre.webhook import WebhookVerifier
    from vre.errors import WebhookSignatureError, ValidationError
    secret = env.get(ENV_WEBHOOK_SECRET, "")
    # Shared process-global dedup store => a provider retry across requests is recognized as a duplicate.
    verifier = WebhookVerifier(secret, provider=env.get("VRE_PROVIDER", DEFAULT_PROVIDER),
                               seen=_WEBHOOK_SEEN)
    try:
        event = verifier.verify_and_parse(headers, raw_body or b"")
    except WebhookSignatureError as e:
        return 401, {"error": str(e)}
    except ValidationError as e:
        return 400, {"error": str(e)}
    duplicate = verifier.is_duplicate(event)
    return 200, {"status": "ok", "mode": "mock", "job_id": event.job_id, "state": event.status,
                 "duplicate": duplicate, "provider": event.provider}
