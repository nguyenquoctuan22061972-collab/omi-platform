"""AIG-P1 acceptance — CostGuard & Kalodata not changed by the Gateway (#11).

Repository proof of "not changed" is the git diff (only new files under libs/ai_gateway/ — see the Build
report). Here we assert, in-process:
  * importing the Gateway does not require or import CostGuard or the Kalodata package;
  * no Gateway source file imports cost_guard or kalodata;
  * CostGuard still behaves exactly as before (functional smoke).
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

_PKG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_FORBIDDEN = [r"(?m)^\s*(from|import)\s+[\w.]*kalodata",
              r"(?m)^\s*(from|import)\s+AFFOS\b",
              r"(?m)^\s*(from|import)\s+[\w.]*cost_guard"]


def _gateway_py_files():
    tests_dir = os.path.abspath(os.path.join(_PKG_DIR, "tests"))
    for root, dirs, files in os.walk(_PKG_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        if os.path.abspath(root) == tests_dir:
            continue
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(root, f)


class TestIsolation(unittest.TestCase):
    def test_gateway_source_imports_nothing_forbidden(self):
        offenders = []
        for path in _gateway_py_files():
            with open(path, "r", encoding="utf-8") as fh:
                src = fh.read()
            for pat in _FORBIDDEN:
                if re.search(pat, src):
                    offenders.append((os.path.basename(path), pat))
        self.assertEqual(offenders, [], f"forbidden dependency import in Gateway: {offenders}")

    def test_importing_gateway_does_not_pull_kalodata(self):
        # Fresh subprocess: import only the Gateway, assert Kalodata package is not loaded as a side effect.
        import subprocess
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        code = (
            "import sys;"
            "import libs.ai_gateway;"
            "import libs.ai_gateway.bootstrap;"
            "import libs.ai_gateway.router;"
            "bad=[m for m in sys.modules if 'kalodata' in m];"
            "print('BAD' if bad else 'OK')"
        )
        env = {**os.environ, "PYTHONPATH": repo_root}
        out = subprocess.run([sys.executable, "-c", code], cwd=repo_root,
                             capture_output=True, text=True, env=env)
        self.assertIn("OK", out.stdout, msg=f"stdout={out.stdout!r} stderr={out.stderr!r}")

    def test_costguard_still_behaves(self):
        from orchestrator.runtime.cost_guard import CostGuard
        g = CostGuard(budget=10.0, cost_table={"ai.call": 4.0}, default_cost=1.0)
        self.assertTrue(g.charge("ai.call")["ok"])          # 4 spent
        self.assertTrue(g.charge("ai.call")["ok"])          # 8 spent
        blocked = g.charge("ai.call")                       # would be 12 > 10 → blocked
        self.assertTrue(blocked["blocked"])
        self.assertFalse(blocked["ok"])
        self.assertAlmostEqual(g.snapshot()["spent"], 8.0)  # blocked call did not spend


if __name__ == "__main__":
    unittest.main()
