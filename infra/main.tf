terraform {
  required_version = ">= 1.9.0, < 2.0.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "= 7.46.2"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# One deployment per dedicated project. Keep previously enabled APIs on teardown.
resource "google_project_service" "api" {
  for_each = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "run.googleapis.com",
  ])

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "runtime" {
  project      = var.project_id
  account_id   = "deal-review-runtime"
  display_name = "Deal review Cloud Run runtime"

  depends_on = [google_project_service.api]
}

resource "google_project_iam_custom_role" "predict" {
  project     = var.project_id
  role_id     = "dealReviewPredict"
  title       = "Deal review prediction"
  description = "Allow prompt requests using Vertex AI in this project."
  permissions = ["aiplatform.endpoints.predict"]

  depends_on = [google_project_service.api]
}

resource "google_project_iam_member" "runtime" {
  project = var.project_id
  role    = google_project_iam_custom_role.predict.name
  member  = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_cloud_run_v2_service" "review" {
  project  = var.project_id
  name     = "gemini-deal-review"
  location = var.region

  # Reachable over HTTPS. Cloud Run checks identity before forwarding requests.
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = false
  deletion_protection  = false

  template {
    service_account                  = google_service_account.runtime.email
    timeout                          = "60s"
    max_instance_request_concurrency = 4

    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }

    containers {
      image = var.image

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle = true
      }

      env {
        name  = "APP_MODE"
        value = "vertex"
      }
      env {
        name  = "DEAL_AUTH_MODE"
        value = "google"
      }
      env {
        name  = "DEAL_IDENTITY_AUDIENCE"
        value = var.deal_identity_audience
      }
      env {
        name  = "DEAL_IDENTITY_SUBJECTS_JSON"
        value = jsonencode(var.deal_identity_subjects)
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "VERTEX_LOCATION"
        value = var.vertex_location
      }
      env {
        name  = "GEMINI_MODEL"
        value = var.gemini_model
      }
    }
  }

  depends_on = [google_project_iam_member.runtime]
}

# Own the direct service-level invoker binding. Project and ancestor grants still apply.
resource "google_cloud_run_v2_service_iam_binding" "reviewers" {
  project  = var.project_id
  location = google_cloud_run_v2_service.review.location
  name     = google_cloud_run_v2_service.review.name
  role     = "roles/run.invoker"
  members  = var.invokers
}

output "service_url" {
  description = "HTTPS audience and base URL for authorized callers."
  value       = google_cloud_run_v2_service.review.uri
}

output "runtime_email" {
  description = "Identity used by Cloud Run to request predictions."
  value       = google_service_account.runtime.email
}
