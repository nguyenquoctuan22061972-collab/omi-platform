"""AIG-P1 acceptance — package import (#1) + contract round-trip (#2)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

import libs.ai_gateway as gw  # noqa: E402  (acceptance #1: package imports)
from libs.ai_gateway.contract import AIRequest, AIResponse, ToolSpec  # noqa: E402


class TestPackageImport(unittest.TestCase):
    def test_import_ok_and_phase_markers(self):
        # AIG-P2: the live request/response flow is implemented, but only via an injected transport.
        self.assertEqual(gw.AIG_PHASE, "AIG-P2")
        self.assertTrue(gw.AIG_LIVE_IMPLEMENTED)
        self.assertTrue(gw.AIG_LIVE_REQUIRES_INJECTED_TRANSPORT)  # Gateway performs no I/O on its own


class TestContract(unittest.TestCase):
    def test_model_is_required(self):
        with self.assertRaises(ValueError):
            AIRequest(provider="openai", model="")

    def test_provider_is_required(self):
        with self.assertRaises(ValueError):
            AIRequest(provider="", model="gpt-x")

    def test_bad_role_rejected(self):
        with self.assertRaises(ValueError):
            AIRequest(provider="openai", model="m", messages=[{"role": "boss", "content": "hi"}])

    def test_request_roundtrip(self):
        req = AIRequest(
            provider="openai", model="gpt-x",
            messages=[{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
            tools=[ToolSpec(name="lookup", description="d", parameters={"type": "object"})],
            stream=True, max_output_tokens=256, temperature=0.2, stop=["\n"],
            timeout_s=12.5, metadata={"agent_id": "a1", "workflow_id": "w1", "run_id": "r1"})
        self.assertEqual(AIRequest.from_dict(req.to_dict()), req)

    def test_response_roundtrip_and_not_live_by_default(self):
        resp = AIResponse(provider="anthropic", model="claude-x", text="hello",
                          finish_reason="stop",
                          usage={"input_tokens": 3, "output_tokens": 5, "total_tokens": 8},
                          cost={"estimated_usd": 0.0, "actual_usd": 0.0, "source": "ESTIMATED"})
        self.assertFalse(resp.is_live)  # never label a mock live
        self.assertEqual(AIResponse.from_dict(resp.to_dict()), resp)

    def test_toolspec_requires_name(self):
        with self.assertRaises(ValueError):
            ToolSpec(name="")


if __name__ == "__main__":
    unittest.main()
