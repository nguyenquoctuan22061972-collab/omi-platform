"""AIG-P1.1 CTO fix #3 — Gemini D3 dual auth synced across availability, adapter config and is_configured().

Four auth groups: none / AI-Studio only / Vertex-ADC only / both. For every group the GatewayRouter's
availability and the GeminiGatewayAdapter's is_configured() MUST agree (shared provider_env contract).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.router import GatewayRouter  # noqa: E402
from libs.ai_gateway.adapters.base import GeminiGatewayAdapter  # noqa: E402

AI_STUDIO = {"GEMINI_API_KEY": "g"}
VERTEX = {"GCP_PROJECT": "p", "GCP_LOCATION": "l", "VERTEX_MODEL": "m"}
BOTH = {**AI_STUDIO, **VERTEX}
NONE = {}


class TestGeminiAuthGroups(unittest.TestCase):
    def _assert_group(self, env, *, available, mode, configured):
        gr = GatewayRouter(env=env)
        ad = GeminiGatewayAdapter(env)
        # availability (router) and is_configured (adapter) must be identical for this env.
        self.assertEqual(gr.available("google_gemini"), available)
        self.assertEqual(ad.is_configured(), configured)
        self.assertEqual(gr.available("google_gemini"), ad.is_configured(), "availability != is_configured")
        # auth mode reported consistently by router and adapter.
        self.assertEqual(gr.gemini_auth_mode(), mode)
        self.assertEqual(ad.auth_mode(), mode)
        self.assertEqual(ad.health()["auth_mode"], mode)
        self.assertEqual(ad.health()["configured"], configured)

    def test_group_none(self):
        self._assert_group(NONE, available=False, mode=None, configured=False)

    def test_group_ai_studio_only(self):
        self._assert_group(AI_STUDIO, available=True, mode="ai_studio", configured=True)

    def test_group_vertex_adc_only(self):
        self._assert_group(VERTEX, available=True, mode="vertex_adc", configured=True)

    def test_group_both(self):
        self._assert_group(BOTH, available=True, mode="both", configured=True)

    def test_partial_vertex_is_not_configured(self):
        # Missing GCP_LOCATION → Vertex path incomplete, no AI-Studio key → not available/configured.
        env = {"GCP_PROJECT": "p", "VERTEX_MODEL": "m"}
        gr = GatewayRouter(env=env)
        ad = GeminiGatewayAdapter(env)
        self.assertFalse(gr.available("google_gemini"))
        self.assertFalse(ad.is_configured())
        self.assertIsNone(ad.auth_mode())

    def test_health_missing_env_cleared_when_configured(self):
        self.assertEqual(GeminiGatewayAdapter(BOTH).health()["missing_env"], [])
        self.assertTrue(GeminiGatewayAdapter(NONE).health()["missing_env"])  # non-empty hint when unset


if __name__ == "__main__":
    unittest.main()
