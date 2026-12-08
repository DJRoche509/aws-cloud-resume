data "aws_caller_identity" "current" {}

data "aws_route53_zone" "domain" {
  name         = "${var.ses_domain}."
  private_zone = false
}

locals {
  identity_arn = "arn:aws:ses:${var.aws_region}:${data.aws_caller_identity.current.account_id}:identity/${var.ses_domain}"
}

resource "aws_ses_domain_identity" "party" {
  domain = var.ses_domain
}

resource "aws_route53_record" "ses_verification" {
  zone_id = data.aws_route53_zone.domain.zone_id
  name    = "_amazonses.${var.ses_domain}"
  type    = "TXT"
  ttl     = 600
  records = [aws_ses_domain_identity.party.verification_token]
}

resource "aws_ses_domain_identity_verification" "party" {
  domain = aws_ses_domain_identity.party.domain

  depends_on = [aws_route53_record.ses_verification]
}

resource "aws_ses_domain_dkim" "party" {
  domain = aws_ses_domain_identity.party.domain
}

resource "aws_route53_record" "ses_dkim" {
  count   = 3
  zone_id = data.aws_route53_zone.domain.zone_id
  name    = "${aws_ses_domain_dkim.party.dkim_tokens[count.index]}._domainkey.${var.ses_domain}"
  type    = "CNAME"
  ttl     = 600
  records = ["${aws_ses_domain_dkim.party.dkim_tokens[count.index]}.dkim.amazonses.com."]
}

resource "aws_sns_topic" "feedback" {
  name = "grad-party-ses-feedback"

  tags = {
    Project = "grad-party"
  }
}

resource "aws_sns_topic_policy" "feedback" {
  arn = aws_sns_topic.feedback.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowSesFeedbackForVerifiedPartyDomain"
      Effect    = "Allow"
      Principal = { Service = "ses.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.feedback.arn
      Condition = {
        StringEquals = {
          "AWS:SourceAccount" = data.aws_caller_identity.current.account_id
        }
        ArnEquals = {
          "AWS:SourceArn" = local.identity_arn
        }
      }
    }]
  })
}

resource "aws_ses_identity_notification_topic" "bounce" {
  identity                 = aws_ses_domain_identity.party.domain
  notification_type        = "Bounce"
  topic_arn                = aws_sns_topic.feedback.arn
  include_original_headers = false

  depends_on = [
    aws_ses_domain_identity_verification.party,
    aws_sns_topic_policy.feedback
  ]
}

resource "aws_ses_identity_notification_topic" "complaint" {
  identity                 = aws_ses_domain_identity.party.domain
  notification_type        = "Complaint"
  topic_arn                = aws_sns_topic.feedback.arn
  include_original_headers = false

  depends_on = [
    aws_ses_domain_identity_verification.party,
    aws_sns_topic_policy.feedback
  ]
}
