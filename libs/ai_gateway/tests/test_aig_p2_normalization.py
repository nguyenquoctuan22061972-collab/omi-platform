"""AIG-P2 — response normalization into the AIG-P1 AIResponse contract. Malformed bodies raise
ValidationError (never silently coerced). Offline/pure."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.contract import AIRequest  # noqa: E402
from libs.ai_gateway.errors import ValidationError  # noqa: E402
from libs.ai_gateway.provider_spec import spec_for  # noqa: E402
from libs.ai_gateway.normalization import normalize, extract_error_message  # noqa: E402

CHAT_BODY = {
    "id": "chatcmpl-1", "model": "gpt-x",
    "choices": [{"message": {"content": "hello", "tool_calls": [{"id": "t1"}]},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30,
              "prompt_tokens_details": {"cached_tokens": 4}},
}
ANTHROPIC_BODY = {
    "id": "msg_1", "model": "claude-x", "stop_reason": "end_turn",
    "content": [{"type": "text", "text": "hel"}, {"type": "text", "text": "lo"},
                {"type": "tool_use", "name": "lookup", "input": {}}],
    "usage": {"input_tokens": 7, "output_tokens": 5, "cache_read_input_tokens": 2},
}


class TestNormalizeChat(unittest.TestCase):
    def setUp(self):
        self.req = AIRequest(provider="openai", model="gpt-x",
                             messages=[{"role": "user", "content": "x"}])

    def test_chat_fields(self):
        r = normalize(CHAT_BODY, spec_for("openai"), self.req)
        self.assertTrue(r.is_live)
        self.assertEqual(r.text, "hello")
        self.assertEqual(r.finish_reason, "stop")
        self.assertEqual(r.tool_calls, [{"id": "t1"}])
        self.assertEqual(r.usage, {"input_tokens": 10, "output_tokens": 20,
                                   "total_tokens": 30, "cached_input_tokens": 4})
        self.assertEqual(r.cost["source"], "PROVIDER_REPORTED")
        self.assertIsNone(r.cost["actual_usd"])            # unpriced in P2
        self.assertEqual(r.raw_meta["request_id"], "chatcmpl-1")

    def test_chat_missing_choices_raises(self):
        with self.assertRaises(ValidationError):
            normalize({"usage": {}}, spec_for("openai"), self.req)

    def test_non_dict_body_raises(self):
        with self.assertRaises(ValidationError):
            normalize("not-json", spec_for("openai"), self.req)


class TestNormalizeAnthropic(unittest.TestCase):
    def setUp(self):
        self.req = AIRequest(provider="anthropic", model="claude-x",
                             messages=[{"role": "user", "content": "x"}])

    def test_anthropic_fields(self):
        r = normalize(ANTHROPIC_BODY, spec_for("anthropic"), self.req)
        self.assertTrue(r.is_live)
        self.assertEqual(r.text, "hello")                  # text blocks concatenated
        self.assertEqual(r.finish_reason, "end_turn")
        self.assertEqual(r.usage["input_tokens"], 7)
        self.assertEqual(r.usage["output_tokens"], 5)
        self.assertEqual(r.usage["total_tokens"], 12)
        self.assertEqual(r.usage["cached_input_tokens"], 2)
        self.assertEqual(r.tool_calls[0]["name"], "lookup")

    def test_anthropic_missing_content_raises(self):
        with self.assertRaises(ValidationError):
            normalize({"stop_reason": "end_turn"}, spec_for("anthropic"), self.req)


class TestErrorMessageExtraction(unittest.TestCase):
    def test_openai_style_error(self):
        self.assertEqual(extract_error_message({"error": {"message": "bad key"}}), "bad key")

    def test_anthropic_style_error(self):
        self.assertEqual(extract_error_message({"error": {"type": "overloaded_error"}}), "overloaded_error")

    def test_unspecified(self):
        self.assertEqual(extract_error_message(None), "unspecified provider error")


if __name__ == "__main__":
    unittest.main()
