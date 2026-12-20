"""QA — AFFOS-VRE-001 Internal API (runtime). Offline, no DB, no network, no creds.

Covers: authN/authZ (401/403) via the REAL auth-rbac JWT + RBAC matrix (vre:read / vre:write), feature
flag OFF -> disabled (without invoking the adapter), the mock submit->status->artifact lifecycle, the
HMAC-verified webhook (200/401), and the honesty 'integrity' label + health never reporting live-ready.
"""
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "..", "apps", "auth-rbac", "src"))

import vre_api  # noqa: E402
from auth import jwt_util  # noqa: E402
from vre.webhook import compute_signature  # noqa: E402

SECRET = "test-secret"
ENV_ON = {"AUTH_SECRET": SECRET, "VRE_ENABLED": "1", "VRE_WEBHOOK_SECRET": "wh-secret"}
ENV_OFF = {"AUTH_SECRET": SECRET}


def _tok(roles):
    return {"Authorization": "Bearer " + jwt_util.encode({"sub": "u", "roles": roles}, SECRET)}


class TestVreApi(unittest.TestCase):
    def setUp(self):
        vre_api._MOCK_ADAPTER = None          # reset process-global mock between tests
        vre_api._WEBHOOK_SEEN.clear()         # reset process-global webhook dedup between tests

    # ---- health ----
    def test_health_requires_auth(self):
        code, _ = vre_api.handle_health({}, {}, ENV_ON)
        self.assertEqual(code, 401)

    def test_health_forbidden_for_viewer(self):
        code, _ = vre_api.handle_health({}, _tok(["Viewer"]), ENV_ON)
        self.assertEqual(code, 403)

    def test_health_ok_never_live_ready(self):
        code, body = vre_api.handle_health({}, _tok(["Manager"]), ENV_ON)
        self.assertEqual(code, 200)
        self.assertEqual(body["mode"], "mock")
        self.assertFalse(body["live_ready"])
        self.assertTrue(body["enabled"])

    # ---- submit authZ + flag ----
    def test_submit_forbidden_without_write(self):
        code, _ = vre_api.handle_submit(b'{"template_id":"t"}', _tok(["Manager"]), ENV_ON)
        self.assertEqual(code, 403)              # Manager has vre:read, not vre:write

    def test_submit_disabled_when_flag_off(self):
        code, body = vre_api.handle_submit(b'{"template_id":"t"}', _tok(["Admin"]), ENV_OFF)
        self.assertEqual(code, 404)
        self.assertEqual(body["status"], "disabled")

    def test_submit_bad_body(self):
        code, _ = vre_api.handle_submit(b"{bad", _tok(["Admin"]), ENV_ON)
        self.assertEqual(code, 400)
        code, _ = vre_api.handle_submit(b'{"no_template":1}', _tok(["Admin"]), ENV_ON)
        self.assertEqual(code, 400)

    def test_submit_malformed_types_are_400_not_500(self):
        # Review finding #3: non-numeric duration_s / wrong-shaped fields must be 400, never 500.
        cases = [
            {"template_id": "t", "duration_s": "abc"},
            {"template_id": "t", "duration_s": {"x": 1}},
            {"template_id": "t", "variables": [1, 2]},
            {"template_id": "t", "assets": "https://ok/a.png"},   # string, not a list
            {"template_id": "t", "subtitles": ["nope"]},
        ]
        for body in cases:
            code, _ = vre_api.handle_submit(json.dumps(body).encode(), _tok(["Admin"]), ENV_ON)
            self.assertEqual(code, 400, body)

    def test_submit_subtitle_and_template_id_type_safety_are_400(self):
        # Stage C R2 finding: validate RAW JSON types at the boundary — no bool()/str() coercion.
        cases = [
            {"template_id": "t", "subtitles": {"enabled": "false"}},   # string, not JSON bool
            {"template_id": "t", "subtitles": {"enabled": 1}},         # int, not JSON bool (1 != True type)
            {"template_id": "t", "subtitles": {"language": []}},       # array, not string
            {"template_id": "t", "subtitles": {"language": {}}},       # object, not string
            {"template_id": "t", "subtitles": {"source": []}},         # array, not string
            {"template_id": "t", "subtitles": {"source": {}}},         # object, not string
            {"template_id": "t", "subtitles": {"source": "burned-in"}},  # unsupported source value
            {"template_id": 123},                                      # non-string template_id
            {"template_id": ""},                                       # empty template_id
            {"template_id": "t", "subtitles": {"language": ""}},       # empty language string
        ]
        for body in cases:
            code, _ = vre_api.handle_submit(json.dumps(body).encode(), _tok(["Admin"]), ENV_ON)
            self.assertEqual(code, 400, body)

    def test_submit_valid_subtitles_accepted_in_mock(self):
        # A well-typed subtitle payload with a supported source is accepted (mock mode).
        for source in ("transcription", "provided"):
            body = {"template_id": "tpl", "subtitles": {"enabled": True, "language": "vi-VN",
                                                        "source": source}}
            code, sub = vre_api.handle_submit(json.dumps(body).encode(), _tok(["Admin"]), ENV_ON)
            self.assertEqual(code, 200, source)
            self.assertEqual(sub["mode"], "mock")
            self.assertIn("job_id", sub)

    def test_submit_internal_asset_rejected(self):
        # Review finding #4: SSRF — an internal asset URL is rejected at submit (400), never fetched.
        body = {"template_id": "t", "assets": ["http://169.254.169.254/latest/meta-data/"]}
        code, _ = vre_api.handle_submit(json.dumps(body).encode(), _tok(["Admin"]), ENV_ON)
        self.assertEqual(code, 400)

    # ---- full mock lifecycle ----
    def test_submit_then_status_lifecycle(self):
        code, sub = vre_api.handle_submit(
            json.dumps({"template_id": "tpl", "aspect_ratio": "9:16", "duration_s": 15}).encode(),
            _tok(["Admin"]), ENV_ON)
        self.assertEqual(code, 200)
        self.assertIn("MOCK", sub["integrity"])
        self.assertIn("UNVERIFIED", sub["integrity"])
        job_id = sub["job_id"]
        # poll to completion (default mock needs: QUEUED -> RENDERING -> SUCCEEDED)
        last = None
        for _ in range(4):
            code, last = vre_api.handle_status({"job_id": job_id}, _tok(["Manager"]), ENV_ON)
            self.assertEqual(code, 200)
            if last["state"] == "succeeded":
                break
        self.assertEqual(last["state"], "succeeded")
        self.assertIn("artifact", last)
        self.assertTrue(last["artifact"]["is_mock"])
        self.assertEqual((last["artifact"]["width"], last["artifact"]["height"]), (1080, 1920))

    def test_status_unknown_job(self):
        code, _ = vre_api.handle_status({"job_id": "vrj_nope"}, _tok(["Admin"]), ENV_ON)
        self.assertEqual(code, 404)

    # ---- webhook ----
    def test_webhook_valid_signature(self):
        raw = json.dumps({"job_id": "vrj_1", "status": "succeeded"}).encode()
        hdr = {"X-Signature": compute_signature("wh-secret", raw)}
        code, body = vre_api.handle_webhook(raw, hdr, ENV_ON)
        self.assertEqual(code, 200)
        self.assertFalse(body["duplicate"])

    def test_webhook_bad_signature(self):
        raw = json.dumps({"job_id": "vrj_1", "status": "succeeded"}).encode()
        code, _ = vre_api.handle_webhook(raw, {"X-Signature": "nope"}, ENV_ON)
        self.assertEqual(code, 401)

    def test_webhook_disabled_when_flag_off(self):
        raw = json.dumps({"job_id": "vrj_1", "status": "succeeded"}).encode()
        hdr = {"X-Signature": compute_signature("wh-secret", raw)}
        code, body = vre_api.handle_webhook(raw, hdr, ENV_OFF)
        self.assertEqual(code, 404)

    def test_webhook_dedup_across_requests(self):
        # Review finding #1: a provider retry across SEPARATE requests must be recognized as duplicate.
        raw = json.dumps({"job_id": "vrj_dup", "status": "succeeded"}).encode()
        hdr = {"X-Signature": compute_signature("wh-secret", raw)}
        c1, b1 = vre_api.handle_webhook(raw, hdr, ENV_ON)   # request 1
        c2, b2 = vre_api.handle_webhook(raw, hdr, ENV_ON)   # request 2 (new verifier instance)
        self.assertEqual((c1, c2), (200, 200))
        self.assertFalse(b1["duplicate"])
        self.assertTrue(b2["duplicate"])


if __name__ == "__main__":
    unittest.main()
