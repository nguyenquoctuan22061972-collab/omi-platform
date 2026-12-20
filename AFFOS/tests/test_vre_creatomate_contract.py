"""QA — AFFOS-VRE-001 Stage D: verified Creatomate wire-contract mapping. Offline, no network, no creds.

Proves the live request builder maps OUR normalized fields onto Creatomate's DOCUMENTED payload
(`variables` -> `modifications`), parses the documented response (id/status/url, errors/warnings, array
form), and normalizes Creatomate statuses onto our lifecycle states — all via a FAKE cancellable transport
(operator stand-in; no real call, no credits). The live path stays inert without such a transport.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre import contracts  # noqa: E402
from vre.client import RawHttpResponse  # noqa: E402
from vre.config import RateLimitConfig, VreConfig  # noqa: E402
from vre.contracts import RenderSpec  # noqa: E402
from vre.creatomate_adapter import CreatomateProvider  # noqa: E402
from vre.creatomate_contract import STATUS_MAP, creatomate_endpoints, normalize_status  # noqa: E402
from vre.errors import ValidationError  # noqa: E402

_ENV = {"CREATOMATE_API_KEY": "k-xxxx"}


def _cfg():
    return VreConfig(
        enabled=True, live=True, provider="creatomate", base_url="https://api.creatomate.com",
        credential_env="CREATOMATE_API_KEY", budget_usd=5.0, cost_per_render_usd=0.5,
        rate_limit=RateLimitConfig(max_per_second=1000.0, burst=1000, timeout_seconds=1.0, max_retries=2),
        endpoints=creatomate_endpoints())


class _CapturingTransport:
    cancellable = True

    def __init__(self, status=202, body=None):
        self.status, self.body, self.last_request = status, body, None

    def __call__(self, request, cancel):
        self.last_request = request
        return RawHttpResponse(status=self.status, body=self.body)


class TestCreatomateContract(unittest.TestCase):
    def test_status_map_targets_are_valid_states(self):
        for provider_status, normalized in STATUS_MAP.items():
            self.assertIn(normalized, contracts.STATES, provider_status)
        self.assertEqual(normalize_status("PLANNED"), contracts.QUEUED)   # case-insensitive
        self.assertEqual(normalize_status("unknown"), "")

    def test_endpoints_match_official_docs(self):
        eps = creatomate_endpoints()
        self.assertEqual(eps["submit"].path, "/v2/renders")
        self.assertEqual(eps["submit"].method, "POST")
        self.assertEqual(eps["submit"].field_map, {"variables": "modifications"})
        self.assertEqual(eps["poll"].path, "/v2/renders/{id}")
        self.assertEqual(eps["poll"].method, "GET")

    def test_submit_outgoing_body_uses_modifications_not_variables(self):
        tr = _CapturingTransport(status=202, body={"id": "re_1", "status": "planned"})
        c = CreatomateProvider(_cfg(), env=_ENV, transport=tr)
        job = c.submit(RenderSpec(template_id="tpl-abc", variables={"Title": "Xin chào"}))
        sent = tr.last_request
        self.assertEqual(sent.method, "POST")
        self.assertEqual(sent.url, "https://api.creatomate.com/v2/renders")
        self.assertEqual(sent.body, {"template_id": "tpl-abc", "modifications": {"Title": "Xin chào"}})
        self.assertNotIn("variables", sent.body)                 # no un-mapped field leaks out
        self.assertEqual(sent.headers.get("Authorization"), "Bearer k-xxxx")
        self.assertEqual(job.job_id, "re_1")
        self.assertEqual(job.status, contracts.QUEUED)           # "planned" -> queued
        self.assertEqual(job.mode, contracts.LIVE)

    def test_submit_accepts_array_response_form(self):
        tr = _CapturingTransport(status=202, body=[{"id": "re_2", "status": "waiting"}])
        c = CreatomateProvider(_cfg(), env=_ENV, transport=tr)
        job = c.submit(RenderSpec(template_id="t"))
        self.assertEqual(job.job_id, "re_2")
        self.assertEqual(job.status, contracts.QUEUED)           # "waiting" -> queued

    def test_submit_rejects_provider_errors(self):
        tr = _CapturingTransport(status=202, body={"id": "re_3", "status": "planned",
                                                   "errors": ["invalid modification: Title"]})
        c = CreatomateProvider(_cfg(), env=_ENV, transport=tr)
        with self.assertRaises(ValidationError):
            c.submit(RenderSpec(template_id="t"))

    def test_poll_maps_status_and_returns_artifact_url(self):
        c = CreatomateProvider(_cfg(), env=_ENV,
                               transport=_CapturingTransport(status=200, body={
                                   "id": "re_1", "status": "succeeded", "url": "https://cdn.test/re_1.mp4"}))
        job = c.poll("re_1")
        self.assertEqual(job.status, contracts.SUCCEEDED)
        self.assertEqual(job.cost_meta.get("artifact_url"), "https://cdn.test/re_1.mp4")

    def test_poll_rendering_status_maps(self):
        c = CreatomateProvider(_cfg(), env=_ENV,
                               transport=_CapturingTransport(status=200, body={"id": "re_1",
                                                                               "status": "transcribing"}))
        self.assertEqual(c.poll("re_1").status, contracts.RENDERING)   # transcribing -> rendering

    def test_poll_unknown_status_raises(self):
        c = CreatomateProvider(_cfg(), env=_ENV,
                               transport=_CapturingTransport(status=200, body={"id": "x",
                                                                               "status": "frobnicate"}))
        with self.assertRaises(ValidationError):
            c.poll("re_1")

    def test_poll_url_is_templated_safely(self):
        tr = _CapturingTransport(status=200, body={"id": "re_9", "status": "rendering"})
        c = CreatomateProvider(_cfg(), env=_ENV, transport=tr)
        c.poll("re_9")
        self.assertEqual(tr.last_request.url, "https://api.creatomate.com/v2/renders/re_9")

    def test_poll_rejects_unsafe_job_id(self):
        c = CreatomateProvider(_cfg(), env=_ENV,
                               transport=_CapturingTransport(status=200, body={"status": "rendering"}))
        with self.assertRaises(ValidationError):
            c.poll("../../etc/passwd")

    def test_cancel_is_not_faked(self):
        from vre.errors import ProviderDisabledError
        c = CreatomateProvider(_cfg(), env=_ENV, transport=_CapturingTransport())
        with self.assertRaises(ProviderDisabledError):
            c.cancel("re_1")


if __name__ == "__main__":
    unittest.main()
