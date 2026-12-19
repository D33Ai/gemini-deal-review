"""Persistent policy acceptance: synthetic data, no network or cloud credentials."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from deal_review.access import AccessStore, EntitlementUnavailable, initialize_database
from deal_review.api import create_app
from deal_review.review import Baseline
from evals.run import labels

DAY = "2026-06-30"
DEMO_ENV = {"APP_MODE": "offline", "DEAL_AUTH_MODE": "synthetic"}
MISSING = {"error": "Unknown deal or date"}
UNAVAILABLE = {"error": "Entitlement store unavailable"}


def headers(principal):
    return {"X-Deal-Identity": "Bearer demo-" + principal}


def review(client, principal, deal="alder", day=DAY):
    return client.post("/api/review", headers=headers(principal),
                       json={"deal_id": deal, "as_of": day})


def catalog(client, principal):
    return client.get("/api/catalog", headers=headers(principal))


def build(database):
    engine = Mock(wraps=Baseline())
    with patch.dict(os.environ, DEMO_ENV | {"DEAL_ENTITLEMENT_DB": str(database)}, clear=True), patch(
        "deal_review.api.selector", return_value=engine
    ):
        app = create_app()
    return app, engine


def worker(database, pipe):
    """A genuinely separate process with a long-lived app and independent store."""
    try:
        app, engine = build(database)
        with TestClient(app) as client:
            pipe.send(os.getpid())
            while True:
                action, principal = pipe.recv()
                if action == "stop":
                    return
                before = engine.select.call_count
                r = review(client, principal) if action == "review" else catalog(client, principal)
                pipe.send((r.status_code, r.json(), engine.select.call_count - before))
    finally:
        pipe.close()


class SharedEntitlementTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "policy ? #.sqlite3"
        initialize_database(self.database)

    def app(self):
        app, engine = build(self.database)
        client = TestClient(app).__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return app, engine, client

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "deal_review.entitlements", *map(str, args)],
                              capture_output=True, text=True, timeout=10)

    def start_worker(self):
        context = mp.get_context("spawn")
        parent, child = context.Pipe()
        process = context.Process(target=worker, args=(str(self.database), child))
        process.start()
        child.close()
        self.addCleanup(self.stop_worker, process, parent)
        self.assertTrue(parent.poll(10), "worker startup timed out")
        self.assertEqual(parent.recv(), process.pid)
        return process, parent

    @staticmethod
    def stop_worker(process, pipe):
        if not pipe.closed:
            if process.is_alive():
                pipe.send(("stop", ""))
                process.join(5)
            pipe.close()
        if process.is_alive():
            process.terminate()
            process.join(5)

    def ask(self, pipe, action, who):
        pipe.send((action, who))
        self.assertTrue(pipe.poll(10), "worker response timed out")
        return pipe.recv()

    def assert_unavailable(self, client, engine):
        engine.reset_mock()
        with patch.object(client.app.state.access_store, "_materialize",
                          wraps=client.app.state.access_store._materialize) as materialize:
            for r in (catalog(client, "north-limited"), review(client, "north-limited")):
                self.assertEqual((r.status_code, r.json()), (503, UNAVAILABLE))
                self.assertEqual(r.headers["Cache-Control"], "no-store")
            materialize.assert_not_called()
        engine.select.assert_not_called()

    def test_independent_processes_observe_committed_revoke_and_restart(self):
        a, pa = self.start_worker()
        b, pb = self.start_worker()
        self.assertNotEqual(a.pid, b.pid)
        for pipe in (pa, pb):
            status, report, calls = self.ask(pipe, "review", "north-limited")
            self.assertEqual((status, report["evidence"]["source_id"], calls), (200, "AC-03", 1))
            self.assertEqual(self.ask(pipe, "catalog", "north-limited")[1]["deals"][0]["id"], "alder")
        # A third process (trusted CLI) commits the revocation while both apps live.
        result = self.cli("revoke", self.database, "north-limited", "alder")
        self.assertEqual(result.returncode, 0, result.stderr)
        for pipe in (pa, pb):
            self.assertEqual(self.ask(pipe, "review", "north-limited"), (404, MISSING, 0))
            status, data, calls = self.ask(pipe, "catalog", "north-limited")
            self.assertEqual((status, data["deals"], calls), (200, [], 0))
            status, data, calls = self.ask(pipe, "review", "south-reviewer")
            self.assertEqual((status, data["evidence"]["source_id"], data["metrics"]["headroom_usd"], calls),
                             (200, "SA-01", 200_000, 1))
            self.assertEqual(self.ask(pipe, "review", "north-full")[0], 200)
        self.stop_worker(a, pa)
        self.stop_worker(b, pb)
        c, pc = self.start_worker()
        self.assertEqual(self.ask(pc, "review", "north-limited"), (404, MISSING, 0))
        self.assertEqual(self.ask(pc, "catalog", "north-limited")[1]["deals"], [])
        self.assertEqual(self.ask(pc, "review", "south-reviewer")[1]["evidence"]["source_id"], "SA-01")

    def test_two_app_instances_share_revocation_without_restart(self):
        a, _, client_a = self.app()
        _, engine_b, client_b = self.app()
        self.assertIsNot(a.state.access_store, client_b.app.state.access_store)
        self.assertEqual(review(client_b, "north-limited").status_code, 200)
        a.state.access_store.revoke("north-limited", "alder")
        engine_b.reset_mock()
        self.assertEqual(review(client_b, "north-limited").status_code, 404)
        self.assertEqual(catalog(client_a, "north-limited").json()["deals"], [])
        self.assertEqual(catalog(client_b, "north-limited").json()["deals"], [])
        engine_b.select.assert_not_called()

    def test_all_twelve_financial_cases_on_persistent_http_path(self):
        _, engine, client = self.app()
        for case in labels():
            with self.subTest(deal=case["deal_id"], date=case["as_of"]):
                calls = engine.select.call_count
                r = review(client, "north-full", case["deal_id"], case["as_of"])
                self.assertEqual(r.status_code, 200)
                data = r.json()
                self.assertEqual(data["decision"], case["decision"])
                self.assertEqual((data["evidence"] or {}).get("source_id"), case["source_id"])
                for key in ("dscr", "minimum_dscr", "headroom_usd"):
                    self.assertEqual(data["metrics"][key], case[key])
                self.assertEqual(engine.select.call_count - calls, int(case["select"]))
        self.assertEqual(engine.select.call_count, 10)

    def test_duplicate_ids_and_tenant_specific_evidence_and_catalog(self):
        _, north_engine, north_client = self.app()
        _, south_engine, south_client = self.app()
        n = review(north_client, "north-limited")
        s = review(south_client, "south-reviewer")
        self.assertEqual((n.status_code, s.status_code), (200, 200))
        self.assertEqual((n.json()["evidence"]["source_id"], n.json()["metrics"]["headroom_usd"]),
                         ("AC-03", -60_000))
        self.assertEqual((s.json()["evidence"]["source_id"], s.json()["metrics"]["headroom_usd"]),
                         ("SA-01", 200_000))
        self.assertEqual({c["id"] for c in north_engine.select.call_args.args[1]}, {"AC-02", "AC-03", "AC-05"})
        self.assertEqual({c["id"] for c in south_engine.select.call_args.args[1]}, {"SA-01"})
        self.assertNotEqual(catalog(north_client, "north-limited").json()["deals"][0]["name"],
                            catalog(south_client, "south-reviewer").json()["deals"][0]["name"])
        north_engine.reset_mock()
        south_engine.reset_mock()
        for client, principal, deal, day in (
            (north_client, "north-limited", "cedar", DAY),
            (south_client, "south-reviewer", "quarry", DAY),
            (south_client, "south-reviewer", "alder", "2026-03-31"),
            (north_client, "north-empty", "alder", DAY),
            (north_client, "north-full", "alder' OR 1=1 --", DAY),
        ):
            r = review(client, principal, deal, day)
            self.assertEqual((r.status_code, r.json()), (404, MISSING))
        north_engine.select.assert_not_called()
        south_engine.select.assert_not_called()

    def test_database_constraints_reject_cross_tenant_grant(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO membership VALUES (?, ?, ?)",
                           ("north-limited", "south", "alder"))

    def test_join_denies_forged_membership_even_without_foreign_keys(self):
        # Deliberately bypass constraints in a raw, trusted test connection.
        # The application join must still require the enrolled tenant.
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("PRAGMA foreign_keys = OFF")
            db.execute("INSERT INTO membership VALUES (?, ?, ?)",
                       ("north-empty", "south", "cedar"))
        _, engine, client = self.app()
        self.assertEqual(catalog(client, "north-empty").json()["deals"], [])
        r = review(client, "north-empty", "cedar")
        self.assertEqual((r.status_code, r.json()), (404, MISSING))
        engine.select.assert_not_called()

    def test_bootstrap_never_overwrites_or_restores_revoked_grants(self):
        with closing(AccessStore(self.database)) as store:
            store.revoke("north-limited", "alder")
        before = self.database.read_bytes()
        result = self.cli("init", self.database)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.database.read_bytes(), before)
        with closing(AccessStore(self.database)) as restarted:
            self.assertEqual(restarted.catalog("north-limited"), [])

    def test_concurrent_bootstrap_has_one_winner(self):
        database = self.database.with_name("competing.sqlite3")
        barrier = Barrier(2)
        def attempt():
            barrier.wait(timeout=5)
            try:
                initialize_database(database)
                return True
            except FileExistsError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: attempt(), range(2))), [False, True])
        with closing(AccessStore(database)) as store:
            self.assertEqual(len(store.catalog("north-full")), 5)

    def test_failed_bootstrap_leaves_no_visible_partial_database(self):
        target = self.database.with_name("partial.sqlite3")
        with patch("deal_review.access._seed", side_effect=sqlite3.OperationalError("failure")):
            with self.assertRaises(sqlite3.Error):
                initialize_database(target)
        self.assertFalse(target.exists())
        self.assertEqual(list(target.parent.glob(".entitlements-*")), [])

    def test_missing_database_never_creates_or_falls_back(self):
        self.database.unlink()
        _, engine, client = self.app()
        self.assert_unavailable(client, engine)
        self.assertFalse(self.database.exists())
        result = self.cli("revoke", self.database, "north-limited", "alder")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.database.exists())

    def test_missing_live_db_recovery_never_reseeds(self):
        app, engine, client = self.app()
        app.state.access_store.revoke("north-limited", "alder")
        saved = self.database.with_suffix(".saved")
        self.database.rename(saved)
        self.assert_unavailable(client, engine)
        self.assertFalse(self.database.exists())
        saved.rename(self.database)
        self.assertEqual(review(client, "north-limited").status_code, 404)
        engine.select.assert_not_called()

    def test_corrupt_database_is_generic_503(self):
        _, engine, client = self.app()
        self.database.write_bytes(b"not a SQLite file")
        self.assert_unavailable(client, engine)

    def test_schema_version_mismatch_is_generic_503(self):
        _, engine, client = self.app()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("PRAGMA user_version = 99")
        self.assert_unavailable(client, engine)

    def test_missing_membership_table_is_generic_503(self):
        _, engine, client = self.app()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DROP TABLE membership")
        self.assert_unavailable(client, engine)

    def test_exclusive_lock_fails_closed_then_recovers(self):
        app, engine, client = self.app()
        with closing(sqlite3.connect(self.database)) as blocker:
            blocker.execute("BEGIN EXCLUSIVE")
            self.assert_unavailable(client, engine)
            with self.assertRaises(EntitlementUnavailable):
                app.state.access_store.revoke("north-limited", "alder")
            blocker.rollback()
        self.assertEqual(review(client, "north-limited").status_code, 200)
        app.state.access_store.revoke("north-limited", "alder")
        self.assertEqual(review(client, "north-limited").status_code, 404)

    def test_failed_commit_rolls_back_and_does_not_claim_revoked(self):
        with closing(AccessStore(self.database)) as store, closing(sqlite3.connect(self.database)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM membership").fetchall()
            with self.assertRaises(EntitlementUnavailable):
                store.revoke("north-limited", "alder")
            reader.rollback()
            self.assertEqual(store.load("north-limited", "alder").deal_id, "alder")
            store.revoke("north-limited", "alder")
            self.assertEqual(store.catalog("north-limited"), [])

    def test_concurrent_revocations_are_committed_without_lost_updates(self):
        barrier = Barrier(2)
        def revoke(who):
            with closing(AccessStore(self.database)) as store:
                barrier.wait(timeout=5)
                store.revoke(who, "alder")
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(revoke, ["north-limited", "south-reviewer"]))
        with closing(AccessStore(self.database)) as store:
            self.assertEqual(store.catalog("north-limited"), [])
            self.assertEqual([d["id"] for d in store.catalog("south-reviewer")], ["cedar"])
            self.assertEqual(store.load("north-full", "alder").deal_id, "alder")

    def test_configured_empty_path_and_cloud_use_are_rejected(self):
        for invalid in ("", " ", ":memory:"):
            with self.subTest(path=invalid), self.assertRaises(ValueError):
                build(invalid)
        env = {"APP_MODE": "vertex", "DEAL_AUTH_MODE": "google", "K_SERVICE": "synthetic",
               "DEAL_IDENTITY_AUDIENCE": "test", "DEAL_IDENTITY_SUBJECTS_JSON": '{"sub":"north-full"}',
               "DEAL_ENTITLEMENT_DB": str(self.database)}
        with patch.dict(os.environ, env, clear=True), patch("deal_review.api.selector"), self.assertRaises(RuntimeError):
            create_app()
