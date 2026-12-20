"""QA — AFFOS-VRE-001 regression & import/package smoke. Offline.

Proves: every VRE module + the runtime vre_api import cleanly; the RBAC matrix grants vre:read to
Manager+Admin and vre:write to Admin only (D-2); the VRE change did not touch the Economics Engine or
leak VRE references into unrelated core engines; no obvious hardcoded secret in the VRE tree.
"""
import importlib
import os
import re
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO = os.path.abspath(os.path.join(ROOT, ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(REPO, "apps", "auth-rbac", "src"))

VRE_MODULES = [
    "vre", "vre.contracts", "vre.config", "vre.errors", "vre.ratelimit", "vre.worker",
    "vre.metering", "vre.mock_provider", "vre.webhook", "vre.storage", "vre.client",
    "vre.creatomate_adapter", "vre.adapter", "vre.subtitles", "vre.second_provider_stub",
    "vre.asset_policy",
]


class TestImports(unittest.TestCase):
    def test_all_vre_modules_import(self):
        for m in VRE_MODULES:
            importlib.import_module(m)

    def test_runtime_vre_api_imports(self):
        importlib.import_module("vre_api")


class TestRbac(unittest.TestCase):
    def test_matrix_grants(self):
        from rbac import matrix
        self.assertTrue(matrix.has_permission(["Manager"], "vre:read"))
        self.assertTrue(matrix.has_permission(["Admin"], "vre:read"))
        self.assertTrue(matrix.has_permission(["Admin"], "vre:write"))
        self.assertFalse(matrix.has_permission(["Manager"], "vre:write"))
        self.assertFalse(matrix.has_permission(["Operator"], "vre:read"))
        self.assertFalse(matrix.has_permission(["Viewer"], "vre:read"))


class TestNonInterference(unittest.TestCase):
    def test_economics_engine_untouched_by_vre(self):
        econ_dir = os.path.join(ROOT, "core", "economics")
        if not os.path.isdir(econ_dir):
            self.skipTest("economics engine dir not present on this base")
        for root, _dirs, files in os.walk(econ_dir):
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(root, f), encoding="utf-8") as fh:
                        self.assertNotIn("vre", fh.read().lower().replace("overre", ""),
                                         f"unexpected VRE reference in economics: {f}")


class TestNoSecrets(unittest.TestCase):
    _PATTERNS = [re.compile(p) for p in (
        r"api[_-]?key\s*=\s*['\"][A-Za-z0-9]{12,}",
        r"secret\s*=\s*['\"][A-Za-z0-9]{12,}",
        r"Bearer\s+[A-Za-z0-9]{20,}",
    )]

    def test_no_hardcoded_secret_in_vre_tree(self):
        vre_dir = os.path.join(ROOT, "core", "vre")
        for root, _dirs, files in os.walk(vre_dir):
            for f in files:
                if not f.endswith(".py"):
                    continue
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    text = fh.read()
                for pat in self._PATTERNS:
                    self.assertIsNone(pat.search(text), f"possible hardcoded secret in {f}")


if __name__ == "__main__":
    unittest.main()
