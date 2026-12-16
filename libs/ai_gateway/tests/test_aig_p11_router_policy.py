"""AIG-P1.1 CTO fix #1 — GatewayRouter TRULY defers to AIRouter policy/order for shared providers.

Proof (offline, deterministic): wrap an AIRouter built with a CUSTOM RoutingPolicy whose order and
retry/timeout differ from the default, and assert the Gateway follows it — without ever mutating AIRouter.
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

import libs.ai_router.router as airouter_mod  # noqa: E402
from libs.ai_router.router import AIRouter, RoutingPolicy  # noqa: E402
from libs.ai_gateway.router import GatewayRouter  # noqa: E402


class TestPolicyDelegation(unittest.TestCase):
    def test_custom_policy_order_is_honored(self):
        # Policy puts claude (->anthropic) BEFORE openai. With both keys present, the Gateway must pick
        # anthropic first — proving it follows AIRouter's policy order, not a hardcoded canonical order.
        env = {"OPENAI_API_KEY": "k", "ANTHROPIC_API_KEY": "a"}
        policy = RoutingPolicy(order=["claude", "openai", "gemini", "vertex"], retries=5, timeout_s=99)
        air = AIRouter(env=env, policy=policy)
        gr = GatewayRouter(env=env, airouter=air)

        self.assertEqual(gr.order[:2], ["anthropic", "openai"])     # derived from the custom policy
        self.assertEqual(gr.delegated_router_order()[:2], ["anthropic", "openai"])
        self.assertEqual(gr.select(), "anthropic")                  # Gateway honors policy order
        self.assertEqual(air.select(), "claude")                    # wrapped router agrees (claude==anthropic)
        self.assertEqual(gr.delegated_router_primary(), "anthropic")

    def test_fallback_chain_follows_policy_order(self):
        env = {"OPENAI_API_KEY": "k", "ANTHROPIC_API_KEY": "a", "GEMINI_API_KEY": "g"}
        policy = RoutingPolicy(order=["gemini", "claude", "openai", "vertex"])
        gr = GatewayRouter(env=env, airouter=AIRouter(env=env, policy=policy))
        # gemini -> google_gemini first, then anthropic, then openai; new providers appended after.
        self.assertEqual(gr.fallback_chain(), ["google_gemini", "anthropic", "openai"])

    def test_route_forwards_policy_retries_and_timeout(self):
        env = {"OPENAI_API_KEY": "k"}
        policy = RoutingPolicy(order=["openai", "claude", "gemini", "vertex"], retries=7, timeout_s=123)
        gr = GatewayRouter(env=env, airouter=AIRouter(env=env, policy=policy))
        plan = gr.route("hi")
        self.assertEqual(plan["retries"], 7)       # delegated from the wrapped router's policy
        self.assertEqual(plan["timeout_s"], 123)
        self.assertEqual(plan["primary"], "openai")
        self.assertEqual(plan["status"], "dry-run")

    def test_new_providers_appended_after_shared_ones(self):
        env = {"DEEPSEEK_API_KEY": "d", "DASHSCOPE_API_KEY": "s"}
        gr = GatewayRouter(env=env)  # default policy
        # deepseek/dashscope are unknown to AIRouter; they appear AFTER the shared providers in order.
        self.assertEqual(gr.order[-2:], ["deepseek", "dashscope"])
        self.assertEqual(gr.select(), "deepseek")

    def test_airouter_not_mutated_by_delegation(self):
        before_providers = copy.deepcopy(airouter_mod.PROVIDERS)
        env = {"ANTHROPIC_API_KEY": "a"}
        policy = RoutingPolicy(order=["claude", "openai"], retries=3, timeout_s=10)
        before_order = list(policy.order)
        air = AIRouter(env=env, policy=policy)
        gr = GatewayRouter(env=env, airouter=air)
        gr.route("x"); gr.select(); gr.fallback_chain(); gr.delegated_router_order()
        self.assertEqual(airouter_mod.PROVIDERS, before_providers)   # global map untouched
        self.assertEqual(air.policy.order, before_order)             # policy object untouched
        self.assertEqual(air.policy.retries, 3)
        self.assertEqual(air.policy.timeout_s, 10)


if __name__ == "__main__":
    unittest.main()
