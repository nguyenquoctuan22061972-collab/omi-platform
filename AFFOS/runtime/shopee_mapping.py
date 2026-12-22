"""Shopee normalized-report-row -> durable conversion-chain mapping (P1 — additive, DRY-RUN).

Bridges the output of libs/affiliate/shopee.py:ShopeeAffiliateReportMapper.normalize() to
RevenueStore.write_conversion_chain() WITHOUT introducing a second revenue writer or a second
idempotency engine (both are reused from revenue_store). Mirrors runtime/awin_mapping.py.

Scope (P1): mapping + durable dry-run write only. No ShopeeAdapter, no runtime route change, no
migration, no Shopee API call, no credentials, no production.

Provenance invariants enforced here:
  * rows are written DRY_RUN by default; write_conversion_chain hard-codes is_verified=0.
  * nothing in this module sets is_verified=1, data_state=PRODUCTION_VERIFIED, or revenue_eligible=True.
  * attribution is NOT fabricated: a Shopee click_ref is carried for traceability but is NEVER mapped
    to tracking_link_id (no per-click sub-ID is assumed; link resolution is a later part).
"""
from __future__ import annotations

from typing import Dict, List, Mapping

# Keys the normalize() output must carry for a usable chain action.
_REQUIRED = ("source", "source_record_id")


def map_shopee_transaction(normalized: Mapping, source: str | None = None) -> Dict:
    """Map ONE already-normalized Shopee report row (ShopeeAffiliateReportMapper.normalize output)
    to the `action` dict that RevenueStore.write_conversion_chain() consumes.

    Input contract (produced by libs/affiliate/shopee.py):
      required: source, source_record_id, status, commission_amount, currency
      optional: idempotency_key, order_id, click_ref, order_value, ts
    Output contract (action for write_conversion_chain):
      source, source_record_id, tracking_link_id(""), offer_id(""), order_id, order_value(0),
      commission_amount, currency, status, ts(""), click_ref, idempotency_key, attribution_resolved(False)

    Raises ValueError if a required field is missing/empty. Fabricates nothing: order_value and ts
    default only because the P0 normalizer does not emit them yet; tracking_link_id stays "" because
    click_ref is unresolved (no per-click sub-ID assumed)."""
    missing = [k for k in _REQUIRED if not str(normalized.get(k, "")).strip()]
    if missing:
        raise ValueError("normalized Shopee row missing required field(s): " + ", ".join(missing))

    click_ref = str(normalized.get("click_ref", "") or "").strip()
    return {
        "source": source or str(normalized["source"]),
        "source_record_id": str(normalized["source_record_id"]),
        # attribution: NEVER inferred from click_ref in P1 (no per-click sub-ID assumed).
        "tracking_link_id": "",
        "click_ref": click_ref,
        "attribution_resolved": False,
        # Shopee report rows carry no AFFOS offer id and (today) no order value/timestamp.
        "offer_id": str(normalized.get("offer_id", "") or ""),
        "order_id": str(normalized.get("order_id", "") or ""),
        "order_value": normalized.get("order_value", 0) or 0,
        "commission_amount": normalized.get("commission_amount", 0),
        "currency": str(normalized.get("currency", "VND") or "VND"),
        "status": str(normalized.get("status", "PENDING") or "PENDING"),
        "ts": str(normalized.get("ts", "") or ""),
        # carried for request-level idempotency/audit; row-level dedupe uses (source, source_record_id).
        "idempotency_key": str(normalized.get("idempotency_key", "") or ""),
    }


def ingest_shopee_reports_durable(store, normalized_rows: List[Mapping], *,
                                  source: str | None = None, data_state: str = "DRY_RUN",
                                  on_duplicate: str = "skip") -> Dict:
    """Map + write each already-normalized Shopee row through the REUSED durable chain writer
    (one row per transaction). Idempotent by default (duplicates skipped via the reused
    (source, source_record_id) unique index). Returns a summary. No production call; rows stay
    unverified (write_conversion_chain writes is_verified=0)."""
    written = skipped = errors = 0
    error_ids = []
    for row in normalized_rows:
        try:
            action = map_shopee_transaction(row, source=source)
        except ValueError:
            errors += 1
            error_ids.append(row.get("source_record_id"))
            continue
        # HARDENING-A (per-row DB-error isolation): write_conversion_chain writes ONE chain in a
        # single transaction and rolls back on any error (integrity -> skip/raise, other -> raise).
        # An unexpected DB error (e.g. OperationalError, disk/IO, broken row) must NOT abort the whole
        # batch: the chain already rolled back (no partial write), so we count this row as an error and
        # keep processing the independent rows. No second idempotency/writer engine is introduced.
        try:
            ok = store.write_conversion_chain(action, data_state=data_state, on_duplicate=on_duplicate)
        except Exception:
            errors += 1
            error_ids.append(action.get("source_record_id"))
            continue
        if ok:
            written += 1
        else:
            skipped += 1
    return {"written": written, "skipped": skipped, "errors": errors,
            "error_ids": error_ids, "source": source or "shopee_affiliate_report",
            "data_state": data_state, "attribution_resolved": False}
