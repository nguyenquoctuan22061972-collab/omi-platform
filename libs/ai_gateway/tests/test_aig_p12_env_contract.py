"""AIG-P1.2 CTO fix #1 — unified env contract: availability == is_configured for ALL FIVE providers,
model is request-level (API key present but model env missing must NOT block configuration).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.router import GatewayRouter  # noqa: E402
from libs.ai_gateway import provider_env  # noqa: E402
from libs.ai_gateway.adapters.base import (  # noqa: E402
    OpenAIGatewayAdapter, AnthropicGatewayAdapter, GeminiGatewayAdapter,
    DeepSeekGatewayAdapter, DashScopeGatewayAdapter,
)

# canonical -> (adapter class, credential-only env, the optional model env var)
PROVIDERS = {
    "openai": (OpenAIGatewayAdapter, {"OPENAI_API_KEY": "k"}, "OPENAI_MODEL"),
    "anthropic": (AnthropicGatewayAdapter, {"ANTHROPIC_API_KEY": "k"}, "ANTHROPIC_MODEL"),
    "google_gemini": (GeminiGatewayAdapter, {"GEMINI_API_KEY": "k"}, "GEMINI_MODEL"),
    "deepseek": (DeepSeekGatewayAdapter, {"DEEPSEEK_API_KEY": "k"}, "DEEPSEEK_MODEL"),
    "dashscope": (DashScopeGatewayAdapter, {"DASHSCOPE_API_KEY": "k"}, "DASHSCOPE_MODEL"),
}


class TestUnifiedEnvContract(unittest.TestCase):
    def test_availability_equals_is_configured_credentials_only(self):
        # The decisive case: credentials present, NO model env. Both available AND configured for all five.
        for canonical, (cls, cred_env, model_env) in PROVIDERS.items():
            gr = GatewayRouter(env=cred_env)
            ad = cls(cred_env)
            self.assertTrue(gr.available(canonical), f"{canonical}: should be available on creds")
            self.assertTrue(ad.is_configured(), f"{canonical}: should be configured on creds (model is request-level)")
            self.assertEqual(gr.available(canonical), ad.is_configured(),
                             f"{canonical}: availability != is_configured")
            # model env missing → default_model is None, but that does NOT change configured.
            self.assertIsNone(ad.default_model(), f"{canonical}: no model env set → no default model")
            self.assertEqual(ad.health()["model_scope"], "request-level")

    def test_missing_credentials_both_false(self):
        for canonical, (cls, _cred, _model) in PROVIDERS.items():
            gr = GatewayRouter(env={})
            ad = cls({})
            self.assertFalse(gr.available(canonical), f"{canonical}: no creds → not available")
            self.assertFalse(ad.is_configured(), f"{canonical}: no creds → not configured")
            self.assertEqual(gr.available(canonical), ad.is_configured())
            self.assertTrue(ad.health()["missing_env"], f"{canonical}: missing_env should be non-empty")

    def test_default_model_set_when_model_env_present(self):
        for canonical, (cls, cred_env, model_env) in PROVIDERS.items():
            env = {**cred_env, model_env: "some-model-id"}
            ad = cls(env)
            self.assertTrue(ad.is_configured())            # still configured (unchanged by model)
            self.assertEqual(ad.default_model(), "some-model-id")
            self.assertEqual(ad.health()["default_model"], "some-model-id")

    def test_model_env_alone_without_credentials_is_not_configured(self):
        # Only the model env, no API key → NOT available/configured (model is not a credential).
        for canonical, (cls, _cred, model_env) in PROVIDERS.items():
            env = {model_env: "some-model-id"}
            gr = GatewayRouter(env=env)
            ad = cls(env)
            self.assertFalse(gr.available(canonical), f"{canonical}: model-only is not availability")
            self.assertFalse(ad.is_configured(), f"{canonical}: model-only is not configuration")

    def test_gemini_vertex_path_configured_without_studio_key_or_model(self):
        # Vertex ADC trio only (no GEMINI_API_KEY, no GEMINI_MODEL) → available & configured.
        env = {"GCP_PROJECT": "p", "GCP_LOCATION": "l", "VERTEX_MODEL": "deployed-model"}
        gr = GatewayRouter(env=env)
        ad = GeminiGatewayAdapter(env)
        self.assertTrue(gr.available("google_gemini"))
        self.assertTrue(ad.is_configured())
        self.assertEqual(ad.auth_mode(), "vertex_adc")
        self.assertEqual(gr.available("google_gemini"), ad.is_configured())

    def test_contract_lists_all_five_and_no_model_in_credentials(self):
        self.assertEqual(set(provider_env.CANONICAL_ENV),
                         {"openai", "anthropic", "google_gemini", "deepseek", "dashscope"})
        # No per-request *_MODEL default appears in any credential key-set (except Vertex's deployment id).
        flat = [k for alts in provider_env.CANONICAL_ENV.values() for ks in alts for k in ks]
        for model_env in ("OPENAI_MODEL", "ANTHROPIC_MODEL", "GEMINI_MODEL",
                          "DEEPSEEK_MODEL", "DASHSCOPE_MODEL"):
            self.assertNotIn(model_env, flat, f"{model_env} must not gate availability")
        self.assertIn("VERTEX_MODEL", flat)   # documented exception: Vertex deployment identifier


if __name__ == "__main__":
    unittest.main()
