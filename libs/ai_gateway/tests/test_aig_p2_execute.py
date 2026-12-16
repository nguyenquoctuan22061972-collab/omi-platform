"""AIG-P2 — end-to-end adapter execution through a MOCK cancellable transport.

No real network, no real credential, no spending. The mock transport records the descriptor it was handed
and returns a canned body (or raises), so request shape, response parsing, error mapping, timeout and
cancellation are all verified offline.
"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.contract import AIRequest  # noqa: E402
from libs.ai_gateway.transport import AIRawResponse  # noqa: E402
from libs.ai_gateway.errors import (ProviderDisabledError, ConfigError, AuthError, RateLimitError,  # noqa: E402
                                    TimeoutError_, TransientError, ValidationError,
                                    TransportCancellationError)
from libs.ai_gateway.adapters.base import (OpenAIGatewayAdapter, AnthropicGatewayAdapter,  # noqa: E402
                                          GeminiGatewayAdapter, DeepSeekGatewayAdapter,
                                          DashScopeGatewayAdapter)

OK_CHAT = {"id": "r1", "model": "m", "choices": [{"message": {"content": "pong"},
           "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1,
           "total_tokens": 2}}
OK_ANTHROPIC = {"id": "m1", "model": "c", "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "pong"}],
                "usage": {"input_tokens": 1, "output_tokens": 1}}


class MockTransport:
    """Records the last descriptor; returns a preset response or raises a preset exception."""
    cancellable = True

    def __init__(self, response=None, raises=None, set_cancel=False):
        self.response, self.raises, self.set_cancel = response, raises, set_cancel
        self.last_descriptor = None
        self.calls = 0

    def __call__(self, descriptor, cancel):
        self.calls += 1
        self.last_descriptor = descriptor
        if self.set_cancel:
            cancel.set()
        if self.raises is not None:
            raise self.raises
        return self.response


def _req(provider, **kw):
    kw.setdefault("messages", [{"role": "user", "content": "ping"}])
    return AIRequest(provider=provider, model=kw.pop("model", "m"), **kw)


class TestFiveAdaptersExecute(unittest.TestCase):
    def test_four_chat_adapters_execute(self):
        cases = [
            (OpenAIGatewayAdapter, {"OPENAI_API_KEY": "k"}, "openai"),
            (DeepSeekGatewayAdapter, {"DEEPSEEK_API_KEY": "k"}, "deepseek"),
            (DashScopeGatewayAdapter, {"DASHSCOPE_API_KEY": "k"}, "dashscope"),
            (GeminiGatewayAdapter, {"GEMINI_API_KEY": "k"}, "google_gemini"),
        ]
        for cls, env, prov in cases:
            tr = MockTransport(response=AIRawResponse(status=200, body=OK_CHAT))
            resp = cls(env).execute(_req(prov), transport=tr, cancel=threading.Event())
            self.assertTrue(resp.is_live, prov)
            self.assertEqual(resp.text, "pong", prov)
            self.assertEqual(tr.last_descriptor.method, "POST")
            self.assertEqual(tr.calls, 1)

    def test_anthropic_adapter_executes(self):
        tr = MockTransport(response=AIRawResponse(status=200, body=OK_ANTHROPIC))
        resp = AnthropicGatewayAdapter({"ANTHROPIC_API_KEY": "k"}).execute(
            _req("anthropic", max_output_tokens=50), transport=tr)
        self.assertTrue(resp.is_live)
        self.assertEqual(resp.text, "pong")
        self.assertEqual(tr.last_descriptor.headers["anthropic-version"], "2026-10-21")


class TestGuardsPreserved(unittest.TestCase):
    def test_no_transport_raises(self):
        with self.assertRaises(ProviderDisabledError):
            OpenAIGatewayAdapter({"OPENAI_API_KEY": "k"}).execute(_req("openai"), transport=None)

    def test_noncancellable_refused(self):
        class NC:
            cancellable = False
            def __call__(self, d, c): return AIRawResponse(status=200, body=OK_CHAT)
        with self.assertRaises(ConfigError):
            OpenAIGatewayAdapter({"OPENAI_API_KEY": "k"}).execute(_req("openai"), transport=NC())

    def test_gemini_vertex_only_execute_is_honest_gap(self):
        tr = MockTransport(response=AIRawResponse(status=200, body=OK_CHAT))
        with self.assertRaises(ConfigError):
            GeminiGatewayAdapter({"GCP_PROJECT": "p", "GCP_LOCATION": "l", "VERTEX_MODEL": "m"}).execute(
                _req("google_gemini"), transport=tr)
        self.assertEqual(tr.calls, 0)   # refused BEFORE any transport call


class TestErrorMappingThroughTransport(unittest.TestCase):
    def _exec_status(self, status, body=None, key="k"):
        tr = MockTransport(response=AIRawResponse(status=status, body=body or {"error": {"message": "x"}}))
        return OpenAIGatewayAdapter({"OPENAI_API_KEY": key}).execute(_req("openai"), transport=tr)

    def test_status_mapping(self):
        for status, exc in [(401, AuthError), (403, AuthError), (429, RateLimitError),
                            (408, TimeoutError_), (500, TransientError), (503, TransientError),
                            (400, ValidationError)]:
            with self.assertRaises(exc, msg=f"status {status}"):
                self._exec_status(status)

    def test_error_carries_status_and_message_no_secret(self):
        try:
            self._exec_status(401, {"error": {"message": "invalid api key"}}, key="SECRETKEY-12345")
            self.fail("expected AuthError")
        except AuthError as e:
            self.assertEqual(e.status, 401)
            self.assertIn("invalid api key", str(e))
            self.assertNotIn("SECRETKEY-12345", str(e))  # the credential value never appears in the error

    def test_timeout_mapped(self):
        tr = MockTransport(raises=TimeoutError("socket timed out"))
        with self.assertRaises(TimeoutError_):
            OpenAIGatewayAdapter({"OPENAI_API_KEY": "k"}).execute(_req("openai"), transport=tr)

    def test_generic_transport_failure_mapped_without_leak(self):
        tr = MockTransport(raises=RuntimeError("connect https://host?token=SECRET"))
        try:
            OpenAIGatewayAdapter({"OPENAI_API_KEY": "k"}).execute(_req("openai"), transport=tr)
            self.fail("expected TransientError")
        except TransientError as e:
            self.assertNotIn("SECRET", str(e))     # underlying message never surfaced
            self.assertIn("RuntimeError", str(e))   # only the safe class name

    def test_cancellation_detected(self):
        tr = MockTransport(response=AIRawResponse(status=200, body=OK_CHAT), set_cancel=True)
        with self.assertRaises(TransportCancellationError):
            OpenAIGatewayAdapter({"OPENAI_API_KEY": "k"}).execute(
                _req("openai"), transport=tr, cancel=threading.Event())

    def test_missing_status_is_validation_error(self):
        class NoStatus:
            cancellable = True
            def __call__(self, d, c): return AIRawResponse(status=None, body={})  # type: ignore
        with self.assertRaises(ValidationError):
            OpenAIGatewayAdapter({"OPENAI_API_KEY": "k"}).execute(_req("openai"), transport=NoStatus())


if __name__ == "__main__":
    unittest.main()
