"""QA — AFFOS-VRE-001 render-completion webhook. Offline, no network.

Proves: HMAC-SHA256 signature verification (good/bad/missing), idempotent dedupe on (job_id,status),
rejection of invalid JSON and invalid status. An unverified payload is NEVER acted upon.
"""
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.errors import ValidationError, WebhookSignatureError  # noqa: E402
from vre.webhook import WebhookVerifier, compute_signature  # noqa: E402

SECRET = "wh-secret"


def _signed(body: dict):
    raw = json.dumps(body).encode()
    return raw, {"X-Signature": compute_signature(SECRET, raw)}


class TestWebhook(unittest.TestCase):
    def test_valid_signature_parses_event(self):
        raw, hdr = _signed({"job_id": "vrj_1", "status": "succeeded", "url": "mock://a.mp4"})
        ev = WebhookVerifier(SECRET).verify_and_parse(hdr, raw)
        self.assertEqual(ev.job_id, "vrj_1")
        self.assertEqual(ev.status, "succeeded")
        self.assertEqual(ev.artifact_url, "mock://a.mp4")

    def test_bad_signature_rejected(self):
        raw = json.dumps({"job_id": "vrj_1", "status": "succeeded"}).encode()
        with self.assertRaises(WebhookSignatureError):
            WebhookVerifier(SECRET).verify_and_parse({"X-Signature": "deadbeef"}, raw)

    def test_missing_signature_rejected(self):
        raw = json.dumps({"job_id": "vrj_1", "status": "succeeded"}).encode()
        with self.assertRaises(WebhookSignatureError):
            WebhookVerifier(SECRET).verify_and_parse({}, raw)

    def test_no_secret_rejects_everything(self):
        raw, hdr = _signed({"job_id": "vrj_1", "status": "succeeded"})
        with self.assertRaises(WebhookSignatureError):
            WebhookVerifier("").verify_and_parse(hdr, raw)

    def test_invalid_json_rejected(self):
        bad = b"{not json"
        hdr = {"X-Signature": compute_signature(SECRET, bad)}
        with self.assertRaises(ValidationError):
            WebhookVerifier(SECRET).verify_and_parse(hdr, bad)

    def test_invalid_status_rejected(self):
        raw, hdr = _signed({"job_id": "vrj_1", "status": "exploded"})
        with self.assertRaises(ValidationError):
            WebhookVerifier(SECRET).verify_and_parse(hdr, raw)

    def test_idempotent_dedupe(self):
        v = WebhookVerifier(SECRET)
        raw, hdr = _signed({"job_id": "vrj_1", "status": "succeeded"})
        ev1 = v.verify_and_parse(hdr, raw)
        self.assertFalse(v.is_duplicate(ev1))
        ev2 = v.verify_and_parse(hdr, raw)
        self.assertTrue(v.is_duplicate(ev2))


if __name__ == "__main__":
    unittest.main()
