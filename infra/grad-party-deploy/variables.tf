variable "aws_region" {
  description = "Region used for the party deployment IAM role."
  type        = string
  default     = "us-east-2"
}

variable "site_bucket_name" {
  description = "Existing static-site bucket; this root does not manage the bucket."
  type        = string
  default     = "david-resume-bucket"
}

variable "site_prefix" {
  description = "Only this existing bucket prefix may be updated by the deployment role."
  type        = string
  default     = "grad-party"

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]*$", var.site_prefix))
    error_message = "site_prefix must be a simple path segment without slashes."
  }
}

variable "cloudfront_distribution_id" {
  description = "Existing distribution ID for narrowly scoped cache invalidations."
  type        = string
  default     = "E2HLKB07HA2J79"
}