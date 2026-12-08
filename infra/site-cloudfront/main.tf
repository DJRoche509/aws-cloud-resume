resource "aws_cloudfront_function" "grad_party_short_url" {
  name    = "grad-party-short-url"
  runtime = "cloudfront-js-2.0"
  comment = "Canonicalize and rewrite only the graduation party short URLs."
  publish = true
  code    = file("${path.module}/rewrite-grad-party.js")

  lifecycle {
    prevent_destroy = true
  }
}