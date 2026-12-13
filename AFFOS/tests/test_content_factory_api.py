"""WP-CF-001 API tests — SQLite only, no network, credentials, provider calls, or publish."""
import json
import os
import sqlite3
import sys
import types
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "..", "apps", "auth-rbac", "src"))

import content_factory_api as api  # noqa: E402
from content_store import ContentStore  # noqa: E402
from auth import jwt_util  # noqa: E402

SECRET = "wp-cf-test-secret"
ENV = {"AUTH_SECRET": SECRET}


def token(roles, sub="tester"):
    return "Bearer " + jwt_util.encode({"sub": sub, "roles": roles}, SECRET)


class TestContentFactoryAPI(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.store = ContentStore(self.conn, "?", durable=False)
        self.store.init_schema()
        self.admin = {"Authorization": token(["Admin"], "ceo")}
        self.operator = {"Authorization": token(["Operator"], "operator-1")}
        self.viewer = {"Authorization": token(["Viewer"], "viewer-1")}

    def tearDown(self):
        self.conn.close()

    def call(self, method, path, body=None, headers=None):
        raw = b"" if body is None else json.dumps(body).encode()
        return api.handle_request(method, path, raw, headers or {}, ENV, self.store)

    def create_workspace(self, headers=None, name="US Business"):
        code, response = self.call("POST", api.BASE + "/workspaces",
            {"name": name, "market": "US", "language": "en-US", "niche": "business"},
            headers or self.admin)
        self.assertEqual(code, 201, response)
        return response["data"]

    def create_item(self, workspace_id, headers=None):
        code, response = self.call("POST", api.BASE + "/items", {
            "workspace_id": workspace_id, "title": "How small businesses scale",
            "idea": "A practical case study", "format": "youtube_long", "target_duration_s": 600
        }, headers or self.admin)
        self.assertEqual(code, 201, response)
        return response["data"]

    def test_auth_required(self):
        code, response = self.call("GET", api.BASE + "/health")
        self.assertEqual(code, 401)
        self.assertEqual(response["error"]["code"], "UNAUTHORIZED")

    def test_viewer_cannot_write(self):
        code, response = self.call("POST", api.BASE + "/workspaces",
            {"name": "x", "market": "US", "language": "en-US"}, self.viewer)
        self.assertEqual(code, 403)
        self.assertEqual(response["error"]["code"], "FORBIDDEN")

    def test_research_capture_is_manual_and_provenance_labeled(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        code, response = self.call("POST", api.BASE + "/items/" + item["id"] + "/research",
            {"notes": "Competitor videos emphasize case studies.",
             "sources": [{"url": "https://example.com/article", "title": "Reference"}]}, self.admin)
        self.assertEqual(code, 200)
        self.assertFalse(response["data"]["research"]["retrieval_performed"])
        self.assertEqual(response["data"]["research"]["sources"][0]["retrieval_state"], "USER_SUPPLIED_NOT_FETCHED")
        self.assertIn("no competitor page", response["warnings"][0].lower())

    def test_analytics_never_invents_views_or_revenue(self):
        code, response = self.call("GET", api.BASE + "/analytics", headers=self.admin)
        self.assertEqual(code, 200)
        self.assertIsNone(response["data"]["views"])
        self.assertIsNone(response["data"]["revenue"])
        self.assertEqual(response["data"]["analytics_state"], "NOT_CONNECTED")

    def test_create_workspace_and_item(self):
        ws = self.create_workspace(self.operator)
        item = self.create_item(ws["id"], self.operator)
        self.assertEqual(item["status"], "idea")
        self.assertEqual(item["market"], "US")
        self.assertEqual(item["version"], 1)
        self.assertEqual(len(self.store.list_items("operator-1")), 1)

    def test_workspace_isolation(self):
        ws = self.create_workspace(self.operator)
        item = self.create_item(ws["id"], self.operator)
        code, response = self.call("GET", api.BASE + "/items/" + item["id"],
                                   headers={"Authorization": token(["Operator"], "operator-2")})
        self.assertEqual(code, 404)
        self.assertEqual(response["error"]["code"], "NOT_FOUND")

    def test_optimistic_version_conflict(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        code, updated = self.call("PATCH", api.BASE + "/items/" + item["id"],
            {"version": 1, "title": "Updated title"}, self.admin)
        self.assertEqual(code, 200)
        self.assertEqual(updated["data"]["version"], 2)
        code, response = self.call("PATCH", api.BASE + "/items/" + item["id"],
            {"version": 1, "title": "Stale edit"}, self.admin)
        self.assertEqual(code, 409)
        self.assertEqual(response["error"]["code"], "VERSION_CONFLICT")

    def test_script_generation_is_plan_only_and_idempotent(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        headers = dict(self.admin)
        headers["Idempotency-Key"] = "script-plan-001"
        path = api.BASE + "/items/" + item["id"] + "/generate-script"
        code, response = self.call("POST", path, {}, headers)
        self.assertEqual(code, 200)
        self.assertEqual(response["data"]["plan"]["provider_invoked"], False)
        self.assertIn("No AI provider was invoked", response["warnings"][0])
        self.assertEqual(response["data"]["job"]["status"], "planned")
        code, replay = self.call("POST", path, {}, headers)
        self.assertEqual(code, 200)
        self.assertEqual(replay["data"]["job"]["id"], response["data"]["job"]["id"])
        stale = dict(self.admin)
        stale["Idempotency-Key"] = "script-plan-001"
        _, edited = self.call("PATCH", api.BASE + "/items/" + item["id"],
            {"version": item["version"], "idea": "A changed angle"}, self.admin)
        code, conflict = self.call("POST", path, {}, stale)
        self.assertEqual(code, 409)
        self.assertEqual(conflict["error"]["code"], "IDEMPOTENCY_CONFLICT")

    def test_job_plan_requires_idempotency_key(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        code, response = self.call("POST", api.BASE + "/items/" + item["id"] + "/generate-script", {}, self.admin)
        self.assertEqual(code, 400)
        self.assertEqual(response["error"]["code"], "IDEMPOTENCY_KEY_REQUIRED")

    def test_production_package_validation(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        bad, _ = self.call("POST", api.BASE + "/items/" + item["id"] + "/production-package",
                           {"scenes": [{"duration_s": 5}]}, self.admin)
        self.assertEqual(bad, 400)
        code, response = self.call("POST", api.BASE + "/items/" + item["id"] + "/production-package",
            {"scenes": [{"duration_s": 5, "visual_prompt": "Wide establishing shot", "voiceover": "Opening"}]},
            self.admin)
        self.assertEqual(code, 200)
        self.assertEqual(response["data"]["manifest"]["duration_s"], 5.0)

    def prepare_for_qa(self, item, headers=None):
        headers = headers or self.admin
        code, updated = self.call("PATCH", api.BASE + "/items/" + item["id"],
            {"version": item["version"], "script": "A complete reviewed script draft."}, headers)
        self.assertEqual(code, 200)
        item = updated["data"]
        code, packaged = self.call("POST", api.BASE + "/items/" + item["id"] + "/production-package",
            {"scenes": [{"duration_s": 8, "visual_prompt": "Opening shot", "voiceover": "Narration"}]}, headers)
        self.assertEqual(code, 200)
        return packaged["data"]["item"]

    def test_qa_requires_script_and_production_package(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        code, response = self.call("POST", api.BASE + "/items/" + item["id"] + "/qa", {}, self.admin)
        self.assertEqual(code, 409)
        self.assertEqual(response["error"]["code"], "PRODUCTION_PACKAGE_REQUIRED")

    def test_qa_blocks_until_all_manual_gates_pass_then_admin_approves(self):
        ws = self.create_workspace(self.operator)
        item = self.prepare_for_qa(self.create_item(ws["id"], self.operator), self.operator)
        code, blocked = self.call("POST", api.BASE + "/items/" + item["id"] + "/qa",
            {"originality_reviewed": True}, self.operator)
        self.assertEqual(code, 200)
        self.assertEqual(blocked["data"]["qa_report"]["status"], "blocked")
        current = blocked["data"]["item"]
        gates = {k: True for k in ("originality_reviewed", "fact_check_passed", "rights_cleared",
                                   "ai_disclosure_reviewed", "technical_reviewed")}
        code, passed = self.call("POST", api.BASE + "/items/" + item["id"] + "/qa", gates, self.operator)
        self.assertEqual(code, 200)
        self.assertEqual(passed["data"]["item"]["status"], "qa_passed")
        code, approved = self.call("POST", api.BASE + "/items/" + item["id"] + "/approve", {}, self.admin)
        self.assertEqual(code, 200)
        self.assertEqual(approved["data"]["status"], "approved_for_publish")

    def test_edit_after_approval_invalidates_qa_and_approval(self):
        ws = self.create_workspace()
        item = self.prepare_for_qa(self.create_item(ws["id"]))
        gates = {k: True for k in ("originality_reviewed", "fact_check_passed", "rights_cleared",
                                   "ai_disclosure_reviewed", "technical_reviewed")}
        _, qa = self.call("POST", api.BASE + "/items/" + item["id"] + "/qa", gates, self.admin)
        _, approved = self.call("POST", api.BASE + "/items/" + item["id"] + "/approve", {}, self.admin)
        self.assertEqual(approved["data"]["status"], "approved_for_publish")
        version = approved["data"]["version"]
        code, edited = self.call("PATCH", api.BASE + "/items/" + item["id"],
            {"version": version, "script": "Changed after approval"}, self.admin)
        self.assertEqual(code, 200)
        self.assertEqual(edited["data"]["status"], "idea")
        self.assertEqual(edited["data"]["approval"], {})
        self.assertEqual(edited["data"]["qa_report"], {})
        headers = dict(self.admin)
        headers["Idempotency-Key"] = "stale-publish-plan"
        code, response = self.call("POST", api.BASE + "/items/" + item["id"] + "/publish-plan", {}, headers)
        self.assertEqual(code, 409)
        self.assertEqual(response["error"]["code"], "APPROVAL_REQUIRED")

    def test_operator_cannot_approve(self):
        ws = self.create_workspace(self.operator)
        item = self.prepare_for_qa(self.create_item(ws["id"], self.operator), self.operator)
        gates = {k: True for k in ("originality_reviewed", "fact_check_passed", "rights_cleared",
                                   "ai_disclosure_reviewed", "technical_reviewed")}
        _, qa = self.call("POST", api.BASE + "/items/" + item["id"] + "/qa", gates, self.operator)
        code, response = self.call("POST", api.BASE + "/items/" + item["id"] + "/approve", {}, self.operator)
        self.assertEqual(code, 403)
        self.assertEqual(response["error"]["code"], "FORBIDDEN")

    def test_publish_plan_is_dry_run_and_never_published(self):
        ws = self.create_workspace()
        item = self.prepare_for_qa(self.create_item(ws["id"]))
        gates = {k: True for k in ("originality_reviewed", "fact_check_passed", "rights_cleared",
                                   "ai_disclosure_reviewed", "technical_reviewed")}
        _, qa = self.call("POST", api.BASE + "/items/" + item["id"] + "/qa", gates, self.admin)
        self.assertEqual(qa["data"]["item"]["status"], "qa_passed")
        _, approved = self.call("POST", api.BASE + "/items/" + item["id"] + "/approve", {}, self.admin)
        self.assertEqual(approved["data"]["status"], "approved_for_publish")
        headers = dict(self.admin)
        headers["Idempotency-Key"] = "publish-plan-001"
        code, plan = self.call("POST", api.BASE + "/items/" + item["id"] + "/publish-plan", {}, headers)
        self.assertEqual(code, 200)
        self.assertFalse(plan["data"]["published"])
        self.assertEqual(plan["data"]["publish_plan"]["status"], "dry-run")

    def test_render_requires_validated_production_package(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        headers = dict(self.admin)
        headers["Idempotency-Key"] = "render-no-manifest"
        code, response = self.call("POST", api.BASE + "/items/" + item["id"] + "/render", {}, headers)
        self.assertEqual(code, 409)
        self.assertEqual(response["error"]["code"], "PRODUCTION_PACKAGE_REQUIRED")

    def test_render_uses_vre_mock_and_strips_live_settings(self):
        ws = self.create_workspace()
        item = self.create_item(ws["id"])
        code, packaged = self.call("POST", api.BASE + "/items/" + item["id"] + "/production-package",
            {"scenes": [{"duration_s": 8, "visual_prompt": "Opening", "voiceover": "Narration"}]}, self.admin)
        self.assertEqual(code, 200)
        fake = types.ModuleType("vre_api")
        observed = {}
        def submit(raw, headers, env, *, store=None):
            observed["env"] = dict(env)
            observed["body"] = json.loads(raw.decode())
            observed["authorization"] = headers.get("Authorization")
            return 200, {"status": "ok", "mode": "mock", "job_id": "vre-job-001", "state": "queued"}
        def status(query, headers, env, *, store=None):
            observed["status_authorization"] = headers.get("Authorization")
            return 200, {"status": "ok", "mode": "mock", "job_id": query["job_id"],
                         "state": "succeeded", "artifact": {"is_mock": True}}
        fake.handle_submit = submit
        fake.handle_status = status
        old = sys.modules.get("vre_api")
        sys.modules["vre_api"] = fake
        try:
            headers = dict(self.admin)
            headers["Idempotency-Key"] = "render-mock-001"
            env = dict(ENV, VRE_ENABLED="1", VRE_LIVE="1", VRE_BUDGET_USD="99",
                       VRE_COST_PER_RENDER_USD="9")
            raw = json.dumps({}).encode()
            code, response = api.handle_request("POST", api.BASE + "/items/" + item["id"] + "/render",
                raw, headers, env, self.store)
            self.assertEqual(code, 200)
            self.assertEqual(response["mode"], "mock")
            self.assertEqual(response["data"]["render"]["job_id"], "vre-job-001")
            self.assertEqual(observed["authorization"], headers["Authorization"])
            self.assertNotIn("VRE_LIVE", observed["env"])
            self.assertEqual(observed["env"]["VRE_BUDGET_USD"], "0")
            self.assertNotIn("VRE_COST_PER_RENDER_USD", observed["env"])
            content_job_id = response["data"]["job"]["id"]
            code, polled = api.handle_request("GET", api.BASE + "/renders/" + content_job_id,
                b"", headers, env, self.store)
            self.assertEqual(code, 200)
            self.assertEqual(polled["data"]["render_status"]["state"], "succeeded")
            self.assertEqual(observed["status_authorization"], headers["Authorization"])
            self.assertTrue(polled["data"]["render_status"]["artifact"]["is_mock"])
        finally:
            if old is None:
                sys.modules.pop("vre_api", None)
            else:
                sys.modules["vre_api"] = old

    def test_oversized_body_rejected(self):
        code, response = api.handle_request("POST", api.BASE + "/workspaces", b"x" * (api.MAX_BODY_BYTES + 1),
            self.admin, ENV, self.store)
        self.assertEqual(code, 413)
        self.assertEqual(response["error"]["code"], "BODY_TOO_LARGE")


if __name__ == "__main__":
    unittest.main()
