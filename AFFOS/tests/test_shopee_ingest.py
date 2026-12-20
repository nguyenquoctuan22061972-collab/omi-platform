"""QA — Shopee gated ingestion entrypoint (P2). Offline, no network, no credentials, no production.

Proves the three AWIN-style gates plus the Shopee-specific final STOP (no live client exists), and
that NO return path ever executes or yields a live side effect. A production-looking transport
(is_production=True) is used ONLY to prove the double-lock still STOPs — it performs no egress.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "runtime"))

import shopee_ingest  # noqa: E402

LIVE_ENV = {"DATABASE_URL": "postgresql://x/y"}   # flips repository_mode to LIVE (no real connection)


class FakeTransport:
    is_production = False
    def get(self, *a, **k):                       # pragma: no cover - must never be called
        raise AssertionError("no egress may occur in P2")


class ProdLookingTransport:
    """is_production=True ONLY to exercise the double-lock. Still performs no egress."""
    is_production = True
    def get(self, *a, **k):                        # pragma: no cover - must never be called
        raise AssertionError("no egress may occur in P2")


class TestShopeeIngestGates(unittest.TestCase):
    def _assert_stopped(self, r):
        self.assertFalse(r["executed"])
        self.assertFalse(r["shopee_live"])
        self.assertEqual(r["real_commerce_proof"], "NOT YET VERIFIED")

    def test_T1_unapproved_stops(self):
        r = shopee_ingest.run_ingestion()
        self._assert_stopped(r)
        self.assertIn("approval", r["reason"].lower())

    def test_T2_approved_but_dry_run_repo_stops(self):
        r = shopee_ingest.run_ingestion(env={}, approved=True)
        self._assert_stopped(r)
        self.assertEqual(r["repository_mode"], "DRY-RUN")

    def test_T3_live_repo_no_transport_stops(self):
        r = shopee_ingest.run_ingestion(env=LIVE_ENV, approved=True, transport=None)
        self._assert_stopped(r)
        self.assertEqual(r["repository_mode"], "LIVE")
        self.assertIn("transport", r["reason"].lower())

    def test_T4_live_repo_fake_transport_stops(self):
        r = shopee_ingest.run_ingestion(env=LIVE_ENV, approved=True, transport=FakeTransport())
        self._assert_stopped(r)
        self.assertIn("transport", r["reason"].lower())

    def test_T5_double_lock_production_transport_still_stops(self):
        r = shopee_ingest.run_ingestion(env=LIVE_ENV, approved=True, transport=ProdLookingTransport())
        self._assert_stopped(r)
        self.assertEqual(r["repository_mode"], "LIVE")
        self.assertIn("not implemented", r["reason"].lower())   # P5 deferred lock

    def test_T6_every_path_is_safe(self):
        calls = [
            shopee_ingest.run_ingestion(),
            shopee_ingest.run_ingestion(env={}, approved=True),
            shopee_ingest.run_ingestion(env=LIVE_ENV, approved=True),
            shopee_ingest.run_ingestion(env=LIVE_ENV, approved=True, transport=FakeTransport()),
            shopee_ingest.run_ingestion(env=LIVE_ENV, approved=True, transport=ProdLookingTransport()),
        ]
        for r in calls:
            self.assertFalse(r["executed"])
            self.assertFalse(r["shopee_live"])
            self.assertEqual(r["real_commerce_proof"], "NOT YET VERIFIED")


if __name__ == "__main__":
    unittest.main()
