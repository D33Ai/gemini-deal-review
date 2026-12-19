# Cloud Run deployment

This root module provisions a synthetic reference in a **dedicated Google Cloud project**. Application identity and tenant/deal entitlements are a second boundary. The container includes all synthetic fixtures; use separate projects or a durable storage-level tenant boundary for real trust separation. The updated Google mode and plan assertions have not been cloud-validated.

## Access and operating limits

| Identity | Grant | What to check |
| --- | --- | --- |
| Named users, groups or service accounts | `roles/run.invoker` on this service | This module manages the direct binding for that role. Check group membership and inherited IAM grants separately. |
| Dedicated Cloud Run runtime | Custom project role containing only `aiplatform.endpoints.predict` | This permission can cover other eligible prediction endpoints in the project. Model selection in application configuration is a separate control. |
| Deployment operator | Supplied outside this module | Needs permission to enable APIs, create the runtime identity and role, bind project and service IAM, deploy Cloud Run, read the image and act as the runtime identity. |

Cloud Run accepts HTTPS traffic from the internet and enforces its IAM invocation check. The runtime uses the attached service account. No service account keys are created. The default Vertex location is `global`. Choose `us-central1` only with a supported model and review regional processing requirements before any use beyond this synthetic example.

Each revision can scale from zero to two instances with four concurrent requests per instance and a 60-second request timeout. These settings are not a spending cap. Set billing alerts and review prediction quotas before a paid test.

## Check without deploying

Use Terraform 1.9 or newer in the 1.x series. From this directory, run

```sh
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
terraform test
```

Initialization downloads the Google provider. The tests use a mock provider and plan-only runs. They inspect the direct invoker binding, custom permissions, revision limits and image reference, and reject broad principals, mutable tags and cross-project images. They cannot verify the effective IAM policy, image availability or a live Gemini response.

## Optional deployment

1. Use a dedicated, billing-enabled project with the Service Usage API available. Push a reviewed Linux x86-64 image to Artifact Registry in that project. Record the immutable digest. The registry and container build are prerequisites.
2. Configure Application Default Credentials for the deployment operator. The module defaults to local state. For team use, configure a protected remote backend first. Keep state, saved plans and populated variable files out of Git. Review the provider lock file produced during initialization.
3. Copy `terraform.tfvars.example` to `terraform.tfvars`. Replace the placeholders with your project, image digest, available Gemini model ID and named reviewers plus the expected application token audience and explicit verified subject mapping. Check that the project has no preexisting service or identity with this module's names.
4. Run `terraform init` and `terraform plan -out=review.tfplan`. Inspect resource changes and all IAM grants. An approved `terraform apply review.tfplan` creates billable resources. IAM grants can take time to propagate.
5. Read the base URL with `terraform output -raw service_url`. Verify that an unauthenticated request is denied and an approved principal can reach the service using a Google-signed ID token. For a service account, set its token audience to the base URL. That only tests service invocation. App API calls also require the separate signed application token; see [the access acceptance plan](../docs/access-control.md#cloud-design--not-deployed-or-cloud-tested). Avoid printing tokens in logs.

For teardown, review `terraform plan -destroy` before running `terraform destroy`. This demo allows deletion of its Cloud Run service. Enabled APIs, the preexisting registry and its images remain. Google Cloud may reserve a deleted custom role name during its recovery window.

[Cloud Run access](https://cloud.google.com/run/docs/securing/managing-access) · [Vertex AI prompt permissions](https://cloud.google.com/vertex-ai/generative-ai/docs/access-control) · [Cloud Run provider schema](https://registry.terraform.io/providers/hashicorp/google/latest/docs/resources/cloud_run_v2_service) · [Terraform mock providers](https://developer.hashicorp.com/terraform/language/tests/mocking)
