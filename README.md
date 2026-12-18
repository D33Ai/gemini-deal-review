# Gemini Deal Review

[![Application checks](https://github.com/D33Ai/gemini-deal-review/actions/workflows/checks.yml/badge.svg)](https://github.com/D33Ai/gemini-deal-review/actions/workflows/checks.yml)
[![Terraform policy](https://github.com/D33Ai/gemini-deal-review/actions/workflows/terraform.yml/badge.svg)](https://github.com/D33Ai/gemini-deal-review/actions/workflows/terraform.yml)

**Can a loan fall below its covenant even when both ratios on screen read 1.25×?** Yes. In the Quarry Row example, annual income is one dollar below the required amount. The displayed ratio rounds up. The application catches the shortfall using the original dollar amounts.

This reference application screens five fictional commercial real estate loans. Gemini on Vertex AI can select a signed source clause. Python checks its exact wording and calculates debt service coverage. Ambiguous terms go to a human reviewer.

[Try it locally](#run-locally) · [Gemini adapter](deal_review/vertex.py) · [Evaluation cases](evals/README.md) · [Cloud Run and IAM](infra/README.md) · [Mobile view](docs/alder-390.png)

![Offline analyst view of Alder Court showing 1.24 times coverage versus a 1.30 minimum and a $60,000 shortfall](docs/alder-1280.png)

## Run locally

For the offline evaluation, Python 3.12 is enough. No package install, credentials or model calls are required.

```sh
git clone https://github.com/D33Ai/gemini-deal-review.git
cd gemini-deal-review
python3 -m evals.run
```

To run the interface and tests on macOS or Linux, use a Python 3.12 environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
APP_MODE=offline uvicorn deal_review.api:create_app --factory --host 127.0.0.1 --port 8080
```

Open [localhost](http://127.0.0.1:8080). Select a deal and reporting date, then click **Run review**.

| Deal | What to try | What should happen |
| --- | --- | --- |
| Alder Court | Compare March and June | A signed amendment raises the floor from 1.20× to 1.30×. Unchanged income goes from $40,000 above the requirement to $60,000 below. |
| Quarry Row | Select June | Both displayed ratios read 1.25×. The $1 shortfall still triggers a warning. |
| Tide Market | Select March | A draft and a historical ratio cannot establish the current minimum. |
| Linden Point | Select March | Conflicting signed terms trigger manual review before any model call. |
| Canopy Hall | Select June | A seasonal floor requires human interpretation. |

## What runs where

```mermaid
flowchart TD
    A[Authorized reviewer] -->|Cloud Run IAM| B[FastAPI on Cloud Run]
    B --> C[Filter signed clauses by deal and date]
    C -->|Conflict or invalid debt| H[Manual review]
    C -->|Source IDs and text only| D[Gemini on Vertex AI]
    D -->|ID and verbatim quote| E[Verify source and wording]
    E -->|Unsupported terms| H
    E -->|Fixed minimum| F[Python coverage calculation]
    B -->|Income and debt service| F
    F --> G[Cited screening result]
```

The runtime identity receives a custom prediction role. Named reviewers receive service invocation access. The Cloud Run endpoint is internet reachable and requires IAM authentication. A deployment represents one shared review workspace.

The offline mode substitutes a simple lexical selector. The evidence check and financial policy are shared across both modes. The public CI uses this baseline and simulated Gemini response envelopes. **Live inference and deployment require separate acceptance testing.**

## Evaluation results

| Check | Offline result |
| --- | ---: |
| Exact final reports against fixed labels | 12 / 12 |
| Correct source selection or abstention before policy checks | 9 / 10 |
| Incorrectly cleared cases | 0 |
| Cases routed to a reviewer before selection | 2 |

The baseline selected the conditional Canopy Hall clause. The verifier rejected it because the text specified two seasonal floors. The final report was correct despite the retrieval error. The [scorecard](evals/offline.json) exposes both outcomes. These are designed regression cases, not estimates of real loan performance or Gemini quality.

## Engineering decisions

- **Limit what the model can influence.** The browser supplies only a deal ID and reporting date. The model receives active synthetic passages. It cannot write financial inputs or return an approval.
- **Make failures visible.** A valid abstention produces a review result. Invalid or blocked responses and transport failures return an error. There is no automatic second inference or hidden fallback.
- **Use exact amounts.** The [policy](deal_review/review.py) calculates net operating income divided by annual debt service for display. It compares whole-dollar income with the covenant floor times annual debt service, rounded up to the next whole dollar where needed.
- **Test before spending.** [CI](.github/workflows/checks.yml) exercises Python, the built container and browser flows at 390 and 1280 pixels. [Terraform tests](infra/tests/policy.tftest.hcl) inspect mock plans without cloud credentials.

## Google Cloud

Start with the [operator guide](docs/operations.md) for image publishing, access checks, failure handling and rollback. The [Terraform module](infra) expects an existing image digest in a dedicated project, an explicit Gemini model and named invokers. [Live evaluation](evals/README.md#optional-live-evaluation) is opt-in and can incur charges.

This is a screening demonstration with curated single-sentence extracts. It has no PDF ingestion, live customer records, autonomous lending decisions or production authorization certification.

Kellar A. Moore · D33 AI · Developed with AI coding assistance.
