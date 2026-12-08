variable "aws_region" {
  description = "SES region for the graduation-party sender identity."
  type        = string
  default     = "us-east-2"
}

variable "ses_domain" {
  description = "Public domain to verify for graduation-party email."
  type        = string
  default     = "jdroche.com"

  validation {
    condition     = can(regex("^[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$", var.ses_domain))
    error_message = "ses_domain must be a valid DNS domain."
  }
}
