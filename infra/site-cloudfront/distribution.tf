# __generated__ by Terraform
# Please review these resources and move them into your main configuration files.

# __generated__ by Terraform from "E2HLKB07HA2J79"
resource "aws_cloudfront_distribution" "resume_site" {
  aliases             = ["resume.jdroche.com", "www.resume.jdroche.com"]
  anycast_ip_list_id  = null
  comment             = null
  default_root_object = "index.html"
  enabled             = true
  http_version        = "http2"
  is_ipv6_enabled     = true
  price_class         = "PriceClass_All"
  retain_on_delete    = false
  staging             = false
  tags                = {}
  tags_all            = {}
  wait_for_deployment = true
  web_acl_id          = null
  default_cache_behavior {
    allowed_methods            = ["GET", "HEAD"]
    cache_policy_id            = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    default_ttl                = 0
    field_level_encryption_id  = null
    max_ttl                    = 0
    min_ttl                    = 0
    origin_request_policy_id   = null
    realtime_log_config_arn    = null
    response_headers_policy_id = null
    smooth_streaming           = false
    target_origin_id           = "david-resume-bucket.s3.us-east-2.amazonaws.com"
    trusted_key_groups         = []
    trusted_signers            = []
    viewer_protocol_policy     = "https-only"
    grpc_config {
      enabled = false
    }
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.grad_party_short_url.arn
    }
  }
  origin {
    connection_attempts         = 3
    connection_timeout          = 10
    domain_name                 = "david-resume-bucket.s3.us-east-2.amazonaws.com"
    origin_access_control_id    = "E3QDSZ5O4L1M6H"
    origin_id                   = "david-resume-bucket.s3.us-east-2.amazonaws.com"
    origin_path                 = null
    response_completion_timeout = 0
  }
  restrictions {
    geo_restriction {
      locations        = []
      restriction_type = "none"
    }
  }
  viewer_certificate {
    acm_certificate_arn            = "arn:aws:acm:us-east-1:013528220811:certificate/c03f84dd-fc39-4db5-8e44-5e725c203d93"
    cloudfront_default_certificate = false
    iam_certificate_id             = null
    minimum_protocol_version       = "TLSv1.2_2021"
    ssl_support_method             = "sni-only"
  }

  lifecycle {
    prevent_destroy = true
  }
}
