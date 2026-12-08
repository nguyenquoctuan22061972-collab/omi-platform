"""Shopee Affiliate report boundary for AFFOS.

This module deliberately does NOT guess Shopee API endpoints, signatures, or response fields.
The official account-specific API contract must supply an explicit field_map. Imported rows
are LIVE/unverified only; this adapter never marks revenue PRODUCTION_VERIFIED.
"""
from __future__ import annotations

import hashlib
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from AFFOS.core.money_status import canonical


_REQUIRED_MAP = ("record_id", "order_id", "status", "commission", "currency")
_STATUS_ALIASES = {
    "PENDING": "PENDING",
    "PROCESSING": "PENDING",
    "APPROVED": "APPROVED",
    "VALIDATED": "APPROVED",
    "CONFIRMED": "CONFIRMED",
    "PAID": "PAID",
    "SETTLED": "PAID",
    "CANCELLED": "CANCELLED",
    "CANCELED": "CANCELLED",
    "REJECTED": "REJECTED",
    "DECLINED": "DECLINED",
    "REFUNDED": "REFUNDED",
    "REVERSED": "REVERSED",
}


def _required_text(row: Mapping[str, Any], field: str, external_name: str) -> str:
    value = row.get(external_name)
    if value is None or str(value).strip() == "":
        raise ValueError(f"missing required Shopee report field: {field} ({external_name})")
    return str(value).strip()


def _amount(value: Any) -> str:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("invalid commission amount") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("commission amount must be finite and >= 0")
    return format(amount, "f")


class ShopeeAffiliateReportMapper:
    """Normalize one report row using an explicit API/account field mapping.

    field_map keys: record_id, order_id, status, commission, currency; optional click_ref.
    No external network call is performed.
    """

    def __init__(self, field_map: Mapping[str, str]):
        missing = [key for key in _REQUIRED_MAP if not field_map.get(key)]
        if missing:
            raise ValueError("field_map missing: " + ", ".join(missing))
        self.field_map = dict(field_map)

    def normalize(self, row: Mapping[str, Any]) -> dict:
        names = self.field_map
        record_id = _required_text(row, "record_id", names["record_id"])
        order_id = _required_text(row, "order_id", names["order_id"])
        raw_status = canonical(_required_text(row, "status", names["status"]))
        if raw_status not in _STATUS_ALIASES:
            raise ValueError(f"unsupported Shopee commission status: {raw_status}")
        currency = _required_text(row, "currency", names["currency"]).upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("currency must be a 3-letter ISO code")
        click_ref = ""
        if names.get("click_ref"):
            value = row.get(names["click_ref"])
            click_ref = str(value).strip() if value is not None else ""
        stable_key = hashlib.sha256(
            ("shopee:" + record_id).encode("utf-8")
        ).hexdigest()
        return {
            "network": "shopee",
            "source": "shopee_affiliate_report",
            "source_record_id": record_id,
            "idempotency_key": stable_key,
            "order_id": order_id,
            "click_ref": click_ref,
            "status": _STATUS_ALIASES[raw_status],
            "commission_amount": _amount(row.get(names["commission"])),
            "currency": currency,
            "data_state": "LIVE",
            "is_verified": 0,
            "revenue_eligible": False,
        }
