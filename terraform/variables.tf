variable "project_id" {
  description = "Google Cloud project ID."
  type        = string
}

variable "region" {
  description = "Google Cloud region."
  type        = string
  default     = "us-central1"
}

variable "zone" {
  description = "Google Cloud zone for all three VMs."
  type        = string
  default     = "us-central1-a"
}

variable "repo_url" {
  description = "Git repository URL containing the application."
  type        = string

  validation {
    condition     = startswith(var.repo_url, "https://") && !strcontains(var.repo_url, "'")
    error_message = "repo_url must be a public HTTPS URL without single quotes."
  }
}

variable "machine_type" {
  description = "Compute Engine machine type used for each tier."
  type        = string
  default     = "e2-micro"
}

variable "db_password" {
  description = "PostgreSQL password; use a random alphanumeric value of at least 16 characters."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{16,}$", var.db_password))
    error_message = "db_password must be at least 16 characters and contain only letters, numbers, underscores, or hyphens."
  }
}

variable "secret_key" {
  description = "Flask session signing key; use a long random value."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{32,}$", var.secret_key))
    error_message = "secret_key must be at least 32 characters and contain only letters, numbers, underscores, or hyphens."
  }
}

variable "paper_provider" {
  description = "Registered paper-provider name for the Flask app."
  type        = string
  default     = "arxiv"

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]+$", var.paper_provider))
    error_message = "paper_provider may contain only letters, numbers, underscores, and hyphens."
  }
}
