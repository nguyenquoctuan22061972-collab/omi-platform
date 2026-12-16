"""AIG-P2 — request serialization: dialect body shape, auth headers, and honest refusal of unsupported
features. Offline/pure; no transport, no network, no real credential."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.contract import AIRequest, ToolSpec  # noqa: E402
from libs.ai_gateway.errors import ConfigError  # noqa: E402
from libs.ai_gateway.provider_spec import spec_for  # noqa: E402
from libs.ai_gateway.serialization import serialize, redact_headers  # noqa: E402

MSGS = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]


def _req(provider, **kw):
    kw.setdefault("messages", MSGS)
    return AIRequest(provider=provider, model=kw.pop("model", "m"), **kw)


class TestChatSerialization(unittest.TestCase):
    def test_openai_chat_shape_and_bearer(self):
        d = serialize(_req("openai", max_output_tokens=64, temperature=0.3, stop=["\n"]),
                      spec_for("openai"), {"OPENAI_API_KEY": "sk-test"})
        self.assertEqual(d.method, "POST")
        self.assertTrue(d.url.endswith("/chat/completions"))
        self.assertEqual(d.headers["Authorization"], "Bearer sk-test")
        self.assertEqual(d.body["model"], "m")
        self.assertEqual(d.body["messages"], MSGS)           # chat keeps system inline
        self.assertEqual(d.body["max_tokens"], 64)
        self.assertEqual(d.body["temperature"], 0.3)
        self.assertEqual(d.body["stop"], ["\n"])

    def test_deepseek_and_dashscope_use_chat_bearer(self):
        for prov, env in (("deepseek", {"DEEPSEEK_API_KEY": "k"}),
                          ("dashscope", {"DASHSCOPE_API_KEY": "k"})):
            d = serialize(_req(prov), spec_for(prov), env)
            self.assertTrue(d.url.endswith("/chat/completions"))
            self.assertEqual(d.headers["Authorization"], "Bearer k")

    def test_gemini_ai_studio_chat_bearer(self):
        d = serialize(_req("google_gemini"), spec_for("google_gemini"), {"GEMINI_API_KEY": "g"})
        self.assertEqual(d.headers["Authorization"], "Bearer g")
        self.assertIn("openai", d.url)                       # OpenAI-compatible endpoint

    def test_tools_serialized_chat(self):
        req = _req("openai", tools=[ToolSpec(name="lookup", description="d", parameters={"type": "object"})])
        d = serialize(req, spec_for("openai"), {"OPENAI_API_KEY": "k"})
        self.assertEqual(d.body["tools"][0]["type"], "function")
        self.assertEqual(d.body["tools"][0]["function"]["name"], "lookup")

    def test_base_url_override(self):
        d = serialize(_req("openai"), spec_for("openai"),
                      {"OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "http://localhost:9/v1"})
        self.assertEqual(d.url, "http://localhost:9/v1/chat/completions")


class TestAnthropicSerialization(unittest.TestCase):
    def test_anthropic_shape_headers_and_system_split(self):
        d = serialize(_req("anthropic", max_output_tokens=100, stop=["x"]),
                      spec_for("anthropic"), {"ANTHROPIC_API_KEY": "sk-ant"})
        self.assertTrue(d.url.endswith("/v1/messages"))
        self.assertEqual(d.headers["x-api-key"], "sk-ant")
        self.assertEqual(d.headers["anthropic-version"], "2026-10-21")
        self.assertNotIn("Authorization", d.headers)
        self.assertEqual(d.body["max_tokens"], 100)
        self.assertEqual(d.body["system"], "be brief")       # system split OUT of messages
        self.assertEqual(d.body["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(d.body["stop_sequences"], ["x"])

    def test_anthropic_requires_max_tokens(self):
        with self.assertRaises(ConfigError):
            serialize(_req("anthropic"), spec_for("anthropic"), {"ANTHROPIC_API_KEY": "k"})


class TestHonestRefusals(unittest.TestCase):
    def test_streaming_refused(self):
        with self.assertRaises(ConfigError):
            serialize(_req("openai", stream=True), spec_for("openai"), {"OPENAI_API_KEY": "k"})

    def test_multimodal_refused(self):
        req = AIRequest(provider="openai", model="m",
                        messages=[{"role": "user", "content": [{"type": "image", "url": "x"}]}])
        with self.assertRaises(ConfigError):
            serialize(req, spec_for("openai"), {"OPENAI_API_KEY": "k"})

    def test_missing_credential_refused(self):
        with self.assertRaises(ConfigError):
            serialize(_req("openai"), spec_for("openai"), {})

    def test_gemini_vertex_only_is_documented_gap(self):
        # Vertex ADC creds present but no AI-Studio key → honest ConfigError (no token minted/simulated).
        with self.assertRaises(ConfigError) as ctx:
            serialize(_req("google_gemini"), spec_for("google_gemini"),
                      {"GCP_PROJECT": "p", "GCP_LOCATION": "l", "VERTEX_MODEL": "m"})
        self.assertIn("Vertex", str(ctx.exception))


class TestHeaderRedaction(unittest.TestCase):
    def test_redact_masks_credentials(self):
        d = serialize(_req("openai"), spec_for("openai"), {"OPENAI_API_KEY": "super-secret"})
        red = redact_headers(d.headers)
        self.assertEqual(red["Authorization"], "***REDACTED***")
        self.assertNotIn("super-secret", str(red))


if __name__ == "__main__":
    unittest.main()
