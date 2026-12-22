"""AFFOS Shopee report-push ingestion (P3-3b — additive, DRY-RUN only).

POST /affos/revenue/report/shopee. Accepts RAW Shopee report rows + an explicit field_map, normalizes
server-side via the reused P0 ShopeeAffiliateReportMapper, and writes each row durably via the reused
P1 shopee_mapping.ingest_shopee_reports_durable -> revenue_store.write_conversion_chain. No second
revenue writer, no second idempotency engine, NO transport, NO live client.

Invariants: mode must be "dry-run" (live -> 403); rows stay is_verified=0, attribution unresolved,
real_commerce_proof="NOT YET VERIFIED". order_value/ts are out of scope (defaulted by the mapper).
Reuses revenue_api auth/rate-limit/constants (no fork). Per CTO final spec (SHOPEE_P3_3B_FINAL_SPEC).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from typing import Callable, Dict, List, Mapping, Optional, Tuple

_HERE = os.path.dirname(__file__)
_REPO = os.path.abspath(os.path.join(_HERE, "..", ".."))
for _p in (_HERE, _REPO):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import revenue_api as rapi  # noqa: E402  (reuse verify/rate-limit/constants; no fork)
import shopee_mapping  # noqa: E402  (reuse P1 durable mapping)
from libs.affiliate.shopee import ShopeeAffiliateReportMapper  # noqa: E402  (reuse P0 normalizer)

MAX_ROWS = 1000
_LOGICAL_REQUIRED = ("record_id", "order_id", "status", "commission", "currency")
_LOGICAL_OPTIONAL = ("click_ref",)
_LOGICAL_ALLOWED = set(_LOGICAL_REQUIRED) | set(_LOGICAL_OPTIONAL)
_COL_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.- ")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_field_map(fm) -> Optional[str]:
    """Strict allowlist + column-name validation (CTO D5). Returns an error string or None."""
    if not isinstance(fm, dict):
        return "field_map must be a JSON object"
    unknown = [k for k in fm if k not in _LOGICAL_ALLOWED]
    if unknown:
        return f"field_map has unknown logical key(s): {sorted(unknown)}"
    missing = [k for k in _LOGICAL_REQUIRED if not str(fm.get(k, "")).strip()]
    if missing:
        return f"field_map missing required logical key(s): {missing}"
    seen = {}
    for k in _LOGICAL_ALLOWED:
        if k not in fm:
            continue
        col = fm[k]
        if not isinstance(col, str):
            return f"field_map[{k}] column name must be a string"
        c = col.strip()
        if not (1 <= len(c) <= 128) or any(ch not in _COL_CHARS for ch in c):
            return f"field_map[{k}] column name invalid (1-128 chars, [A-Za-z0-9_.- ])"
        if c in seen:
            return f"field_map duplicate target column '{c}' ({seen[c]} and {k})"
        seen[c] = k
    return None


def handle_shopee_report(raw_body: bytes, headers: Mapping[str, str],
                         env: Optional[Mapping[str, str]] = None, *,
                         verify: Callable = rapi._default_verify, store=None,
                         idem_store: Optional[Dict] = None, audit_sink: Optional[List] = None,
                         rate_store: Optional[Dict] = None,
                         clock: Callable[[], float] = rapi._mono,
                         now: Optional[datetime] = None) -> Tuple[int, Dict]:
    env = dict(env if env is not None else os.environ)
    audit_sink = rapi._DEFAULT_AUDIT if audit_sink is None else audit_sink
    rate_store = rapi._DEFAULT_RATE if rate_store is None else rate_store
    secret = env.get("AUTH_SECRET", "")

    # 1. body size
    if raw_body is not None and len(raw_body) > rapi.MAX_BODY_BYTES:
        return 413, {"error": f"request body exceeds {rapi.MAX_BODY_BYTES} bytes"}

    # 2. authN/authZ (reused JWT + RBAC; revenue:ingest only)
    token = rapi.bearer_from_header(headers.get("Authorization", ""))
    try:
        claims = verify(token, secret, rapi.REVENUE_INGEST_PERMISSION, env)
    except rapi.AuthFailure as e:
        return e.code, {"error": e.message}

    # 3. JSON object
    try:
        data = json.loads(raw_body or b"{}")
        if not isinstance(data, dict):
            raise ValueError("body must be a JSON object")
    except (json.JSONDecodeError, ValueError) as e:
        return 400, {"error": f"invalid JSON body: {e}"}

    # 4. provider
    if str(data.get("provider", "")).lower() != "shopee":
        return 400, {"error": "provider must be 'shopee'"}

    # 5. mode: dry-run only; live rejected
    mode = str(data.get("mode", "")).lower()
    if mode == "live":
        return 403, {"error": "live report ingestion not permitted (dry-run only)"}
    if mode != "dry-run":
        return 400, {"error": "mode must be 'dry-run'"}

    # 6. field_map (strict) + defensive mapper construction (FIX-02: ValueError -> 400).
    # Built BEFORE any idempotency reservation so a bad field_map never leaves a pending key.
    fm_err = _validate_field_map(data.get("field_map"))
    if fm_err:
        return 400, {"error": fm_err}
    # HARDENING-B (field_map whitespace): _validate_field_map validates on the STRIPPED column name,
    # so a name like " report_id " passes validation; build the mapper from the SAME stripped values
    # (and reuse them for the record_id lookup below) so validation and mapper never disagree on which
    # raw column a logical key points at. Edge whitespace is normalized, not silently honoured.
    field_map = {k: (v.strip() if isinstance(v, str) else v)
                 for k, v in data["field_map"].items()}
    try:
        mapper = ShopeeAffiliateReportMapper(field_map)
    except ValueError as e:
        return 400, {"error": f"invalid field_map: {e}"}

    # 7. rows: list, non-empty, bounded
    rows = data.get("rows")
    if not isinstance(rows, list):
        return 400, {"error": "rows must be a list"}
    if len(rows) == 0:
        return 400, {"error": "rows must not be empty"}
    if len(rows) > MAX_ROWS:
        return 413, {"error": f"rows exceed MAX_ROWS={MAX_ROWS}"}

    # store is required for a durable report write (fail loud, never silently drop rows)
    if store is None:
        return 503, {"error": "durable store required for report ingestion"}

    # ---- rate limit FIRST (FIX-01) ----
    # Checked BEFORE reserving an Idempotency-Key, so a 429 never leaves a pending reservation that
    # would wedge later retries. A retry after the window reserves and processes normally.
    if rapi._rate_limited((claims or {}).get("sub") or token, rate_store, clock):
        return 429, {"error": "rate limit exceeded", "retry_after_s": rapi.RATE_WINDOW_S}

    # ---- batch idempotency (reused durable store) ----
    idem_key = headers.get("Idempotency-Key") or ""
    body_hash = hashlib.sha256(raw_body or b"").hexdigest()
    reserved = False
    if idem_key:
        state, cached = store.reserve(idem_key, body_hash)
        if state == "replay":
            return (422 if cached.get("processing_status") == "rejected" else 200), cached
        if state == "conflict":
            return 409, {"error": "Idempotency-Key reused with a different body", "idempotency_key": idem_key}
        if state == "pending":
            return 409, {"error": "request with this Idempotency-Key is still being processed",
                         "idempotency_key": idem_key}
        reserved = True

    # HARDENING-A (batch idempotency finalize): everything from here runs under a guard so that an
    # UNEXPECTED failure after the Idempotency-Key was reserved never leaves the key wedged in
    # "pending" (which would make every later retry return 409 forever). On such a failure we finalize
    # the reserved key with a TERMINAL "rejected" response via the REUSED commit_response (no second
    # idempotency engine), so a retry replays 422 instead of hanging. Per-row DB errors are already
    # isolated inside ingest_shopee_reports_durable; this guard covers residual surprises (e.g. audit).
    try:
        # ---- normalize (reused P0 mapper; constructed above) with per-row isolation ----
        normalized: List[Dict] = []
        norm_errors = 0
        norm_error_ids: List = []
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                norm_errors += 1
                norm_error_ids.append(f"row[{i}]:not-object")
                continue
            try:
                normalized.append(mapper.normalize(row))
            except ValueError:
                norm_errors += 1
                rid = row.get(field_map.get("record_id", ""), f"row[{i}]")
                norm_error_ids.append(str(rid))

        # ---- durable write (reused P1 path -> write_conversion_chain, DRY_RUN, is_verified=0) ----
        res = shopee_mapping.ingest_shopee_reports_durable(store, normalized, data_state="DRY_RUN")

        written = res["written"]
        skipped = res["skipped"]
        errors = norm_errors + res["errors"]
        error_ids = norm_error_ids + res["error_ids"]

        if written == 0 and errors > 0:
            processing_status, code = "rejected", 422
        elif errors > 0:
            processing_status, code = "partial", 200
        else:
            processing_status, code = "completed", 200

        response = {
            "processing_status": processing_status,
            "data_state": "DRY_RUN",
            "real_commerce_proof": "NOT YET VERIFIED",
            "provider": "shopee", "mode": "dry-run",
            "written": written, "skipped": skipped, "errors": errors, "error_ids": error_ids,
            "attribution_resolved": False,
            "idempotency_key": idem_key or None,
        }

        # ---- audit + idempotency commit ----
        actor = (claims or {}).get("sub")
        meta = {"written": written, "skipped": skipped, "errors": errors, "status": processing_status}
        store.audit("revenue_report_shopee", actor, "shopee", meta)
        if reserved:
            store.commit_response(idem_key, response)
        audit_sink.append({"ts": _now_iso(), "event": "revenue_report_shopee", "actor": actor,
                           "target": "shopee", "meta": meta})
        return code, response
    except Exception:
        # Unexpected failure after reservation: finalize the key as rejected so retries replay a
        # terminal 422 (never a wedged 409 pending). Reuses the existing idempotency store only.
        if reserved:
            terminal = {
                "processing_status": "rejected", "data_state": "DRY_RUN",
                "real_commerce_proof": "NOT YET VERIFIED", "provider": "shopee", "mode": "dry-run",
                "written": 0, "skipped": 0, "errors": len(rows),
                "error_ids": ["batch:unexpected-error"], "attribution_resolved": False,
                "idempotency_key": idem_key,
            }
            try:
                store.commit_response(idem_key, terminal)
            except Exception:
                pass  # best-effort finalize; retention job reclaims a still-pending key (see 0004)
        return 500, {"error": "internal error during report ingestion",
                     "idempotency_key": idem_key or None}
