"""QA — AFF-KD-001 integration seam: additive, flag-gated, repo registry untouched (Phase 4)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO = os.path.abspath(os.path.join(ROOT, ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, REPO)

from kalodata import contracts, integration       # noqa: E402
from kalodata.adapter import KalodataAdapter      # noqa: E402


class TestIntegration(unittest.TestCase):
    def test_disabled_by_default_is_noop(self):
        base = {"telegram": object}
        out = integration.register(dict(base), env={})
        self.assertNotIn("kalodata", out)
        self.assertEqual(integration.registered_names(env={}), [])

    def test_enabled_registers_additively(self):
        base = {"telegram": object}
        out = integration.register(base, env={"KALODATA_ENABLED": "1"})
        self.assertIn("kalodata", out)
        self.assertIs(out["kalodata"], KalodataAdapter)
        self.assertIn("telegram", out)                 # existing entries preserved
        self.assertEqual(integration.registered_names(env={"KALODATA_ENABLED": "1"}), ["kalodata"])

    def test_repo_registry_is_not_modified_at_import(self):
        # The committed repo registry must NOT contain kalodata (we never edited it).
        from libs.integrations.registry import ADAPTERS
        self.assertNotIn("kalodata", ADAPTERS)

    def test_build_adapter_defaults_to_mock(self):
        a = integration.build_adapter(env={})
        self.assertEqual(a.health()["mode"], "dry-run/mock")


class TestRuntimeRegistryPath(unittest.TestCase):
    """KD-REV-01: the supported runtime path over the real libs.integrations.registry (copy only)."""

    def test_runtime_registry_preserves_existing_entries(self):
        from libs.integrations.registry import ADAPTERS
        reg = integration.runtime_registry(env={})
        for name in ADAPTERS:                      # every existing provider is preserved
            self.assertIn(name, reg)
        self.assertNotIn("kalodata", reg)          # disabled by default

    def test_runtime_registry_adds_kalodata_when_enabled(self):
        reg = integration.runtime_registry(env={"KALODATA_ENABLED": "1"})
        self.assertIn("kalodata", reg)

    def test_global_registry_never_mutated(self):
        import libs.integrations.registry as mod
        before = dict(mod.ADAPTERS)
        integration.runtime_registry(env={"KALODATA_ENABLED": "1"})   # build augmented copy
        integration.resolve("kalodata", env={"KALODATA_ENABLED": "1"})
        self.assertEqual(mod.ADAPTERS, before)     # untouched
        self.assertNotIn("kalodata", mod.ADAPTERS)

    def test_resolve_existing_provider_unchanged(self):
        # An existing provider still resolves by name through the same convention.
        a = integration.resolve("telegram", env={})
        self.assertEqual(getattr(a, "name", None), "telegram")

    def test_resolve_kalodata_returns_working_mock_adapter(self):
        a = integration.resolve("kalodata", env={"KALODATA_ENABLED": "1"})
        from kalodata.adapter import KalodataAdapter
        self.assertIsInstance(a, KalodataAdapter)
        r = a.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING, page_size=2))
        self.assertTrue(r.is_mock)                 # dry-run-safe by default
        self.assertEqual(len(r.rows), 2)

    def test_resolve_kalodata_absent_when_disabled(self):
        with self.assertRaises(KeyError):
            integration.resolve("kalodata", env={})


class TestRealRuntimePathE2E(unittest.TestCase):
    """KD-R2-01: Kalodata reachable through the ACTUAL registry.get_adapter path (not the helper)."""

    def setUp(self):
        import libs.integrations.registry as reg
        self.reg = reg
        self.before = dict(reg.ADAPTERS)
        self.addCleanup(integration.deactivate)        # always restore extension hook

    def test_disabled_by_default_not_in_real_registry(self):
        integration.deactivate()
        with self.assertRaises(KeyError):
            self.reg.get_adapter("kalodata", env={})   # the real runtime resolver

    def test_activate_makes_it_reachable_via_get_adapter(self):
        self.assertFalse(integration.activate(env={}))          # flag OFF -> no-op
        with self.assertRaises(KeyError):
            self.reg.get_adapter("kalodata", env={})

        self.assertTrue(integration.activate(env={"KALODATA_ENABLED": "1"}))
        a = self.reg.get_adapter("kalodata", env={})            # resolved through the real registry
        from kalodata.adapter import KalodataAdapter
        self.assertIsInstance(a, KalodataAdapter)
        # and the existing activation layer can see it in list_adapters
        self.assertIn("kalodata", self.reg.list_adapters())

    def test_global_adapters_never_mutated(self):
        integration.activate(env={"KALODATA_ENABLED": "1"})
        self.assertNotIn("kalodata", self.reg.ADAPTERS)         # built-in global untouched
        self.assertEqual(self.reg.ADAPTERS, self.before)

    def test_deactivate_restores_registry(self):
        integration.activate(env={"KALODATA_ENABLED": "1"})
        integration.deactivate()
        self.assertEqual(set(self.reg.list_adapters()), set(self.before))
        with self.assertRaises(KeyError):
            self.reg.get_adapter("kalodata", env={})

    def test_cannot_shadow_builtin(self):
        with self.assertRaises(KeyError):
            self.reg.register("telegram", object)


if __name__ == "__main__":
    unittest.main()
