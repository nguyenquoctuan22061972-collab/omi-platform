"""AIG-P1.2 CTO fix #2 — bootstrap identity ownership: teardown unregisters a name ONLY while the live
registry entry is STILL the exact Gateway class. If another module replaced the name, the foreign adapter
is left intact.

Scenario required by the CTO:
  1. Gateway registers its adapter (ai.openai -> OpenAIGatewayAdapter).
  2. Another module replaces the SAME registry name with a different class.
  3. Gateway teardown runs.
  4. The foreign adapter must remain registered (not removed by the Gateway).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.integrations import registry as reg  # noqa: E402
from libs.integrations.base import Adapter  # noqa: E402
from libs.ai_gateway import bootstrap as bs  # noqa: E402
from libs.ai_gateway.adapters.base import OpenAIGatewayAdapter  # noqa: E402

ENABLED = {"AI_GATEWAY_ENABLED": "1"}


class _ForeignReplacement(Adapter):
    """A DIFFERENT module's class that later takes over the "ai.openai" registry name."""
    name = "ai.openai"
    required_env = []


class _CleanRegistry(unittest.TestCase):
    def setUp(self):
        self._ext_before = reg.registered_extensions()
        self._builtins_before = sorted(reg.ADAPTERS)
        self.addCleanup(self._restore)

    def _restore(self):
        for name in list(reg.registered_extensions()):
            if name not in self._ext_before:
                reg.unregister(name)
        bs._REGISTERED.clear()  # test-only cleanup
        self.assertEqual(reg.registered_extensions(), self._ext_before)
        self.assertEqual(sorted(reg.ADAPTERS), self._builtins_before)


class TestBootstrapIdentityOwnership(_CleanRegistry):
    def test_replaced_name_is_not_torn_down(self):
        # 1. Gateway registers its adapters (ai.openai -> OpenAIGatewayAdapter).
        bs.bootstrap_ai_gateway(ENABLED)
        self.assertIs(reg.registered_extensions()["ai.openai"], OpenAIGatewayAdapter)
        self.assertIn("ai.openai", bs.registered_names())

        # 2. Another module REPLACES the same registry name with its own class.
        reg.register("ai.openai", _ForeignReplacement)
        self.assertIs(reg.registered_extensions()["ai.openai"], _ForeignReplacement)

        # 3. Gateway teardown.
        removed = bs.teardown_ai_gateway()

        # 4. The foreign adapter is still registered (NOT removed); ai.openai is not in removed.
        self.assertIn("ai.openai", reg.registered_extensions())
        self.assertIs(reg.registered_extensions()["ai.openai"], _ForeignReplacement)
        self.assertNotIn("ai.openai", removed)
        # Gateway dropped its stale claim on the replaced name.
        self.assertNotIn("ai.openai", bs.registered_names())
        # The Gateway's OTHER (unreplaced) adapters were torn down normally.
        self.assertEqual(set(removed), {"ai.anthropic", "ai.gemini", "ai.deepseek", "ai.dashscope"})
        for n in ("ai.anthropic", "ai.gemini", "ai.deepseek", "ai.dashscope"):
            self.assertNotIn(n, reg.registered_extensions())

    def test_unreplaced_name_is_torn_down_normally(self):
        bs.bootstrap_ai_gateway(ENABLED)
        removed = bs.teardown_ai_gateway()
        # No replacement happened → all five of our own adapters come out.
        self.assertEqual(set(removed),
                         {"ai.openai", "ai.anthropic", "ai.gemini", "ai.deepseek", "ai.dashscope"})
        self.assertEqual(bs.registered_names(), [])

    def test_explicit_teardown_of_replaced_name_still_refuses(self):
        bs.bootstrap_ai_gateway(ENABLED)
        reg.register("ai.openai", _ForeignReplacement)
        # Even explicitly asking to tear down ai.openai must not remove the foreign class.
        removed = bs.teardown_ai_gateway(["ai.openai"])
        self.assertEqual(removed, [])
        self.assertIs(reg.registered_extensions()["ai.openai"], _ForeignReplacement)


if __name__ == "__main__":
    unittest.main()
