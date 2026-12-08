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
  description = "Sender address under the verified SES domain identity."
  type        = string

  validation {
    condition = (
      can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.ses_from_email)) &&
      endswith(lower(var.ses_from_email), "@${lower(var.ses_domain)}")
    )
    error_message = "ses_from_email must be a valid address under ses_domain."
  }
}

variable "ses_domain" {
  description = "Verified SES domain identity used for RSVP email."
  type        = string
  default     = "jdroche.com"

  validation {
    condition     = can(regex("^[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$", var.ses_domain))
    error_message = "ses_domain must be a valid DNS domain."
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
  default     = "2027-01-01T00:00:00Z"

  validation {
    condition     = can(timecmp(var.venue_release_at_utc, "2027-01-01T00:00:00Z"))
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
