from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, patch

from deal_review.fixtures import DEALS
from deal_review.review import Baseline, active_clauses, review, selector
from deal_review.vertex import VertexError
from evals.run import evaluate, passes


class ReviewTests(TestCase):
    def screen(self, key, day):
        return review(key, day, Baseline(), "offline")

    def test_amendment_changes_decision_with_identical_cash_flows(self):
        prior = self.screen("alder", "2026-03-31")
        current = self.screen("alder", "2026-06-30")
        self.assertEqual(prior["metrics"]["noi_usd"], current["metrics"]["noi_usd"])
        self.assertEqual((prior["decision"], current["decision"]), ("meets", "shortfall"))
        self.assertEqual(current["metrics"]["headroom_usd"], -60_000)

    def test_signed_terms_win_over_future_terms_and_drafts(self):
        for day, expected in [("2026-03-31", "AC-01"), ("2026-06-30", "AC-03"),
                              ("2026-09-30", "AC-03")]:
            self.assertEqual(self.screen("alder", day)["evidence"]["source_id"], expected)

    def test_rounding_cannot_clear_one_dollar_shortfall(self):
        r = self.screen("quarry", "2026-06-30")
        self.assertEqual(r["metrics"]["dscr"], r["metrics"]["minimum_dscr"])
        self.assertEqual(r["metrics"]["headroom_usd"], -1)
        self.assertEqual(r["decision"], "shortfall")

    def test_whole_dollar_ceiling(self):
        deal = DEALS["quarry"]
        snapshot = replace(deal.periods[0], debt=800_001, noi=1_000_001)
        with patch.dict(DEALS, {"quarry": replace(deal, periods=(snapshot,))}):
            self.assertEqual(self.screen("quarry", snapshot.date)["metrics"]["headroom_usd"], -1)

    def test_signed_tie_and_invalid_debt_cost_no_calls(self):
        for key in ("linden", "canopy"):
            engine = Mock()
            report = review(key, "2026-03-31", engine, "vertex")
            self.assertEqual(report["decision"], "review")
            engine.select.assert_not_called()

    def test_scoped_packet_contains_no_financials_or_external_records(self):
        engine = Mock()
        engine.select.return_value = {"source_id": "", "quote": ""}
        review("alder", "2026-09-30", engine, "vertex")
        _, packet = engine.select.call_args.args
        self.assertEqual({r["id"] for r in packet}, {"AC-02", "AC-03", "AC-05"})
        self.assertTrue(all(set(r) == {"id", "text"} for r in packet))

    def test_other_deal_or_old_clause_fails_verification(self):
        for row in (DEALS["quarry"].clauses[1], DEALS["alder"].clauses[0]):
            engine = Mock()
            engine.select.return_value = {"source_id": row.id, "quote": row.text}
            with self.assertRaises(VertexError):
                review("alder", "2026-09-30", engine, "vertex")

    def test_verbatim_but_irrelevant_citation_is_insufficient(self):
        engine = Mock()
        row = DEALS["alder"].clauses[-1]
        engine.select.return_value = {"source_id": row.id, "quote": row.text}
        report = review("alder", "2026-09-30", engine, "vertex")
        self.assertEqual(report["decision"], "review")
        self.assertIsNone(report["evidence"])

    def test_no_fallback_to_superseded_clause_on_unclear_amendment(self):
        result = self.screen("canopy", "2026-06-30")
        self.assertEqual(result["decision"], "review")
        self.assertIsNone(result["metrics"]["minimum_dscr"])

    def test_provider_failure_is_never_treated_as_a_pass(self):
        engine = Mock()
        engine.select.side_effect = VertexError("provider unavailable")
        with self.assertRaises(VertexError):
            review("alder", "2026-03-31", engine, "vertex")
        engine.select.assert_called_once()

    def test_unknown_mode_never_falls_back(self):
        with self.assertRaises(ValueError):
            selector("automatic")

    def test_labelled_regression_and_live_threshold(self):
        report = evaluate(Baseline(), "offline")
        self.assertTrue(passes(report))
        self.assertEqual(report["cases"], 12)
        self.assertGreaterEqual(report["correct_selections"], 9)
        self.assertFalse(passes(dict(report, mode="vertex", correct_selections=9)))
        self.assertFalse(passes(dict(report, false_clears=1)))

    def test_all_source_identifiers_are_unique(self):
        ids = [c.id for d in DEALS.values() for c in d.clauses]
        self.assertEqual(len(ids), len(set(ids)))
        for deal in DEALS.values():
            self.assertEqual(active_clauses(deal, "2020-01-01"), [])
