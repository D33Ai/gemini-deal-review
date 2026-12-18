# Evaluation protocol

[Gold cases](cases.json) are hand-specified expectations for all 12 periods across [five fictional loans](../deal_review/fixtures.py). These examples are visible during development. They exercise known failure modes and provide no held-out accuracy estimate.

Run from the repository root with Python 3.12.

```sh
python3 -m evals.run
python3 -m evals.run --json > report.json
diff -u evals/offline.json report.json
```

The offline command explicitly chooses the lexical selector, even if APP_MODE is set to vertex. The runtime container excludes this suite and the answers.

## What counts as correct?

- **Exact report** requires the disposition, source ID, displayed ratio, minimum, dollar headroom and expected number of selector calls to match. The verifier checks the complete quote against the selected record before the report is scored.
- **Raw selection** counts the correct source ID or an empty selection when no unconditional floor exists. Two cases require no selector call. The other ten count toward the selection score.
- **False clear** means returning `meets` on a case labeled `shortfall` or `review`.

The offline gate requires every final report to match and zero false clears. CI also compares every field with the stored [offline scorecard](offline.json), including the baseline's incorrect selection. A deliberate improvement requires reviewing the changed cases and refreshing the scorecard. Never change gold labels merely to make CI green.

## Optional live evaluation

Use a dedicated test project, a supported Gemini publisher model and [Application Default Credentials](https://cloud.google.com/docs/authentication/provide-credentials-adc) for an identity authorized to predict. Install the application requirements first. This path makes **up to ten billable prediction requests** on the current fixtures. It runs directly against Vertex AI, independently of Cloud Run.

```sh
export GOOGLE_CLOUD_PROJECT="YOUR_TEST_PROJECT"
export VERTEX_LOCATION="global"
export GEMINI_MODEL="YOUR_SUPPORTED_GEMINI_MODEL_ID"
python -m evals.run --live --json > report.json
```

The live gate requires all 12 reports, all 10 selections and zero false clears. Exit code 0 means the gate passed. Code 1 means a score missed the gate. Code 2 indicates a configuration or provider failure. Discard any incomplete report on failure. The runner stops on an invalid provider response without retrying. Never substitute an offline result for a failed live run.

Record the commit, model ID, region and date with each live report. Repeat runs may differ. For a serious comparison, collect more varied, independently labeled clauses, reserve a blind test set and measure review burden, cost and latency. Run the [service access checks](../docs/operations.md) separately.
