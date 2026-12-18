variable "project_id" {
  type        = string
  description = "Dedicated Google Cloud project ID for this deployment."
  nullable    = false

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "Use a 6-30 character Google Cloud project ID."
  }
}

variable "image" {
  type        = string
  description = "Existing Artifact Registry image pinned to a digest in this project."
  nullable    = false

  validation {
    condition = (
      can(regex("^[a-z][a-z0-9-]*-docker[.]pkg[.]dev/[a-z0-9-]+/[a-z0-9-]+/[a-z0-9._-]+(/[a-z0-9._-]+)*@sha256:[a-f0-9]{64}$", var.image)) &&
      try(split("/", var.image)[1], "") == var.project_id
    )
    error_message = "Supply a same-project Artifact Registry image URL with a SHA-256 digest instead of a tag."
  }
}

variable "gemini_model" {
  type        = string
  description = "Published Gemini model ID supported by the selected location."
  nullable    = false

  validation {
    condition     = can(regex("^gemini-[a-z0-9][a-z0-9.-]{0,119}$", var.gemini_model))
    error_message = "Supply a Gemini publisher model ID, without a URL or path."
  }
}

variable "invokers" {
  type        = set(string)
  description = "Explicit users, groups or service accounts allowed to call this service."
  nullable    = false

  validation {
    condition = length(var.invokers) > 0 && alltrue([
      for principal in var.invokers :
      can(regex("^(user|group|serviceAccount):[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+[.][A-Za-z]{2,}$", principal))
    ])
    error_message = "Provide one or more named user:, group: or serviceAccount: email principals."
  }
}

variable "region" {
  type        = string
  description = "Cloud Run service region."
  default     = "us-central1"
  nullable    = false

  validation {
    condition     = can(regex("^[a-z]+-[a-z]+[0-9]+$", var.region))
    error_message = "Use a Cloud Run region, such as us-central1."
  }
}

variable "vertex_location" {
  type        = string
  description = "Vertex AI inference location. The global endpoint has no regional processing guarantee."
  default     = "global"
  nullable    = false

  validation {
    condition     = contains(["global", "us-central1"], var.vertex_location)
    error_message = "The adapter supports global and us-central1."
  }
}
