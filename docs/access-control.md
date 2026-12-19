# Deal-level authorization and tenant isolation (synthetic reference)

**December 19 follow-up:** an opt-in [persistent local prototype](shared-entitlements.md)
demonstrates shared revocations across independent processes. The default demo
and original cloud example described below are still process-local.

**Do not deploy with client records.** This patch implements application-level access
checks, in addition to (not in place of) the existing Cloud Run IAM gate.
The application uses a process-local SQLite policy store and immutable fictional
records. It does not provide physical tenant separation or a production identity lifecycle.

## Policy and flow

Adapted from [Lease Evidence Retrieval](https://github.com/D33Ai/lease-evidence-retrieval/blob/main/retrieval.py)
(blob `698a4bdce38c9bd56a08f870b913cfeab92d2544`): join a trusted reader's
membership to the workspace and asset *before* ranking or returning evidence.
The deal implementation resolves a verified principal to an enrollment and joins
membership and deal on **both tenant and deal ID**. Every catalog and review
request reads membership again. No client-provided tenant or role is trusted.
The two record types (financial periods and clauses) inherit the same deal ACL.
There is no separate clause-level audience policy. Existing signed/effective date
selection, tie handling, citation validation and Decimal financial rules are unchanged.
No lexical pre-ranking was added: that could remove coverage conflicts or alter the
12-case financial regression. No global catalog or review helper is reachable via HTTP.

```mermaid
flowchart LR
  U[Caller] --> I[Application identity]
  IAM[Cloud Run IAM - cloud only] -.-> I
  I -->|Verified subject| P[Principal enrollment]
  I -->|Invalid| DENY[401 - no data]
  P --> J[SQL membership JOIN on tenant and deal]
  J -->|No entitlement| D[404 - unknown or denied]
  J -->|Allowed| S[Scoped financials and signed evidence]
  J -->|Catalog| C[Assigned metadata only]
  S --> F[Active clauses and conflict check]
  F --> G[Baseline or Gemini selector]
  G --> V[Exact citation and wording check]
  V --> R[Deterministic financial policy]
  F -->|Conflict or invalid debt| H[Manual review]
  R --> X[Cited result]
```

### Synthetic access matrix

| Token (public demo only) | Tenant | Assigned IDs |
| --- | --- | --- |
| `demo-north-full` | north | alder, quarry, tide, linden, canopy |
| `demo-north-limited` | north | alder |
| `demo-south-reviewer` | south | alder, cedar |
| `demo-north-empty` | north | none |

Both tenants have an `alder` record: north June returns AC-03 and -$60,000;
south June returns SA-01 and +$200,000. South has no March period; never
substitute the north record. All identities, names and amounts are fictional.

## Local use

Use Python 3.12 and the original dependencies, then explicitly start the synthetic
offline profile (loopback only):

```sh
python -m pip install -r requirements-dev.txt
APP_MODE=offline DEAL_AUTH_MODE=synthetic uvicorn deal_review.api:create_app --factory --host 127.0.0.1 --port 8080 --no-proxy-headers --no-access-log
```

Open http://127.0.0.1:8080, enter a public synthetic token above, and select **Open
workspace**. Reset demo to try another identity. The token is held in page memory
and is not an identity proof for real users. Do not expose synthetic authentication
on a public network or reuse this token mechanism with real data.

```sh
curl -s http://127.0.0.1:8080/api/catalog -H 'X-Deal-Identity: Bearer demo-north-limited'
curl -s http://127.0.0.1:8080/api/review \
  -H 'X-Deal-Identity: Bearer demo-south-reviewer' -H 'Content-Type: application/json' \
  -d '{"deal_id":"alder","as_of":"2026-06-30"}'
```

Invalid/missing app identity returns 401. Valid identity with no membership or an
unknown deal/date gets the same generic 404; catalog returns an empty list for a
known user with no grants. Request body remains deal_id and as_of only. Identity
is never accepted from query parameters, role/tenant headers or unsigned claims.
Responses remain no-store. Revocation is internal to the synthetic store and takes
effect on the next request to that instance; an already authorized request can finish.

## Automated checks (no credentials)

```sh
python -m unittest discover -s tests -v
python -m evals.run
python -m evals.run --json > report.json
diff -u evals/offline.json report.json
```

The existing CI discovery runs access tests automatically. The original finance
labels, fixtures and committed scorecard are unchanged. The access tests also
exercise all 12 labelled cases via the authenticated HTTP path, using north-full.
New tests cover same-tenant denial, cross-tenant denial, duplicate IDs, no grants,
invalid and duplicate auth headers, forged scope, SQL metacharacters, revocation,
concurrent requests, model packet contents and cross-tenant fabricated citations.
Google verification is mocked; a mock is not evidence of a working cloud identity provider.

## Cloud design — not deployed or cloud-tested

Cloud Run IAM admits callers to the service. Application Google mode requires an
independent Google-signed ID token in `X-Deal-Identity: Bearer <token>` with the
configured app audience, verified by google-auth. A separately recognized Cloud Run
invoker token can be sent in `Authorization`. Invoker status, forwarded emails and
role claims confer no record access. The trusted server configuration maps the
verified, stable Google subject to exactly one synthetic enrollment.
Use the actual signed token, not a decoded payload. See the
[Google verification guide](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)
and [Cloud Run service authentication](https://cloud.google.com/run/docs/authenticating/service-to-service).
The application does not implement a browser Google sign-in flow; cloud mode is
API-client oriented until a reviewed SSO or trusted gateway is integrated.

Terraform now requires an explicit `deal_identity_audience` and
`deal_identity_subjects` (map of known subjects to distinct synthetic enrollments).
It preserves named invokers and runtime prediction-only IAM. The patch adds mock
plan assertions, but those are not assurance about a deployed configuration.
Cloud Run mode cannot fall back to synthetic auth or baseline inference. No
credentials, tokens, billing or deployments are included in the patch.

Before any live promotion: test real valid, tampered, expired, wrong-issuer and
wrong-audience tokens; verify IAM denials and inherited group grants; check real
authorized and unentitled requests with two test identities and a shared deal ID;
prove denied requests have zero Vertex invocations; test actual prompt scope and
citations; inspect effective service/runtime IAM, audit policy, regional processing
and cost. Never put credentials in request logs or fixtures.

For real records, replace the process-local policy/data store with a durable,
transactional policy/data service enforcing tenant and deal keys at storage level
(e.g. database RLS or segregated stores); implement membership provisioning and
revocation across workers, an audited identity lifecycle, safe error monitoring,
rate quotas, production audit trails and cross-instance acceptance. Re-evaluate
in-flight revocation semantics. This patch does not certify any of these.
