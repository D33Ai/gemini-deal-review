# Gemini Deal Review — persistent entitlement verification

**Verified 2026-12-19 · synthetic records only · no GCP deployment**

Base: `cffbceb18417a6bba7a97c80eded4d169cc8cb25` (published December 19
README / authorization baseline). Validation ran locally in Linux with Python
3.12.16, SQLite 3.55.0, the repository's exact pinned
`requirements-dev.txt` dependencies (FastAPI 0.168.3, HTTPX 0.28.1);
`pip check` passed. No live model, cloud credentials or external customer
records were used. The existing Google transport contract uses stubbed HTTP.

## Verified results

| Check | Observed |
|---|---:|
| Original base, pinned dependencies | 43/43 passed |
| Extended Python suite, pinned dependencies | **61/61 passed**, 0 skipped |
| New persistent-store suite | **18/18 passed** |
| Offline exact financial reports | **12/12** |
| All gold financial cases through persistent authenticated HTTP path | **12/12** |
| False clearances | **0** |
| Selector decisions / abstentions before verification | 9/10 (unchanged) |
| Offline scorecard against committed and original base scorecard | **Byte-identical** |

SHA-256 of all three scorecards:
`e5a53dfd299a736f06ba1dae8a39e85c05e6f563dac6fc41b528cb01a338a456`.

North Alder still yields AC-03 with -$60,000 headroom; South Alder still yields
SA-01 with +$200,000. Quarry Row still flags the $1 deficit despite displayed
ratios matching. Canopy Hall's ambiguous evidence still goes to manual review.
Finance, fixture, identity, model adapter, and gold-label files are unchanged.

## Acceptance coverage

| Scenario | Assertion |
|---|---|
| Independent app instances | Revocation by A is denied on B's next lookup; both catalogs are empty for the revoked reviewer. |
| Independent OS processes | Two concurrently alive spawned Python processes with separate FastAPI TestClients/stores initially allow North Limited. A third process runs trusted CLI revoke. Both deny next reviews (404, zero selector calls), hide catalog data, and keep North Full / South Reviewer entitled. |
| Restart | Both original processes exit; a fresh process on the same DB still denies North Limited. No seed-on-start. |
| Concurrent bootstrap | Exactly one explicit init wins; the other refuses to overwrite; complete fixture catalog exists. |
| Failed bootstrap | No visible partial database or temporary leftover. |
| Reinitialization | CLI init refuses existing path; DB bytes and revocation remain unchanged. |
| Concurrent revocations | Two independent stores commit different removals without losing either; unaffected grants survive. |
| Missing DB at startup | Authenticated catalog and review return generic 503, no materialization/selector invocation or automatic file creation; CLI revoke fails. |
| File disappears after committed revoke | Generic 503; restoring that same file preserves denial, never reseeds. |
| Corrupt file | Generic 503 and no selector call. |
| Schema version mismatch | Generic 503 and no selector call. |
| Missing membership table | Generic 503 and no selector call. |
| Exclusive database lock | Generic 503 and failed revoke, then recover normally after lock releases. |
| Failed write commit | Reader transaction blocks commit; revoke raises, rolls back and can subsequently be retried successfully. |
| Tenant isolation and duplicate IDs | North/South use distinct catalogs, financials and evidence packets; cross-tenant, unknown date, no grant and SQL-metacharacter requests are denied. |
| Foreign-key constraints | Cross-tenant membership insert rejected with enforcement enabled. |
| Defense in depth | Even an externally inserted wrong-tenant membership (constraints deliberately disabled in the test) cannot join to the principal's enrollment. |
| Configuration boundary | Explicit empty/in-memory path and selecting shared mode under mocked Cloud Run rejected. |
| Financial regression | All 12 original gold cases tested via persistent HTTP API, including citation, decision, numerical fields and expected selector invocation count. |

The independent-process tests exercise the ASGI HTTP boundary via TestClient
in each spawned process, not remote hosts or external traffic. Database
outage probes use real filesystem and SQLite changes/locks, not just mocked
lookup failures.

## Reproduce

```sh
python -m pip install --only-binary=:all: -r requirements-dev.txt
python -m pip check
python -m unittest tests.test_shared_entitlements -v
python -m unittest discover -s tests -v
python -m evals.run --json > report.json
cmp evals/offline.json report.json
sha256sum evals/offline.json report.json
```

Actual suite summaries:

```
Original pinned:  Ran 43 tests in 0.420s — OK
New tests:        Ran 18 tests in 2.478s — OK
Extended pinned:  Ran 61 tests in 2.873s — OK
cmp:              exit 0, both comparisons
```

## Scope / limitations

The durable prototype is intentionally opt-in and restricted to local offline
synthetic auth. Unconfigured app instances retain the legacy ephemeral demo.
This proves same-host independent-process behavior and graceful database
failure handling, not multi-host replication, recovery from stale backups,
physical tenant isolation, audit/compliance, or in-flight request cancellation.
Production use needs a reviewed transactional service, operational controls,
identity lifecycle, and deployment/acceptance testing. Terraform, browser UI,
live Gemini and effective GCP IAM were not re-run against a deployed service;
none was deployed or modified here. GitHub CI results, if any, are separate
from these reproducible local results.
