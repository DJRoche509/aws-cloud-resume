variable "aws_region" {
  description = "Region for the temporary venue parameter."
  type        = string
  default     = "us-east-2"
}

variable "venue_parameter_name" {
  description = "SSM parameter name for the full venue address."
  type        = string
  default     = "/grad-party/venue/full-address"
}

variable "venue_address" {
  description = "Full venue address, supplied only during the Terraform operation."
  type        = string
  sensitive   = true
  ephemeral   = true
}

variable "venue_parameter_version" {
  description = "Increment this when intentionally replacing the write-only parameter value."
  type        = number
  default     = 1

  validation {
    condition     = var.venue_parameter_version >= 1 && floor(var.venue_parameter_version) == var.venue_parameter_version
    error_message = "venue_parameter_version must be a positive integer."
  }
}