"""Synthetic access regression tests. No Google credentials or network calls."""
from concurrent.futures import ThreadPoolExecutor
import os
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from deal_review.access import AccessStore, RECORDS
from deal_review.api import create_app
from deal_review.auth import GoogleAuthenticator, authenticator_from_env
from deal_review.review import Baseline
from evals.run import labels

DEMO_ENV = {"APP_MODE": "offline", "DEAL_AUTH_MODE": "synthetic"}
GOOGLE_ENV = {
    "APP_MODE": "vertex", "DEAL_AUTH_MODE": "google",
    "DEAL_IDENTITY_AUDIENCE": "synthetic-audience",
    "DEAL_IDENTITY_SUBJECTS_JSON": '{"stable-sub":"north-limited"}',
    "K_SERVICE": "synthetic-cloud-test",
}
DAY = "2026-06-30"


def headers(principal):
    return {"X-Deal-Identity": "Bearer demo-" + principal}


def review(client, who, deal="alder", day=DAY, **extra):
    return client.post("/api/review", headers=headers(who),
                       json={"deal_id": deal, "as_of": day} | extra)


class AccessTests(TestCase):
    def setUp(self):
        self.engine = Mock(wraps=Baseline())
        with patch.dict(os.environ, DEMO_ENV, clear=True), patch(
            "deal_review.api.selector", return_value=self.engine
        ):
            self.app = create_app()
        self.client = TestClient(self.app).__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_unauthenticated_or_bad_token_denied_before_model(self):
        for h in ({}, {"X-Deal-Identity": "Bearer invalid"}, {"X-Deal-Identity": "demo-north-full"},
                  {"Authorization": "Bearer demo-north-full"}, {"X-Deal-Identity": "Bearer "},
                  {"X-Deal-Identity": "Bearer demo-north-full, Bearer demo-south-reviewer"}):
            self.assertEqual(self.client.get("/api/catalog", headers=h).status_code, 401)
            result = self.client.post("/api/review", headers=h, json={"deal_id": "alder", "as_of": DAY})
            self.assertEqual(result.status_code, 401)
            self.assertEqual(result.json(), {"error": "Application identity required"})
            self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.engine.select.assert_not_called()

    def test_duplicate_identity_headers_rejected(self):
        h = [("X-Deal-Identity", "Bearer demo-north-limited"),
             ("X-Deal-Identity", "Bearer demo-north-full")]
        self.assertEqual(self.client.get("/api/catalog", headers=h).status_code, 401)
        self.assertEqual(self.client.post("/api/review", headers=h,
                         json={"deal_id": "alder", "as_of": DAY}).status_code, 401)
        self.engine.select.assert_not_called()

    def test_catalog_filters_both_tenant_and_deal(self):
        expected = {"north-full": ["alder", "quarry", "tide", "linden", "canopy"],
                    "north-limited": ["alder"], "south-reviewer": ["alder", "cedar"],
                    "north-empty": []}
        for who, deals in expected.items():
            result = self.client.get("/api/catalog", headers=headers(who))
            self.assertEqual(result.status_code, 200)
            self.assertEqual([d["id"] for d in result.json()["deals"]], deals)
            self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.engine.select.assert_not_called()

    def test_unauthorized_unknown_cross_tenant_and_no_grants_same_404(self):
        denied = [("north-limited", "quarry"), ("north-full", "cedar"),
                  ("south-reviewer", "quarry"), ("north-empty", "alder"),
                  ("south-reviewer", "nonexistent"), ("north-full", "alder' OR 1=1 --")]
        with patch.object(self.app.state.access_store, "_materialize", wraps=self.app.state.access_store._materialize) as materialize:
            for who, deal in denied:
                r = review(self.client, who, deal)
                self.assertEqual((r.status_code, r.json()), (404, {"error": "Unknown deal or date"}))
                self.assertEqual(r.headers["Cache-Control"], "no-store")
            materialize.assert_not_called()
        self.engine.select.assert_not_called()

    def test_scope_supplied_by_client_never_overrides_entitlements(self):
        for extra in ({"tenant": "south"}, {"tenant_id": "south"}, {"principal": "north-full"},
                      {"reader": "north-full"}, {"role": "admin"}, {"workspace": "south"}):
            self.assertEqual(review(self.client, "north-limited", "quarry", **extra).status_code, 400)
        h = headers("north-limited") | {"X-Tenant": "south", "X-Role": "admin",
                                       "X-Principal": "north-full", "X-Forwarded-User": "north-full"}
        r = self.client.post("/api/review?tenant=south&principal=north-full", headers=h,
                             json={"deal_id": "quarry", "as_of": DAY})
        self.assertEqual(r.status_code, 404)
        self.engine.select.assert_not_called()

    def test_shared_deal_id_is_not_shared_data_or_evidence(self):
        north = review(self.client, "north-limited")
        south = review(self.client, "south-reviewer")
        self.assertEqual((north.status_code, south.status_code), (200, 200))
        self.assertEqual(north.json()["evidence"]["source_id"], "AC-03")
        self.assertEqual(south.json()["evidence"]["source_id"], "SA-01")
        self.assertEqual(north.json()["metrics"]["headroom_usd"], -60_000)
        self.assertEqual(south.json()["metrics"]["headroom_usd"], 200_000)
        packets = [call.args[1] for call in self.engine.select.call_args_list]
        self.assertEqual([{r["id"] for r in p} for p in packets],
                         [{"AC-02", "AC-03", "AC-05"}, {"SA-01"}])
        self.assertTrue(all(set(r) == {"id", "text"} for p in packets for r in p))
        self.assertNotIn("SA-01", north.text)
        self.assertNotIn("AC-03", south.text)
        # Date exists only on north's Alder; must not fall back to north for south.
        self.assertEqual(review(self.client, "south-reviewer", day="2026-03-31").status_code, 404)
        self.assertEqual(self.engine.select.call_count, 2)

    def test_model_cannot_cite_other_tenant_record(self):
        self.engine.select.return_value = {"source_id": "AC-03",
                                           "quote": "The minimum debt service coverage ratio is 1.30x."}
        r = review(self.client, "south-reviewer")
        self.assertEqual((r.status_code, r.json()), (502, {"error": "Could not verify evidence"}))
        self.assertNotIn("AC-03", r.text)
        self.assertEqual({c["id"] for c in self.engine.select.call_args.args[1]}, {"SA-01"})

    def test_revocation_is_checked_again_for_next_catalog_and_review(self):
        self.assertEqual(review(self.client, "north-limited").status_code, 200)
        self.app.state.access_store.revoke("north-limited", "alder")
        self.engine.reset_mock()
        self.assertEqual(self.client.get("/api/catalog", headers=headers("north-limited")).json()["deals"], [])
        self.assertEqual(review(self.client, "north-limited").status_code, 404)
        self.engine.select.assert_not_called()
        self.assertEqual(review(self.client, "north-full").status_code, 200)
        self.assertEqual(review(self.client, "south-reviewer").status_code, 200)

    def test_entitled_http_path_preserves_all_twelve_financial_cases(self):
        for case in labels():
            r = review(self.client, "north-full", case["deal_id"], case["as_of"])
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["decision"], case["decision"])
            self.assertEqual((data["evidence"] or {}).get("source_id"), case["source_id"])
            for key in ("dscr", "minimum_dscr", "headroom_usd"):
                self.assertEqual(data["metrics"][key], case[key])
        self.assertEqual(self.engine.select.call_count, 10)

    def test_concurrent_requests_never_share_principal_or_packet(self):
        callers = ["north-limited", "south-reviewer", "north-empty"] * 8
        def call(who):
            r = review(self.client, who)
            return who, r.status_code, (r.json().get("evidence") or {}).get("source_id")
        with ThreadPoolExecutor(max_workers=6) as pool:
            rows = list(pool.map(call, callers))
        expected = {"north-limited": (200, "AC-03"), "south-reviewer": (200, "SA-01"),
                    "north-empty": (404, None)}
        for who, status, source in rows:
            self.assertEqual((status, source), expected[who])
        self.assertEqual(self.engine.select.call_count, 16)


class IdentityTests(TestCase):
    def test_unknown_principals_and_unassigned_deals_default_to_denied(self):
        with patch.dict(RECORDS, {("north", "unassigned"): RECORDS["north", "alder"]}):
            store = AccessStore()
        self.addCleanup(store.close)
        self.assertNotIn("unassigned", [d["id"] for d in store.catalog("north-full")])
        with self.assertRaises(LookupError):
            store.load("north-full", "unassigned")
        self.assertEqual(store.catalog("unknown"), [])
        with self.assertRaises(LookupError):
            store.load("unknown", "alder")

    def test_google_auth_uses_verified_subject_only(self):
        verify = Mock(return_value={"sub": "stable-sub", "email": "admin@example.test",
                                    "tenant": "south", "role": "admin"})
        auth = GoogleAuthenticator("pinned-audience", {"stable-sub": "north-limited"}, verify)
        self.assertEqual(auth.authenticate("signed-token"), "north-limited")
        verify.assert_called_once_with("signed-token", "pinned-audience")
        for claims in ({"sub": "unknown"}, {"email": "admin@example.test"}, {"sub": []}):
            verify.return_value = claims
            self.assertIsNone(auth.authenticate("signed-token"))
        verify.side_effect = ValueError("private verification error")
        self.assertIsNone(auth.authenticate("bad-token"))

    def test_cloud_config_fails_closed_no_synthetic_or_missing_identity(self):
        cases = [
            {"APP_MODE": "vertex", "K_SERVICE": "test"},
            {"APP_MODE": "vertex", "K_SERVICE": "test", "DEAL_AUTH_MODE": "synthetic"},
            GOOGLE_ENV | {"DEAL_IDENTITY_AUDIENCE": ""},
            GOOGLE_ENV | {"DEAL_IDENTITY_SUBJECTS_JSON": "{}"},
            GOOGLE_ENV | {"DEAL_IDENTITY_SUBJECTS_JSON": '{"a":"north-full","a":"north-limited"}'},
            GOOGLE_ENV | {"DEAL_IDENTITY_SUBJECTS_JSON": '{"sub":"nonexistent"}'},
            GOOGLE_ENV | {"DEAL_IDENTITY_SUBJECTS_JSON": '{"a":"north-limited","b":"north-limited"}'},
            {"APP_MODE": "offline"},
            {"APP_MODE": "vertex", "DEAL_AUTH_MODE": "synthetic"},
        ]
        for env in cases:
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True), self.assertRaises(RuntimeError):
                authenticator_from_env(env["APP_MODE"])

    def test_cloud_auth_mocked_no_iam_only_or_fake_identity_bypass(self):
        engine = Mock(wraps=Baseline())
        def verified_claims(token, audience):
            if token != "verified" or audience != "synthetic-audience":
                raise ValueError("invalid token")
            return {"sub": "stable-sub", "tenant": "south", "role": "admin"}

        verify = Mock(side_effect=verified_claims)
        with patch.dict(os.environ, GOOGLE_ENV, clear=True), patch(
            "deal_review.auth.verify_google", verify
        ), patch("deal_review.api.selector", return_value=engine):
            with TestClient(create_app()) as client:
                # Pretend IAM has admitted all requests; app still needs its own proof.
                self.assertEqual(client.get("/api/catalog", headers={"Authorization": "Bearer iam"}).status_code, 401)
                self.assertEqual(client.get("/api/catalog", headers=headers("north-full")).status_code, 401)
                h = {"X-Deal-Identity": "Bearer verified"}
                catalog = client.get("/api/catalog", headers=h).json()
                self.assertEqual([d["id"] for d in catalog["deals"]], ["alder"])
                self.assertEqual(client.post("/api/review", headers=h,
                    json={"deal_id": "quarry", "as_of": DAY}).status_code, 404)
                engine.select.assert_not_called()
                self.assertEqual(client.post("/api/review", headers=h,
                    json={"deal_id": "alder", "as_of": DAY}).status_code, 200)
                engine.select.assert_called_once()
        self.assertIn(("verified", "synthetic-audience"), [c.args for c in verify.call_args_list])
