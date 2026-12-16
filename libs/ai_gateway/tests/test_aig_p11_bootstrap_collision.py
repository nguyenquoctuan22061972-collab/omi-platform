"""AIG-P1.1 CTO fix #2 — bootstrap ownership: never claim/overwrite a pre-existing extension; teardown
never removes another module's extension. Collision proof uses a FOREIGN "ai.openai".
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.integrations import registry as reg  # noqa: E402
from libs.integrations.base import Adapter  # noqa: E402
from libs.ai_gateway import bootstrap as bs  # noqa: E402

ENABLED = {"AI_GATEWAY_ENABLED": "1"}
OTHER_FOUR = {"ai.anthropic", "ai.gemini", "ai.deepseek", "ai.dashscope"}


class _ForeignOpenAI(Adapter):
    """Simulates a DIFFERENT module having registered the name "ai.openai" first."""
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


class TestBootstrapCollision(_CleanRegistry):
    def test_foreign_ai_openai_not_overwritten_or_claimed(self):
        reg.register("ai.openai", _ForeignOpenAI)  # another module owns this name first

        newly = bs.bootstrap_ai_gateway(ENABLED)

        # The Gateway registers its OTHER four adapters, but NOT ai.openai (collision → skipped).
        self.assertEqual(set(newly), OTHER_FOUR)
        self.assertNotIn("ai.openai", newly)

        # Ownership: ai.openai must NOT be recorded as ours (we did not register it).
        self.assertNotIn("ai.openai", bs.registered_names())
        self.assertEqual(set(bs.registered_names()), OTHER_FOUR)

        # The foreign class must remain the registered one — never overwritten by the Gateway's class.
        self.assertIs(reg.registered_extensions()["ai.openai"], _ForeignOpenAI)

    def test_teardown_leaves_foreign_ai_openai_intact(self):
        reg.register("ai.openai", _ForeignOpenAI)
        bs.bootstrap_ai_gateway(ENABLED)

        removed = bs.teardown_ai_gateway()
        self.assertEqual(set(removed), OTHER_FOUR)          # only our own four are torn down
        self.assertIn("ai.openai", reg.registered_extensions())             # foreign survives
        self.assertIs(reg.registered_extensions()["ai.openai"], _ForeignOpenAI)
        for n in OTHER_FOUR:
            self.assertNotIn(n, reg.registered_extensions())

    def test_explicit_teardown_cannot_remove_unowned_name(self):
        reg.register("ai.openai", _ForeignOpenAI)
        bs.bootstrap_ai_gateway(ENABLED)
        # Even if a caller explicitly asks to tear down the foreign name, ownership guard refuses.
        removed = bs.teardown_ai_gateway(["ai.openai"])
        self.assertEqual(removed, [])
        self.assertIn("ai.openai", reg.registered_extensions())
        self.assertIs(reg.registered_extensions()["ai.openai"], _ForeignOpenAI)

    def test_idempotent_second_bootstrap_with_collision(self):
        reg.register("ai.openai", _ForeignOpenAI)
        bs.bootstrap_ai_gateway(ENABLED)
        second = bs.bootstrap_ai_gateway(ENABLED)   # nothing new; still never claims ai.openai
        self.assertEqual(second, [])
        self.assertNotIn("ai.openai", bs.registered_names())
        self.assertIs(reg.registered_extensions()["ai.openai"], _ForeignOpenAI)


if __name__ == "__main__":
    unittest.main()
