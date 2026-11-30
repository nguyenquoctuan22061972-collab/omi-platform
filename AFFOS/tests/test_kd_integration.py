"""QA — AFF-KD-001 integration seam: additive, flag-gated, repo registry untouched (Phase 4)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO = os.path.abspath(os.path.join(ROOT, ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, REPO)

from kalodata import integration                 # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
