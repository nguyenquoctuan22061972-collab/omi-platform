"""AIG-P2 — GatewayRouter.execute routes a request to the correct adapter and invokes it through the
injected (mock) transport. Unknown or unconfigured providers are refused before any transport call."""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.router import GatewayRouter  # noqa: E402
from libs.ai_gateway.contract import AIRequest  # noqa: E402
from libs.ai_gateway.transport import AIRawResponse  # noqa: E402
from libs.ai_gateway.errors import ProviderDisabledError, ConfigError  # noqa: E402

OK_CHAT = {"id": "r", "model": "m", "choices": [{"message": {"content": "ok"},
           "finish_reason": "stop"}], "usage": {}}


class RecordingTransport:
    cancellable = True
    def __init__(self):
        self.url = None
    def __call__(self, descriptor, cancel):
        self.url = descriptor.url
        return AIRawResponse(status=200, body=OK_CHAT)


def _req(provider):
    return AIRequest(provider=provider, model="m", messages=[{"role": "user", "content": "hi"}])


class TestRouterExecute(unittest.TestCase):
    def test_routes_to_configured_provider(self):
        gr = GatewayRouter(env={"DEEPSEEK_API_KEY": "k"})
        tr = RecordingTransport()
        resp = gr.execute(_req("deepseek"), transport=tr, cancel=threading.Event())
        self.assertTrue(resp.is_live)
        self.assertEqual(resp.text, "ok")
        self.assertIn("deepseek", tr.url)              # routed to the DeepSeek endpoint

    def test_unconfigured_provider_refused_before_transport(self):
        gr = GatewayRouter(env={})                      # no credentials for anyone
        tr = RecordingTransport()
        with self.assertRaises(ProviderDisabledError):
            gr.execute(_req("openai"), transport=tr)
        self.assertIsNone(tr.url)                        # transport never called

    def test_unknown_provider_rejected(self):
        gr = GatewayRouter(env={"OPENAI_API_KEY": "k"})
        with self.assertRaises(ConfigError):
            gr.execute(_req("not-a-provider"), transport=RecordingTransport())

    def test_adapter_for_builds_right_class(self):
        gr = GatewayRouter(env={"OPENAI_API_KEY": "k"})
        self.assertEqual(gr.adapter_for("openai").name, "ai.openai")
        self.assertEqual(gr.adapter_for("anthropic").name, "ai.anthropic")


if __name__ == "__main__":
    unittest.main()
