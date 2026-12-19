# Gemini Deal Review

[![Application checks](https://github.com/D33Ai/gemini-deal-review/actions/workflows/checks.yml/badge.svg)](https://github.com/D33Ai/gemini-deal-review/actions/workflows/checks.yml)
[![Terraform policy](https://github.com/D33Ai/gemini-deal-review/actions/workflows/terraform.yml/badge.svg)](https://github.com/D33Ai/gemini-deal-review/actions/workflows/terraform.yml)

Gemini Deal Review checks whether a commercial real estate loan meets its debt service coverage ratio (DSCR) covenant. The application checks the reviewer's access before retrieving evidence. Gemini can select a signed clause, and Python verifies the citation and calculates the result in whole dollars.

**Why the dollar check matters**

Quarry Row shows 1.25× for both actual and required coverage. Its annual income is $999,999 against a $1,000,000 requirement. The system flags the $1 shortfall even though the displayed ratios match.

[Run locally](#run-locally) · [Architecture](#architecture) · [Test results](#test-results) · [Access policy](docs/access-control.md) · [Evaluation cases](evals/README.md)

## Architecture

[![The API verifies the reviewer, joins tenant and deal membership, and sends only authorized signed clauses to the selector. Python verifies the citation and calculates coverage.](docs/access-architecture.png)](docs/access-architecture.png)

The [access layer](deal_review/access.py) adapts the membership check from [Lease Evidence Retrieval](https://github.com/D33Ai/lease-evidence-retrieval/blob/main/retrieval.py). Each catalog and review request resolves the reviewer's tenant and checks explicit deal grants. A missing or invalid identity returns `401`. Denied and unknown deals both return `404` before the selector runs.

Two fictional tenants use the same deal ID, `alder`. The June 30, 2026 review shows how the authenticated identity determines which evidence and figures the reviewer receives.

| Reviewer | Deal | Signed source | Minimum DSCR | Income headroom |
| --- | --- | --- | ---: | ---: |
| North limited | Alder Court | AC-03 | 1.30× | −$60,000 |
| South reviewer | South Alder | SA-01 | 1.60× | +$200,000 |

The [selector](deal_review/vertex.py) receives active clause IDs and text. Net operating income and debt service stay in Python. The [financial policy](deal_review/review.py) verifies the source ID and exact quote, checks the wording, and rounds required income up to the next whole dollar. Conflicting or ambiguous terms go to human review.

### Persistent entitlement-store prototype

The [shared store](docs/shared-entitlements.md) is an opt-in, local synthetic
extension: independent app processes open the same SQLite file and see committed
revocation on their next lookup. Restarting an app never reseeds that file. A
database failure returns a generic 503 without an evidence packet or model call.

[![Shared SQLite entitlement architecture](docs/shared-entitlement-architecture.svg)](docs/shared-entitlement-architecture.svg)

[Run the shared-store demo](docs/shared-entitlements.md#use-the-prototype) ·
[Prototype verification](docs/shared-entitlement-verification.md) ·
[Acceptance tests](tests/test_shared_entitlements.py)

## Test results

GitHub Actions verified the [access-control upgrade](https://github.com/D33Ai/gemini-deal-review/commit/407ca5bb049da489018f031907c5474c6472f3e1) against synthetic records. The offline financial results matched the [original scorecard](evals/offline.json) byte for byte.

| Check | Result |
| --- | ---: |
| [Python suite](https://github.com/D33Ai/gemini-deal-review/actions/runs/50434219728/job/155614798178) | **43/43 passed** |
| [Access and tenant isolation tests](tests/test_access.py) included in the suite | **14/14 passed** |
| Financial reports matching the original gold labels | **12/12** |
| Financial cases repeated through the authenticated API | **12/12** |
| Incorrect clearances | **0** |
| Correct source selections or abstentions before verification | 9/10 |
| Cases sent to manual review before selection | 2 |
| [Container and browser checks](https://github.com/D33Ai/gemini-deal-review/actions/runs/50434219728/job/155614798009) | Passed at 390 and 1280 px |
| [Terraform policy tests](https://github.com/D33Ai/gemini-deal-review/actions/runs/50434219769) using a mock provider | **6/6 passed** |

The offline selector chose Canopy Hall's seasonal clause. The verifier detected two possible floors and sent it to manual review, preserving the correct final outcome.

The local run passed 42 tests and skipped the Google HTTP transport test because its dependencies were unavailable. GitHub Actions installed the pinned dependencies and passed that test against a stubbed HTTP response. Google identity and model responses were simulated. Live Gemini accuracy and effective Cloud Run permissions remain unverified.

After [installing the dependencies](#run-locally), run these commands to reproduce the financial and access checks.

```sh
python -m unittest discover -s tests -v
python -m evals.run --json > report.json
diff -u evals/offline.json report.json
```

The [application workflow](.github/workflows/checks.yml) runs the browser checks against the offline Docker image. The [Terraform workflow](.github/workflows/terraform.yml) validates the configuration and runs [plan-only tests](infra/tests/policy.tftest.hcl).

## Run locally

For the offline evaluation, Python 3.12 is enough. No package install, credentials or model calls are required.

```sh
git clone https://github.com/D33Ai/gemini-deal-review.git
cd gemini-deal-review
python3 -m evals.run
```

To run the browser demo on macOS or Linux, install the application and test dependencies. Keep the server on loopback because the demo tokens are public.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
APP_MODE=offline DEAL_AUTH_MODE=synthetic uvicorn deal_review.api:create_app --factory --host 127.0.0.1 --port 8080 --no-access-log --no-proxy-headers
```

Open [localhost](http://127.0.0.1:8080) with `demo-north-full` to try all five benchmark loans. Select **Reset demo** and switch between `demo-north-limited` and `demo-south-reviewer` to compare the June `alder` records. Use `demo-north-empty` to see a reviewer with no assignments.

| Deal | What to try | What should happen |
| --- | --- | --- |
| Alder Court | Compare March and June | A signed amendment raises the floor from 1.20× to 1.30×. Unchanged income goes from $40,000 above the requirement to $60,000 below. |
| Quarry Row | Select June | Both displayed ratios read 1.25×. The $1 shortfall still triggers a warning. |
| Tide Market | Select March | A draft and a historical ratio cannot establish the current minimum. |
| Linden Point | Select March | Conflicting signed terms trigger manual review before any model call. |
| Canopy Hall | Select June | A seasonal floor requires human interpretation. |

### Analyst view

[![Alder Court offline review showing a $60,000 shortfall](docs/alder-1280.png)](docs/alder-1280.png)

[Mobile view](docs/alder-390.png)

## Google Cloud and limitations

The default local demo uses public synthetic identities and an in-memory
SQLite store per process. The opt-in shared-store prototype uses a single
durable file for local processes; it does not support distributed/cloud policy
storage. Real customer data would require a reviewed production permission
service and identity lifecycle. See [prototype limits](docs/shared-entitlements.md#limits--next-architecture-step).

The [Terraform configuration](infra/README.md) separates Cloud Run invocation access from the application's Google ID token check. Cloud mode expects an API client that supplies both credentials. The browser demo supports synthetic sign-in only.

No GCP deployment or live inference was performed for this upgrade. See the [operator guide](docs/operations.md) for the remaining checks. [Live model evaluation](evals/README.md#optional-live-evaluation) is opt-in and can incur charges.

Kellar A. Moore · D33 AI · Developed with AI coding assistance.
