output "deploy_role_arn" {
  description = "Set this as the GitHub Environment variable GRAD_PARTY_DEPLOY_ROLE_ARN."
  value       = aws_iam_role.github_deploy.arn
}

output "aws_region" {
  description = "Set this as the GitHub Environment variable GRAD_PARTY_AWS_REGION."
  value       = var.aws_region
}

output "site_bucket_name" {
  description = "Set this as the GitHub Environment variable GRAD_PARTY_S3_BUCKET."
  value       = var.site_bucket_name
}

output "cloudfront_distribution_id" {
  description = "Set this as the GitHub Environment variable GRAD_PARTY_CLOUDFRONT_DISTRIBUTION_ID."
  value       = var.cloudfront_distribution_id
}