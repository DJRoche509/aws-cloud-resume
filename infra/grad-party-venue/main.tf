resource "aws_ssm_parameter" "venue" {
  name             = var.venue_parameter_name
  description      = "Private graduation party venue address; reveal after the configured release time."
  type             = "SecureString"
  tier             = "Standard"
  key_id           = "alias/aws/ssm"
  value_wo         = var.venue_address
  value_wo_version = var.venue_parameter_version

  tags = {
    Project     = "grad-party"
    DataClass   = "temporary-venue"
    RetainUntil = "2027-03-02"
  }
}