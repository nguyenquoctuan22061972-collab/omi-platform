"""AIG-P1 acceptance — flags-off (#4), no key for inert init (#5), teardown-only-own (#8),
built-ins unchanged (#9), pre-existing extension preserved (#10)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.integrations import registry as reg  # noqa: E402
from libs.integrations.base import Adapter  # noqa: E402
from libs.ai_gateway import bootstrap as bs  # noqa: E402

ENABLED = {"AI_GATEWAY_ENABLED": "1"}
AI_NAMES = {"ai.openai", "ai.anthropic", "ai.gemini", "ai.deepseek", "ai.dashscope"}


class _CleanRegistry(unittest.TestCase):
    """Snapshot and fully restore registry extension state around each test."""
    def setUp(self):
        self._ext_before = reg.registered_extensions()
        self._builtins_before = sorted(reg.ADAPTERS)
        self.addCleanup(self._restore)

    def _restore(self):
        for name in list(reg.registered_extensions()):
            if name not in self._ext_before:
                reg.unregister(name)
        # Clear bootstrap's recorded list so it can't leak across tests.
        bs._REGISTERED.clear()  # test-only cleanup
        self.assertEqual(reg.registered_extensions(), self._ext_before)
        self.assertEqual(sorted(reg.ADAPTERS), self._builtins_before)


class TestBootstrapFlagsOff(_CleanRegistry):
    def test_flags_off_registers_nothing(self):  # acceptance #4
        self.assertEqual(bs.bootstrap_ai_gateway({}), [])
        self.assertEqual(bs.bootstrap_ai_gateway({"AI_GATEWAY_ENABLED": "0"}), [])
        self.assertEqual(reg.registered_extensions(), self._ext_before)
        # list_adapters() output is unchanged when flag is off.
        self.assertEqual(reg.list_adapters(), sorted(set(reg.ADAPTERS) | set(self._ext_before)))

    def test_no_api_key_needed_for_inert_init(self):  # acceptance #5
        # Empty env: bootstrap no-op; adapters still construct with empty env and report not-configured.
        self.assertEqual(bs.bootstrap_ai_gateway({}), [])
        from libs.ai_gateway.adapters.base import OpenAIGatewayAdapter
        a = OpenAIGatewayAdapter({})  # no keys
        self.assertFalse(a.is_configured())
        self.assertEqual(a.health()["mode"], "dry-run")


class TestBootstrapFlagsOn(_CleanRegistry):
    def test_registers_ai_namespace_and_records_names(self):
        newly = bs.bootstrap_ai_gateway(ENABLED)
        self.assertEqual(set(newly), AI_NAMES)
        self.assertEqual(set(bs.registered_names()), AI_NAMES)
        for n in AI_NAMES:
            self.assertIn(n, reg.registered_extensions())
            self.assertNotIn(n, reg.ADAPTERS)  # never a built-in

    def test_idempotent(self):
        bs.bootstrap_ai_gateway(ENABLED)
        second = bs.bootstrap_ai_gateway(ENABLED)  # already present → registers nothing new
        self.assertEqual(second, [])
        self.assertEqual(set(bs.registered_names()), AI_NAMES)

    def test_builtins_unchanged(self):  # acceptance #9
        before = dict(reg.ADAPTERS)
        bs.bootstrap_ai_gateway(ENABLED)
        self.assertEqual(reg.ADAPTERS, before)

    def test_teardown_removes_only_own(self):  # acceptance #8
        bs.bootstrap_ai_gateway(ENABLED)
        removed = bs.teardown_ai_gateway()
        self.assertEqual(set(removed), AI_NAMES)
        for n in AI_NAMES:
            self.assertNotIn(n, reg.registered_extensions())

    def test_no_wildcard_support_evidence(self):  # acceptance #8 (wildcard disproven)
        # registry.unregister is literal-only: unregistering "ai.*" must NOT remove the real ai.* names.
        bs.bootstrap_ai_gateway(ENABLED)
        reg.unregister("ai.*")  # literal key; no-op
        for n in AI_NAMES:
            self.assertIn(n, reg.registered_extensions())
        bs.teardown_ai_gateway()  # proper per-name teardown

    def test_preexisting_extension_preserved(self):  # acceptance #10
        class DummyExt(Adapter):
            name = "ext.dummy"
            required_env = []
        reg.register("ext.dummy", DummyExt)  # a non-Gateway extension registered first
        try:
            bs.bootstrap_ai_gateway(ENABLED)
            self.assertIn("ext.dummy", reg.registered_extensions())  # survives Gateway bootstrap
            bs.teardown_ai_gateway()                                 # Gateway teardown...
            self.assertIn("ext.dummy", reg.registered_extensions())  # ...leaves the other extension intact
        finally:
            reg.unregister("ext.dummy")


if __name__ == "__main__":
    unittest.main()
