"""AIG-P3 — provider compatibility conformance (offline/mock). Every verification dimension must pass for
all five providers. No network, no real credential, no spend. Prints the conformance matrix to the log.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.tests._harness import (fixtures, run_conformance, format_matrix,  # noqa: E402
                                           DIMENSIONS)

FIVE = {"openai", "anthropic", "google_gemini", "deepseek", "dashscope"}


class TestProviderConformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = fixtures()
        cls.reports = {p: run_conformance(f) for p, f in cls.fx.items()}

    def test_all_five_providers_present(self):
        self.assertEqual(set(self.fx), FIVE)

    def test_every_dimension_passes_for_every_provider(self):
        failures = []
        for prov, rep in self.reports.items():
            for dim in DIMENSIONS:
                if not rep[dim]["pass"]:
                    failures.append(f"{prov}.{dim}: {rep[dim]['detail']}")
        self.assertEqual(failures, [], "conformance failures:\n" + "\n".join(failures))

    def test_matrix_printed(self):
        # Emit the full matrix into the test log (visible with -v / on failure).
        print(format_matrix(self.reports))
        for prov in FIVE:
            self.assertTrue(all(self.reports[prov][d]["pass"] for d in DIMENSIONS), prov)


class TestConformanceDetailsSpotCheck(unittest.TestCase):
    """A few explicit spot-checks so a regression names the exact broken dimension."""
    def setUp(self):
        self.reports = {p: run_conformance(f) for p, f in fixtures().items()}

    def test_error_mapping_detail_lists_all_statuses(self):
        d = self.reports["openai"]["error_mapping"]["detail"]
        for token in ("401->AuthError", "429->RateLimitError", "408->TimeoutError_",
                      "500->TransientError", "400->ValidationError"):
            self.assertIn(token, d)

    def test_anthropic_system_split_and_version(self):
        self.assertTrue(self.reports["anthropic"]["serialization"]["pass"])
        self.assertTrue(self.reports["anthropic"]["auth_header"]["pass"])

    def test_usage_parsing_normalized_for_chat_and_anthropic(self):
        self.assertTrue(self.reports["openai"]["usage_parsing"]["pass"])
        self.assertTrue(self.reports["anthropic"]["usage_parsing"]["pass"])


if __name__ == "__main__":
    unittest.main()
