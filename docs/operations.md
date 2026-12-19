# Operator guide

## Deployment boundary

The [shared entitlement-store prototype](shared-entitlements.md) is local and
synthetic only. It is not enabled by Terraform or in Cloud Run; the existing
cloud example below is unchanged. Do not treat local SQLite as a distributed
authorization service.

Each service contains fictional records in two synthetic tenants. An authorized
Cloud Run invoker still needs an independently verified application identity.
A server-side entitlement join restricts catalog metadata, financial periods and
evidence to assigned tenant/deal keys. The process-local synthetic policy store is
not a durable cloud authorization system. Do not replace fixtures with client data.
See [access control](access-control.md) for the exact policy, access matrix and limitations.

The HTTP application accepts only a deal ID and listed date. It rejects free-form
prompts, user-supplied amounts, role overrides, repeated JSON keys and large
payloads. Missing application identity is 401; unentitled and unknown records
return the same 404. Keep the synthetic local server on loopback.

## Build and deploy deliberately

The public CI runs with read-only repository permissions. It has no Google credentials and never calls Terraform apply. Cloud deployment and live inference can incur charges.

1. Choose a dedicated billing-enabled test project, a Docker repository in Artifact Registry, and a Gemini model that supports structured output in the selected location. Check quotas and billing alerts. Confirm that the image publisher can push to that repository. Keep the publisher separate from the runtime.
2. Authenticate the Docker client for the registry. Set `PROJECT_ID`, `REGION`, `REGISTRY` (repository name) and `REVISION` (reviewed commit) locally. From the checked-out revision, build and push an image.

```sh
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REGISTRY}/gemini-deal-review"
gcloud auth configure-docker "${REGION}-docker.pkg.dev"
docker buildx build --platform linux/amd64 --tag "$IMAGE:$REVISION" --push .
gcloud artifacts docker images describe "$IMAGE:$REVISION" --format='value(image_summary.fully_qualified_digest)'
```

3. Follow the [Terraform runbook](../infra/README.md) with the digest, an explicit model ID and named invokers. Inspect the plan for the exact service account, custom role, project, location and service-level binding. Review inherited permissions. Store state and plans outside the repository. Require human approval before applying a reviewed plan.
4. Configure the explicit application audience and verified subject mapping in
the Terraform inputs. The cloud browser SSO flow is not implemented; use a reviewed
HTTPS API client with a Cloud Run invocation credential in `Authorization` and an
independently verified app ID token in `X-Deal-Identity`. Do not paste live tokens
into a demo page or store them in source. Run the [cloud acceptance plan](access-control.md#cloud-design--not-deployed-or-cloud-tested)
before promotion.

## Acceptance checklist for a live environment

| Probe | Expected observation |
| --- | --- |
| No token, or a valid caller outside the permitted set | Request denied before application execution |
| Approved caller, GET /healthz | 200, mode vertex. This checks the process only. |
| IAM-approved caller without valid app identity, GET /api/catalog | 401, no deal metadata |
| Authenticated limited reviewer requests a deal outside their membership | 404, no model call |
| North and south reviewers both request alder / June | Distinct source and financial result (AC-03 versus SA-01) |
| Unknown deal, POST /api/review | 404 without a model call |
| Linden Point, March | Conflicting signed terms. Manual review without a model call. |
| Quarry Row, June | Verified QR-02 and a one-dollar shortfall, even though both displayed ratios are 1.25× |
| Upstream block or unsupported response | 502, generic error and no automatic replay |

Run the [model evaluation](../evals/README.md) separately. It exercises the adapter using local credentials. It cannot demonstrate correct service IAM. Before promotion, check both the deployed smoke tests and the model scorecard. Retain the revision, image digest, location, exact model ID, date and scorecard in the release record.

## Failure handling

- **401 or 403 before the app.** Check the caller identity, token audience, service binding and any inherited roles. Keep the invoker check enabled.
- **502 from review.** Verify service identity, model availability, prediction permission, quotas, response schema and upstream latency. Do not replay a timed-out request automatically. The original prediction may already be billable.
- **Unexpected change in outcomes.** Compare the same snapshot, effective clause, source ID and model choice. A valid quote can still be irrelevant. Keep the case in human review while investigating.
- **Rollback.** Restore the last reviewed image digest and model configuration through Terraform. Check the plan, then repeat the authenticated probes. If the provider is unavailable, suspend use instead of changing the service to baseline mode.

The process-local entitlement store is not a durable authorization/audit service. Application logs include a generated review ID for completed requests, mode, disposition and elapsed time. The application omits prompts, raw response bodies and financial inputs from logs. Platform access logs are separate. Repeated submissions are independent and may each cost money. This reference lacks end-user quotas, a durable execution ledger, idempotent billing and a production audit store. Add those controls before putting real workflows behind it.

[Registry authentication](https://cloud.google.com/artifact-registry/docs/docker/authentication) · [Model locations](https://cloud.google.com/vertex-ai/generative-ai/docs/learn/locations) · [Service identity](https://cloud.google.com/run/docs/securing/service-identity)
