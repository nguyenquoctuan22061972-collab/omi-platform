"""AIG Option A-min — registry extension-point conformance (AFF-AIG-001).

Proves the four added symbols behave per the finalized A-min contract and that the Gateway's
ownership-safe teardown holds, including under concurrent bootstrap/teardown. Offline, no network.
"""
from __future__ import annotations

import threading
import unittest

from libs.integrations import registry as reg
from libs.integrations.base import Adapter
from libs.ai_gateway import bootstrap as bs
from libs.ai_gateway.adapters.base import GATEWAY_ADAPTERS


class _Ext(Adapter):
    name = "ext.one"
    def __init__(self, env=None): self.env = env or {}
    def capabilities(self): return {}
    def is_configured(self): return False


class _Ext2(Adapter):
    name = "ext.one"
    def __init__(self, env=None): self.env = env or {}
    def capabilities(self): return {}
    def is_configured(self): return False


class AminRegistryTest(unittest.TestCase):
    def setUp(self):
        self._before = reg.registered_extensions()
        bs._REGISTERED.clear()

    def tearDown(self):
        for n in list(reg.registered_extensions()):
            if n not in self._before:
                reg.unregister(n)
        bs._REGISTERED.clear()
        self.assertEqual(reg.registered_extensions(), self._before)

    # 1 — extension map empty by default; built-ins untouched
    def test_extensions_empty_by_default(self):
        self.assertEqual(reg.registered_extensions(), {})
        self.assertEqual(set(reg.list_adapters()),
                         {"telegram", "gmail_smtp", "zalo_oa", "facebook_messenger", "openai", "vertex_ai"})

    # 2 — duplicate extension registration is last-wins
    def test_duplicate_registration_last_wins(self):
        reg.register("ext.one", _Ext)
        self.assertIs(reg.registered_extensions()["ext.one"], _Ext)
        reg.register("ext.one", _Ext2)                      # duplicate name, different class
        self.assertIs(reg.registered_extensions()["ext.one"], _Ext2)   # overwrite

    # 3 — collision with a built-in is refused; built-in intact
    def test_collision_with_builtin_refused(self):
        with self.assertRaises(KeyError):
            reg.register("telegram", _Ext)
        self.assertNotIn("telegram", reg.registered_extensions())
        self.assertIn("telegram", reg.list_adapters())

    # 4 — A-min scope: a registered extension is NOT resolvable via get_adapter()
    def test_amin_get_adapter_does_not_route_extensions(self):
        reg.register("ext.one", _Ext)
        with self.assertRaises(KeyError):
            reg.get_adapter("ext.one", {})                  # A-min: get_adapter only knows built-ins
        self.assertIn("ext.one", reg.registered_extensions())  # ...but it IS in the extension map

    # 5 — identity-ownership teardown: foreign replacement left intact, stale claim dropped
    def test_ownership_safe_teardown(self):
        class _Foreign(Adapter):
            name = "ai.openai"
            def __init__(self, env=None): self.env = env or {}
            def capabilities(self): return {}
            def is_configured(self): return False
        enabled = {bs.GATEWAY_FLAG: "1"}
        newly = bs.bootstrap_ai_gateway(enabled)
        self.assertEqual(set(newly), set(GATEWAY_ADAPTERS))     # all ai.* registered
        reg.register("ai.openai", _Foreign)                    # foreign replaces one slot (last-wins)
        removed = bs.teardown_ai_gateway()
        self.assertNotIn("ai.openai", removed)                 # foreign NOT removed by us
        self.assertIs(reg.registered_extensions()["ai.openai"], _Foreign)  # foreign intact
        for n in GATEWAY_ADAPTERS:
            if n != "ai.openai":
                self.assertNotIn(n, reg.registered_extensions())  # our own slots removed
        reg.unregister("ai.openai")                            # cleanup foreign

    # 6 — concurrent bootstrap then concurrent teardown ends clean, no exception
    def test_concurrent_bootstrap_teardown(self):
        enabled = {bs.GATEWAY_FLAG: "1"}
        errs = []
        def boot():
            try: bs.bootstrap_ai_gateway(enabled)
            except Exception as e: errs.append(e)
        def tear():
            try: bs.teardown_ai_gateway()
            except Exception as e: errs.append(e)
        ts = [threading.Thread(target=boot) for _ in range(8)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(errs, [])
        for n in GATEWAY_ADAPTERS:                              # all present after concurrent boot
            self.assertIn(n, reg.registered_extensions())
        ts = [threading.Thread(target=tear) for _ in range(8)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(errs, [])
        for n in GATEWAY_ADAPTERS:                              # all removed after concurrent teardown
            self.assertNotIn(n, reg.registered_extensions())


if __name__ == "__main__":
    unittest.main()
