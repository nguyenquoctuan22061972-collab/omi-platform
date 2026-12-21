"""AFFOS production Shopee ingestion caller (P2 — prepared, NOT executed live).

Mirrors runtime/awin_ingest.py: the single gated entrypoint that WOULD wire Shopee into a LIVE
Postgres repository. It is GATED and makes NO live call — and, unlike AWIN, it has NO live client
at all yet (ShopeeAdapter/transport = P5, deferred), so it STOPs even when every gate is satisfied.

run_ingestion() STOPs unless ALL hold:
  (a) approved=True            — internal gate input; NOT proof of authenticated CEO approval.
                                 Real authorization stays with the route/store (Auth-RBAC + approvals).
  (b) repository_mode == LIVE  — DATABASE_URL/SUPABASE_DB_URL configured (reused runtime.repository_mode).
  (c) a production transport    — transport is not None and transport.is_production is True.
Even when (a)+(b)+(c) hold it STOPs: "shopee live adapter not implemented (P5 deferred)".
No secret is read or printed. No network import occurs.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, Mapping, Optional

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import runtime  # noqa: E402  (reused: repository_mode / build_repository)


def _stop(reason: str, mode: str) -> Dict:
    return {"executed": False, "reason": reason, "repository_mode": mode,
            "shopee_live": False, "real_commerce_proof": "NOT YET VERIFIED"}


def run_ingestion(env: Optional[Mapping[str, str]] = None, start: str = "", end: str = "",
                  approved: bool = False, transport=None) -> Dict:
    """Gated Shopee ingestion entrypoint. Returns a STOP dict; never makes a live call.
    `start`/`end` are accepted for signature parity with awin_ingest; Shopee ingestion is
    report-push (see shopee_mapping.ingest_shopee_reports_durable), not a window fetch."""
    env = dict(env or {})
    mode = runtime.repository_mode(env)

    # --- same three gates as awin_ingest.run_ingestion, same order ---
    if not approved:
        return _stop("CTO approval required before any Shopee live ingestion — STOP.", mode)
    if mode != "LIVE":
        return _stop("repository is DRY-RUN; LIVE requires DATABASE_URL/SUPABASE_DB_URL.", mode)
    if transport is None or not getattr(transport, "is_production", False):
        return _stop("production transport (real egress) required; refusing fake/test transport.", mode)

    # --- Shopee-specific final lock: no live client exists yet (P5 deferred) ---
    # Reachable only with approval + LIVE repo + production transport, yet STILL no live egress:
    # there is no ShopeeLiveClient to import or construct, so nothing can be sent.
    return _stop("shopee live adapter not implemented (P5 deferred).", mode)
