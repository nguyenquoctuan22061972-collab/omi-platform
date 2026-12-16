"""AIG-P1 acceptance — GatewayRouter composition does not change AIRouter (#3)."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

import libs.ai_router.router as airouter_mod  # noqa: E402
from libs.ai_router.router import AIRouter  # noqa: E402
from libs.ai_gateway.router import GatewayRouter, CANONICAL_IDS  # noqa: E402


class TestGatewayRouterComposition(unittest.TestCase):
    def test_airouter_module_unchanged(self):
        before = copy.deepcopy(airouter_mod.PROVIDERS)
        gr = GatewayRouter(env={"OPENAI_API_KEY": "k", "DEEPSEEK_API_KEY": "d"})
        gr.route("hi")
        gr.select()
        gr.fallback_chain()
        # Gateway must not mutate the stock router's PROVIDERS map.
        self.assertEqual(airouter_mod.PROVIDERS, before)
        # And the wrapped AIRouter still behaves exactly as a stock one.
        self.assertEqual(AIRouter(env={"OPENAI_API_KEY": "k"}).route("x")["status"], "dry-run")

    def test_composition_holds_an_airouter(self):
        gr = GatewayRouter(env={})
        self.assertIsInstance(gr.airouter, AIRouter)

    def test_new_providers_selectable_without_router_edit(self):
        gr = GatewayRouter(env={"DEEPSEEK_API_KEY": "d"})
        self.assertTrue(gr.available("deepseek"))      # AIRouter.available() would reject this
        self.assertEqual(gr.select(), "deepseek")
        self.assertEqual(gr.route("hi")["primary_adapter"], "ai.deepseek")

    def test_gemini_dual_auth_D3(self):
        studio = GatewayRouter(env={"GEMINI_API_KEY": "g"})
        self.assertTrue(studio.available("google_gemini"))
        self.assertEqual(studio.gemini_auth_mode(), "ai_studio")
        vertex = GatewayRouter(env={"GCP_PROJECT": "p", "GCP_LOCATION": "l", "VERTEX_MODEL": "m"})
        self.assertTrue(vertex.available("google_gemini"))
        self.assertEqual(vertex.gemini_auth_mode(), "vertex_adc")
        both = GatewayRouter(env={"GEMINI_API_KEY": "g", "GCP_PROJECT": "p",
                                  "GCP_LOCATION": "l", "VERTEX_MODEL": "m"})
        self.assertEqual(both.gemini_auth_mode(), "both")

    def test_route_is_dry_run_inert(self):
        gr = GatewayRouter(env={"OPENAI_API_KEY": "k"})
        plan = gr.route("hi")
        self.assertEqual(plan["status"], "dry-run")
        self.assertEqual(plan["phase"], "AIG-P1")
        self.assertEqual(plan["primary"], "openai")

    def test_delegates_policy_to_airouter(self):
        # order: openai, anthropic, google_gemini, ... ; with only ANTHROPIC key, anthropic is primary,
        # and the wrapped AIRouter (claude key) agrees via its own policy.
        gr = GatewayRouter(env={"ANTHROPIC_API_KEY": "k"})
        self.assertEqual(gr.select(), "anthropic")
        self.assertEqual(gr.delegated_router_primary(), "anthropic")

    def test_canonical_ids(self):
        self.assertEqual(set(CANONICAL_IDS),
                         {"openai", "anthropic", "google_gemini", "deepseek", "dashscope"})


if __name__ == "__main__":
    unittest.main()
