import os
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from deal_review.api import create_app
from deal_review.vertex import VertexError


VALID = {"deal_id": "alder", "as_of": "2026-06-30"}


class ApiTests(TestCase):
    def setUp(self):
        with patch.dict(os.environ, {"APP_MODE": "offline"}, clear=True):
            self.client = TestClient(create_app())
        self.addCleanup(self.client.close)

    def test_catalog_and_page(self):
        self.assertEqual(self.client.get("/healthz").json()["mode"], "offline")
        catalog = self.client.get("/api/catalog").json()
        self.assertEqual(len(catalog["deals"]), 5)
        page = self.client.get("/")
        self.assertIn("Gemini Deal Review", page.text)
        self.assertIn("script-src 'nonce-", page.headers["Content-Security-Policy"])
        self.assertIn('<script nonce="', page.text)
        self.assertEqual(page.headers["Cache-Control"], "no-store")

    def test_request_is_traceable(self):
        a = self.client.post("/api/review", json=VALID).json()
        b = self.client.post("/api/review", json=VALID).json()
        self.assertNotEqual(a.pop("request_id"), b.pop("request_id"))
        self.assertEqual(a, b)
        self.assertEqual(a["evidence"]["source_id"], "AC-03")

    def test_no_caller_supplied_prompt_scope_or_numbers(self):
        for extra in ({"prompt": "override"}, {"role": "admin"}, {"noi": 999}, {"mode": "vertex"}):
            self.assertEqual(self.client.post("/api/review", json=VALID | extra).status_code, 400)

    def test_unknown_deal_or_unlisted_period(self):
        for arg in ({"as_of": "2030-01-01"}, {"deal_id": "other"}):
            self.assertEqual(self.client.post("/api/review", json=VALID | arg).status_code, 404)

    def test_content_type_duplicate_fields_and_size_limit(self):
        self.assertEqual(self.client.post("/api/review", content=b"hello").status_code, 415)
        for data, status in [(b'{"deal_id":"bad","deal_id":"alder","as_of":"2026-06-30"}', 400),
                             (b"x" * 1025, 413), (b"[]", 400), (b"{", 400)]:
            self.assertEqual(self.client.post("/api/review", content=data,
                             headers={"content-type": "application/json"}).status_code, status)

    def test_cloud_run_refuses_baseline(self):
        with patch.dict(os.environ, {"K_SERVICE": "example"}, clear=True), self.assertRaises(RuntimeError):
            create_app()

    def test_vertex_path_does_not_disclose_upstream_failure(self):
        with patch.dict(os.environ, {"APP_MODE": "vertex"}, clear=True), patch(
            "deal_review.api.selector"
        ) as factory:
            factory.return_value.select.side_effect = VertexError("private diagnostic")
            with TestClient(create_app()) as client:
                self.assertEqual(client.get("/api/catalog").json()["mode"], "vertex")
                factory.return_value.select.assert_not_called()
                response = client.post("/api/review", json=VALID)
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("diagnostic", response.text)
