"""Independent gold labels for both selected evidence and final disposition."""

from argparse import ArgumentParser
from dataclasses import dataclass
import json
from pathlib import Path
import sys

from deal_review.review import Selector, catalog, review, selector
from deal_review.vertex import VertexError


@dataclass
class Probe:
    delegate: Selector
    calls: int = 0
    chosen: str | None = None

    def select(self, question, evidence):
        self.calls += 1
        result = self.delegate.select(question, evidence)
        self.chosen = result["source_id"] or None
        return result


def labels():
    cases = json.loads(Path(__file__).with_name("cases.json").read_text())
    expected = {(d["id"], day) for d in catalog() for day in d["as_of"]}
    keys = [(c["deal_id"], c["as_of"]) for c in cases]
    if not expected or len(keys) != len(expected) or set(keys) != expected:
        raise ValueError("Gold cases must cover every catalog period exactly once")
    return cases


def evaluate(engine: Selector, mode: str) -> dict:
    rows = []
    for case in labels():
        probe = Probe(engine)
        result = review(case["deal_id"], case["as_of"], probe, mode)
        source = (result["evidence"] or {}).get("source_id")
        final = {"decision": result["decision"], "source_id": source,
                 **{key: result["metrics"][key] for key in ("dscr", "minimum_dscr", "headroom_usd")}}
        mismatches = [key for key, value in final.items() if case[key] != value]
        if probe.calls != int(case["select"]):
            mismatches.append("selector_calls")
        rows.append({
            "case": f"{case['deal_id']}/{case['as_of']}", **final, "mismatches": mismatches,
            "selected_correctly": (probe.chosen == case["source_id"]) if probe.calls else None,
            "false_clear": result["decision"] == "meets" and case["decision"] != "meets",
        })
    scored = [r["selected_correctly"] for r in rows if r["selected_correctly"] is not None]
    return {
        "mode": mode, "model": getattr(engine, "model", None),
        "cases": len(rows), "exact_reports": sum(not r["mismatches"] for r in rows),
        "false_clears": sum(r["false_clear"] for r in rows), "selections": len(scored),
        "correct_selections": sum(scored), "results": rows,
    }


def passes(report):
    # A real model must get the source or abstention right even if policy caught the error.
    return (report["cases"] == report["exact_reports"] and report["false_clears"] == 0
            and (report["mode"] != "vertex" or report["correct_selections"] == report["selections"]))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Opt into potentially billable Gemini calls")
    parser.add_argument("--json", action="store_true", help="Emit a machine-readable scorecard")
    args = parser.parse_args()
    mode = "vertex" if args.live else "offline"
    try:
        report = evaluate(selector(mode), mode)
    except VertexError:
        print("Live evaluation stopped. Verify model access, response schema and credentials.", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Mode: {mode}   Model: {report['model'] or 'none'}")
        for row in report["results"]:
            status = "FAIL" if row["mismatches"] else "PASS"
            note = "  (selection missed)" if row["selected_correctly"] is False else ""
            print(f"{status}  {row['case']:20}  {row['decision']:10}  {row['source_id'] or '-'}{note}")
        print(f"Exact reports: {report['exact_reports']}/{report['cases']}   "
              f"Correct selections: {report['correct_selections']}/{report['selections']}   "
              f"False clears: {report['false_clears']}")
    return 0 if passes(report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
