output "api_base_url" {
  description = "Public API base URL to set in website/grad-party/config.js."
  value       = aws_apigatewayv2_api.rsvp.api_endpoint
}

output "rsvp_table_name" {
  description = "Private DynamoDB table name for invite seeding and administrative review."
  value       = aws_dynamodb_table.rsvps.name
}

output "venue_parameter_name" {
  description = "Terraform-managed SSM SecureString containing the full venue address."
  value       = var.venue_parameter_name
}
