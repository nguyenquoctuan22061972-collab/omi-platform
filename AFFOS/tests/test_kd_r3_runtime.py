"""QA — AFF-KD-001 R3-01: Kalodata is reachable through the ACTUAL runtime initialization path.

Exercises the real entrypoints `libs.integrations.activation.activation_report` and
`libs.integrations.registry.get_adapter` — NOT the kalodata helper `integration.resolve`. Proves the
module is unavailable with the flag off (built-in report byte-for-byte unchanged), becomes reachable
when KALODATA_ENABLED=1 via the real init hook, and never mutates the built-in global registry.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO = os.path.abspath(os.path.join(ROOT, ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, REPO)

from libs.integrations import activation as act          # noqa: E402  (the REAL runtime entrypoint)
from libs.integrations import registry as reg            # noqa: E402  (the REAL resolver)
from kalodata import integration as kd                   # noqa: E402

ENABLED = {"KALODATA_ENABLED": "1"}


class TestRealRuntimeInit(unittest.TestCase):
    def setUp(self):
        kd.deactivate()                                   # isolate: start with the extension hook empty
        self.builtin = dict(reg.ADAPTERS)
        self.builtin_names = list(reg.ADAPTERS)
        self.addCleanup(kd.deactivate)

    def test_flag_off_report_unchanged_and_no_kalodata(self):
        report = act.activation_report({})                # real runtime report, flag OFF
        names = [r["adapter"] for r in report]
        self.assertNotIn("kalodata", names)
        self.assertEqual(names, self.builtin_names)       # built-in order byte-for-byte unchanged
        self.assertEqual(reg.registered_extensions(), {})  # nothing registered when off

    def test_flag_on_report_includes_enabled_kalodata(self):
        report = act.activation_report(ENABLED)           # real runtime init + report
        entry = {r["adapter"]: r for r in report}
        self.assertIn("kalodata", entry)                  # appeared via the REAL path, not a helper
        self.assertTrue(entry["kalodata"]["enabled"])
        self.assertEqual(entry["kalodata"]["mode"], "dry-run")  # still dry-run (no live call)
        for n in self.builtin_names:                      # existing providers still present
            self.assertIn(n, entry)

    def test_real_get_adapter_resolves_after_init(self):
        act.activation_report(ENABLED)                    # runtime init registers the extension
        a = reg.get_adapter("kalodata", {})               # the REAL resolver (not integration.resolve)
        from kalodata.adapter import KalodataAdapter
        self.assertIsInstance(a, KalodataAdapter)
        self.assertEqual(a.health()["mode"], "dry-run/mock")

    def test_builtin_global_never_mutated(self):
        act.activation_report(ENABLED)
        self.assertNotIn("kalodata", reg.ADAPTERS)        # built-in global untouched
        self.assertEqual(reg.ADAPTERS, self.builtin)

    def test_bootstrap_is_failsafe_noop_when_off(self):
        self.assertEqual(act.bootstrap_extensions({}), [])
        self.assertEqual(act.bootstrap_extensions({"KALODATA_ENABLED": "0"}), [])
        with self.assertRaises(KeyError):
            reg.get_adapter("kalodata", {})               # stays unavailable

    def test_bootstrap_activates_when_enabled(self):
        self.assertEqual(act.bootstrap_extensions(ENABLED), ["kalodata"])
        self.assertIn("kalodata", reg.list_adapters())

    def test_deactivate_restores_runtime_state(self):
        act.activation_report(ENABLED)
        kd.deactivate()
        self.assertEqual(set(reg.list_adapters()), set(self.builtin_names))
        with self.assertRaises(KeyError):
            reg.get_adapter("kalodata", {})


if __name__ == "__main__":
    unittest.main()
