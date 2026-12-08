output "venue_parameter_name" {
  description = "Name of the Terraform-managed venue parameter."
  value       = aws_ssm_parameter.venue.name
}

output "venue_parameter_arn" {
  description = "ARN of the venue parameter; contains no plaintext value."
  value       = aws_ssm_parameter.venue.arn
}

output "venue_parameter_version" {
  description = "Configured write-only value version; increment to update the value."
  value       = aws_ssm_parameter.venue.value_wo_version
}