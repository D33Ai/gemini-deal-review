# Persistent shared entitlement store (local prototype)

This synthetic-only extension to the December 19 access-control patch demonstrates
cross-process revocation using a single durable SQLite file. It is **not a cloud
or production authorization service**. No Terraform, financial inputs, model
adapter, gold labels or committed financial scorecard were changed.

![Shared entitlement architecture](shared-entitlement-architecture.svg)

## Use the prototype

Use the existing requirements and Python 3.12. Run both applications on the same
host and point them at the **same absolute file in a private local directory**.
Do not use NFS, network/shared mounts or independent container-local file copies;
the prototype requires normal SQLite filesystem locking and permissions.

```sh
python -m pip install -r requirements-dev.txt
umask 077
mkdir -p "$HOME/.local/share/gemini-deal-review"
export DEAL_ENTITLEMENT_DB="$HOME/.local/share/gemini-deal-review/synthetic.sqlite3"
python -m deal_review.entitlements init "$DEAL_ENTITLEMENT_DB"
export APP_MODE=offline DEAL_AUTH_MODE=synthetic
uvicorn deal_review.api:create_app --factory --host 127.0.0.1 --port 8080 --no-access-log --no-proxy-headers
```

In a second terminal, export the same three environment variables and run the
same server command on port 8081. With `demo-north-limited`, review
`alder` on June 30, 2026 on both instances before revocation. From another
trusted local terminal:

```sh
python -m deal_review.entitlements revoke "$HOME/.local/share/gemini-deal-review/synthetic.sqlite3" north-limited alder
```

Both workers' next catalog requests return an empty list for that principal;
both subsequent reviews return the same 404 as an unknown deal. Restart either
worker using the same path: the denial remains. `demo-north-full` and
`demo-south-reviewer` retain their separate Alder entitlements. The trusted CLI
is local, not a new HTTP admin API. Repeating revoke is idempotent. Repeating
init refuses the existing file rather than reseeding it.

Unset `DEAL_ENTITLEMENT_DB` only to use the original ephemeral demo; it is not a
recovery strategy. A configured empty path is rejected. A configured file that
is missing, incompatible, locked or corrupt does not fall back to demo grants.
Do not delete or reinitialize a policy file to recover a production entitlement.

## Invariants and failure behavior

- Bootstrap is explicit: prepare and seed a private temporary database in one
  transaction, close it, then atomically publish it without replacing an existing
  path. The file is never created or seeded by an app worker.
- File mode opens a fresh `mode=rw` connection per operation; it checks schema
  version and enables foreign keys. SQLite transactions serialize writes and
  revoke returns only after commit. A 250 ms SQLite lock wait is bounded per
  lock attempt. No cached allow decisions or process-local grant snapshots.
- Verified identity resolves to the enrolled tenant, and membership joins
  enrollment and deal on composite keys before any deal materialization.
  Tenant and deal are selected together, including where ID strings collide.
- Missing/unknown entitlements are 404 for review (empty assigned catalog when
  applicable); unauthenticated access remains 401. Policy-store failures yield
  a generic 503, no deal/evidence body, no model invocation and no-store headers.
  No SQL errors, private paths, principal or deal details are logged for outages.
  A failed administrative commit raises an error rather than reporting success.
- `/healthz` is intentionally **liveness only**; a 200 there does not prove the
  policy store is available. Use authenticated catalog/review probes for policy
  readiness in this prototype.
- Revocation is defined at the committed transaction / fresh lookup boundary.
  An already authorized request can complete, and a previously delivered
  response cannot be recalled. There is no cancellation or retroactive erasure.

## Limits / next architecture step

Both workers share an OS-controlled file on one host; this is not multi-host
high availability, an independently operated policy service or cloud storage.
File/directory ACLs and trusted local operators are assumed. Restoring an old
backup could restore old permissions; the prototype does not provide rollback
protection. Database loss cannot be recovered without a trusted backup and
reconciliation of revocations. There is no real provisioning, audit history,
database RLS, replication, identity lifecycle, disaster recovery, load test or
distributed consistency SLA. Cloud mode cannot select this file-backed
prototype; the pre-existing cloud example remains explicitly synthetic.
A production implementation should use a transactional shared service (for
example managed PostgreSQL with tenant constraints/RLS, scoped roles, audited
policy changes, revocation reconciliation and health/failure monitoring), then
run real cross-host and identity-provider tests before deployment.

## Reproduce verification

```sh
python -m unittest tests.test_shared_entitlements -v
python -m unittest discover -s tests -v
python -m evals.run --json > report.json
diff -u evals/offline.json report.json
```

See [local verification results](shared-entitlement-verification.md) for the
actual run, its scope, versioned base, and remaining unverified claims.
