variable "aws_region" {
  description = "AWS region for the temporary RSVP API and data."
  type        = string
  default     = "us-east-2"
}

variable "allowed_origin" {
  description = "Exact HTTPS origin serving the graduation party page."
  type        = string
  default     = "https://resume.jdroche.com"

  validation {
    condition     = startswith(var.allowed_origin, "https://") && !endswith(var.allowed_origin, "/")
    error_message = "allowed_origin must be an HTTPS origin without a trailing slash."
  }
}

variable "ses_from_email" {
  description = "Verified SES sender identity used for RSVP confirmations."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.ses_from_email))
    error_message = "ses_from_email must be a valid email address verified with SES."
  }
}

variable "venue_parameter_name" {
  description = "Name of the pre-created SSM SecureString containing the full venue address."
  type        = string
  default     = "/grad-party/venue/full-address"
}

variable "venue_release_at_utc" {
  description = "RFC3339 UTC instant when the venue endpoint may reveal the street address."
  type        = string
  default     = "2027-01-08T00:00:00Z"

  validation {
    condition     = can(timecmp(var.venue_release_at_utc, "2027-01-08T00:00:00Z"))
    error_message = "venue_release_at_utc must be an RFC3339 timestamp."
  }
}

variable "pre_release_location" {
  description = "Public location text returned before the full-address release."
  type        = string
  default     = "North Bethesda, MD"
}

variable "lambda_timeout_seconds" {
  description = "Lambda timeout in seconds."
  type        = number
  default     = 15
}
