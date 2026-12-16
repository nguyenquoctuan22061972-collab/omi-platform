"""AIG-P3 — provider compatibility conformance (offline/mock). Every verification dimension must pass for
all five providers. No network, no real credential, no spend. Prints the conformance matrix to the log.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.tests._harness import (fixtures, run_conformance, format_matrix,  # noqa: E402
                                           DIMENSIONS)
from libs.ai_gateway.provider_spec import spec_for, DIALECT_CHAT, DIALECT_ANTHROPIC  # noqa: E402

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


class TestFixturesAreProviderDistinct(unittest.TestCase):
    """Prove fixtures are NOT identical stubs — each carries its own endpoint, dialect, model id and auth
    scheme — so a conformance PASS is per-provider evidence. NOTE (P3.2 finding #1): distinctness is about
    endpoint/dialect/model/auth/payload, NOT error-envelope *schema* — the four OpenAI-compatible providers
    deliberately SHARE one envelope schema; see TestErrorEnvelopeSchemaFamilies."""

    def setUp(self):
        self.fx = fixtures()

    def test_endpoints_all_distinct_and_match_spec(self):
        urls = {p: f.expected_url for p, f in self.fx.items()}
        self.assertEqual(len(set(urls.values())), 5, f"endpoints not distinct: {urls}")
        for p, f in self.fx.items():
            self.assertEqual(f.expected_url, spec_for(p).endpoint(f.env))

    def test_model_ids_all_distinct(self):
        models = [f.request.model for f in self.fx.values()]
        self.assertEqual(len(set(models)), 5, f"model ids not distinct: {models}")

    def test_auth_scheme_isolation_per_dialect(self):
        # Chat providers authenticate with Bearer and MUST NOT carry x-api-key; anthropic the reverse.
        for p in ("openai", "deepseek", "dashscope", "google_gemini"):
            self.assertEqual(self.fx[p].auth_header, "Authorization")
            self.assertEqual(self.fx[p].forbidden_header, "x-api-key")
            self.assertEqual(spec_for(p).dialect, DIALECT_CHAT)
        self.assertEqual(self.fx["anthropic"].auth_header, "x-api-key")
        self.assertEqual(self.fx["anthropic"].forbidden_header, "Authorization")
        self.assertEqual(spec_for("anthropic").dialect, DIALECT_ANTHROPIC)

    def test_dashscope_fixture_uses_compatible_mode_endpoint(self):
        self.assertIn("/compatible-mode/v1/chat/completions", self.fx["dashscope"].expected_url)


class TestErrorEnvelopeSchemaFamilies(unittest.TestCase):
    """P3.2 finding #1 — accuracy: there are exactly TWO error-envelope SCHEMAS, not five. The four
    OpenAI-compatible providers share one schema ({"error": {"message": ...}}); only Anthropic's schema
    differs ({"type": "error", "error": {...}}). Per-provider fixtures differ in PAYLOAD content only —
    distinct payloads are not distinct schemas and do not imply protocol parity."""

    def setUp(self):
        self.fx = fixtures()

    def test_openai_compatible_providers_share_one_envelope_schema(self):
        for p in ("openai", "deepseek", "dashscope", "google_gemini"):
            for status in (401, 403, 429, 408, 500, 400):
                body = self.fx[p].error_bodies[status]
                self.assertNotIn("type", body, f"{p} {status} must use the shared OpenAI envelope")
                self.assertIsInstance(body.get("error"), dict, f"{p} {status} error dict")
                self.assertIn("message", body["error"], f"{p} {status} error.message")

    def test_anthropic_schema_is_the_only_different_one(self):
        for status in (401, 403, 429, 408, 500, 400):
            body = self.fx["anthropic"].error_bodies[status]
            self.assertEqual(body.get("type"), "error")           # native wrapper
            self.assertIsInstance(body.get("error"), dict)
            self.assertIn("message", body["error"])

    def test_payloads_differ_in_content_not_schema(self):
        # Content realism: the shared-schema providers carry different 401 messages/codes...
        msgs = {p: self.fx[p].error_bodies[401]["error"]["message"]
                for p in ("openai", "deepseek", "dashscope", "google_gemini")}
        self.assertEqual(len(set(msgs.values())), 4, f"401 payloads should differ in content: {msgs}")
        # ...but that is payload content, not a schema difference (asserted above). DashScope's
        # region/key-mismatch signal is a payload detail, not a distinct envelope.
        self.assertIn("invalid_api_key", str(self.fx["dashscope"].error_bodies[401]))


if __name__ == "__main__":
    unittest.main()
