mock_provider "google" {}

variables {
  project_id   = "example-deals-123"
  image        = "us-central1-docker.pkg.dev/example-deals-123/demos/review@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  gemini_model = "gemini-test"
  invokers     = ["group:reviewers@example.com"]
}

run "reviewer_and_runtime_boundaries" {
  command = plan

  assert {
    condition = (
      google_cloud_run_v2_service.review.invoker_iam_disabled == false &&
      google_cloud_run_v2_service_iam_binding.reviewers.role == "roles/run.invoker" &&
      toset(google_cloud_run_v2_service_iam_binding.reviewers.members) == toset(["group:reviewers@example.com"])
    )
    error_message = "Require the IAM check and the exact set of authorized service invokers."
  }

  assert {
    condition     = toset(google_project_iam_custom_role.predict.permissions) == toset(["aiplatform.endpoints.predict"])
    error_message = "The custom role must grant only Vertex AI prediction."
  }

  assert {
    condition = (
      google_cloud_run_v2_service.review.template[0].containers[0].image == var.image &&
      google_cloud_run_v2_service.review.template[0].scaling[0].max_instance_count == 2 &&
      google_cloud_run_v2_service.review.template[0].max_instance_request_concurrency == 4
    )
    error_message = "Preserve the pinned image and revision limits."
  }
}

run "reject_broad_invokers" {
  command = plan

  variables {
    invokers = ["group:reviewers@example.com", "allAuthenticatedUsers", "allUsers"]
  }

  expect_failures = [var.invokers]
}

run "reject_mutable_image" {
  command = plan

  variables {
    image = "us-central1-docker.pkg.dev/example-deals-123/demos/review:latest"
  }

  expect_failures = [var.image]
}

run "reject_cross_project_image" {
  command = plan

  variables {
    image = "us-central1-docker.pkg.dev/other-project/demos/review@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }

  expect_failures = [var.image]
}
