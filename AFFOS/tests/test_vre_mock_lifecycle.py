"""QA — AFFOS-VRE-001 mock render lifecycle (end-to-end, deterministic, zero cost).

Proves the mock job lifecycle submit -> poll(queued->rendering->succeeded) -> fetch artifact, idempotent
resubmission, deterministic failure path, cancellation, and aspect-ratio dimensions — all offline.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre import contracts  # noqa: E402
from vre.adapter import RenderAdapter  # noqa: E402
from vre.contracts import RenderSpec  # noqa: E402
from vre.errors import ValidationError  # noqa: E402
from vre.mock_provider import MockRenderProvider  # noqa: E402


class TestMockLifecycle(unittest.TestCase):
    def test_full_lifecycle_through_adapter(self):
        a = RenderAdapter(env={})
        job = a.submit(RenderSpec(template_id="tpl-9x16", aspect_ratio="9:16", duration_s=20))
        self.assertEqual(job.status, contracts.QUEUED)
        self.assertEqual(job.mode, contracts.MOCK)
        j2 = a.poll(job.job_id)
        self.assertEqual(j2.status, contracts.RENDERING)
        j3 = a.poll(job.job_id)
        self.assertEqual(j3.status, contracts.SUCCEEDED)
        art = a.fetch_artifact(job.job_id)
        self.assertTrue(art.is_mock)
        self.assertEqual((art.width, art.height), (1080, 1920))
        self.assertEqual(art.duration_s, 20.0)
        self.assertTrue(art.url.startswith("mock://"))

    def test_immediate_complete_provider(self):
        p = MockRenderProvider(steps_to_complete=0)
        job = p.submit(RenderSpec(template_id="t"))
        self.assertEqual(p.poll(job.job_id).status, contracts.SUCCEEDED)

    def test_idempotent_resubmit_returns_same_job(self):
        a = RenderAdapter(env={})
        spec = RenderSpec(template_id="same", variables={"k": "v"})
        j1 = a.submit(spec)
        j2 = a.submit(spec)
        self.assertEqual(j1.job_id, j2.job_id)
        self.assertEqual(j1.idempotency_key, j2.idempotency_key)

    def test_failure_path_is_deterministic(self):
        a = RenderAdapter(env={})
        job = a.submit(RenderSpec(template_id="fail:boom"))
        j = a.poll(job.job_id)
        self.assertEqual(j.status, contracts.FAILED)
        self.assertIsNotNone(j.error)
        with self.assertRaises(ValidationError):
            a.fetch_artifact(job.job_id)      # no artifact for a failed render

    def test_cancel(self):
        a = RenderAdapter(env={})
        job = a.submit(RenderSpec(template_id="t"))
        self.assertEqual(a.cancel(job.job_id).status, contracts.CANCELLED)

    def test_unknown_job(self):
        with self.assertRaises(ValidationError):
            RenderAdapter(env={}).poll("vrj_nope")


if __name__ == "__main__":
    unittest.main()
