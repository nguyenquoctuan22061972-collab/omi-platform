"""HTTP routing tests for the standalone Content Factory API."""
import json
import os
import sqlite3
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "..", "apps", "auth-rbac", "src"))

import server as runtime_server  # noqa: E402
from content_store import ContentStore  # noqa: E402
from auth import jwt_util  # noqa: E402

SECRET = "wp-cf-runtime-test-secret"


class TestContentFactoryRuntimeRoutes(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.store = ContentStore(self.conn, "?", durable=False)
        self.store.init_schema()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), runtime_server.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%s" % self.server.server_address[1]
        self._original_resolver = runtime_server._resolve_content_store
        runtime_server._resolve_content_store = lambda: (self.store, True)
        self._old_auth_secret = os.environ.get("AUTH_SECRET")
        os.environ["AUTH_SECRET"] = SECRET

    def tearDown(self):
        runtime_server._resolve_content_store = self._original_resolver
        if self._old_auth_secret is None:
            os.environ.pop("AUTH_SECRET", None)
        else:
            os.environ["AUTH_SECRET"] = self._old_auth_secret
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.conn.close()

    def _request(self, method, path, body=None, roles=None):
        headers = {}
        if roles is not None:
            headers["Authorization"] = "Bearer " + jwt_util.encode(
                {"sub": "runtime-user", "roles": roles}, SECRET)
        raw = None if body is None else json.dumps(body).encode()
        req = Request(self.url + path, data=raw, headers=headers, method=method)
        try:
            with urlopen(req, timeout=3) as response:
                return response.status, json.loads(response.read().decode())
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    def test_get_health_requires_auth_and_routes_to_content_api(self):
        code, body = self._request("GET", "/affos/content/v1/health")
        self.assertEqual(code, 401)
        code, body = self._request("GET", "/affos/content/v1/health", roles=["Viewer"])
        self.assertEqual(code, 200)
        self.assertEqual(body["data"]["service"], "content-factory")

    def test_post_workspace_and_content_item_through_runtime(self):
        code, workspace = self._request("POST", "/affos/content/v1/workspaces",
            {"name": "Runtime test", "market": "US", "language": "en-US"}, ["Operator"])
        self.assertEqual(code, 201)
        code, item = self._request("POST", "/affos/content/v1/items",
            {"workspace_id": workspace["data"]["id"], "title": "Runtime API test"}, ["Operator"])
        self.assertEqual(code, 201)
        self.assertEqual(item["data"]["title"], "Runtime API test")


if __name__ == "__main__":
    unittest.main()
