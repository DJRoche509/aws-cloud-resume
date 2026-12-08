output "ses_identity_arn" {
  description = "Verified SES domain identity ARN for the backend's restricted send permission."
  value       = aws_ses_domain_identity.party.arn
}

output "feedback_topic_arn" {
  description = "SNS topic receiving SES bounce and complaint notifications."
  value       = aws_sns_topic.feedback.arn
}
