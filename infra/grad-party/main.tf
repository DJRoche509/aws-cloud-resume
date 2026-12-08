data "aws_caller_identity" "current" {}

data "aws_kms_alias" "ssm" {
  name = "alias/aws/ssm"
}

locals {
  function_name       = "grad-party-rsvp"
  table_name          = "grad-party-rsvps"
  log_group           = "/aws/lambda/${local.function_name}"
  lambda_zip          = "${path.module}/grad-party-rsvp.zip"
  venue_parameter_arn = "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${var.venue_parameter_name}"
  ses_identity_arn    = "arn:aws:ses:${var.aws_region}:${data.aws_caller_identity.current.account_id}:identity/${var.ses_domain}"
}

data "archive_file" "lambda" {
  type        = "zip"
  source_dir  = "${path.module}/lambda"
  output_path = local.lambda_zip
}

resource "aws_dynamodb_table" "rsvps" {
  name         = local.table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "inviteTokenHash"

  attribute {
    name = "inviteTokenHash"
    type = "S"
  }

  attribute {
    name = "emailLookup"
    type = "S"
  }

  global_secondary_index {
    name            = "EmailLookup"
    hash_key        = "emailLookup"
    projection_type = "KEYS_ONLY"
  }

  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = false
  }

  deletion_protection_enabled = false

  tags = {
    Project     = "grad-party"
    DataClass   = "temporary-rsvp"
    RetainUntil = "2027-03-02"
  }
}

resource "aws_dynamodb_table" "access_tokens" {
  name         = "grad-party-access-tokens"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "tokenHash"

  attribute {
    name = "tokenHash"
    type = "S"
  }

  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = false
  }

  deletion_protection_enabled = false

  tags = {
    Project     = "grad-party"
    DataClass   = "temporary-access-tokens"
    RetainUntil = "2027-03-02"
  }
}

resource "aws_cloudwatch_log_group" "lambda" {
  name              = local.log_group
  retention_in_days = 14

  tags = {
    Project = "grad-party"
  }
}

resource "aws_iam_role" "lambda" {
  name = local.function_name

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "sts:AssumeRole"
      Principal = {
        Service = "lambda.amazonaws.com"
      }
    }]
  })

  tags = {
    Project = "grad-party"
  }
}

resource "aws_iam_role_policy" "lambda" {
  name = "${local.function_name}-runtime"
  role = aws_iam_role.lambda.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "WriteFunctionLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.lambda.arn}:*"
      },
      {
        Sid      = "ReadAndUpdateInvitedRsvpsOnly"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
        Resource = aws_dynamodb_table.rsvps.arn
      },
      {
        Sid      = "ManageShortLivedAccessTokens"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"]
        Resource = aws_dynamodb_table.access_tokens.arn
      },
      {
        Sid      = "QueryVerifiedEmailIndex"
        Effect   = "Allow"
        Action   = ["dynamodb:Query"]
        Resource = "${aws_dynamodb_table.rsvps.arn}/index/EmailLookup"
      },
      {
        Sid      = "ReadReleasedVenueAddressOnly"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = local.venue_parameter_arn
      },
      {
        Sid      = "DecryptOnlyVenueParameterThroughSsm"
        Effect   = "Allow"
        Action   = ["kms:Decrypt"]
        Resource = data.aws_kms_alias.ssm.target_key_arn
        Condition = {
          StringEquals = {
            "kms:ViaService"                      = "ssm.${var.aws_region}.amazonaws.com"
            "kms:EncryptionContext:PARAMETER_ARN" = local.venue_parameter_arn
          }
        }
      },
      {
        Sid      = "SendOnlyFromVerifiedPartyIdentity"
        Effect   = "Allow"
        Action   = ["ses:SendEmail"]
        Resource = local.ses_identity_arn
        Condition = {
          StringEquals = {
            "ses:FromAddress" = var.ses_from_email
          }
        }
      }
    ]
  })
}

resource "aws_lambda_function" "rsvp" {
  function_name    = local.function_name
  role             = aws_iam_role.lambda.arn
  handler          = "app.lambda_handler"
  runtime          = "python3.14"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  timeout          = var.lambda_timeout_seconds
  memory_size      = 256

  environment {
    variables = {
      RSVP_TABLE_NAME      = aws_dynamodb_table.rsvps.name
      ACCESS_TABLE_NAME    = aws_dynamodb_table.access_tokens.name
      VENUE_PARAMETER_NAME = var.venue_parameter_name
      VENUE_RELEASE_AT_UTC = var.venue_release_at_utc
      VENUE_PRE_RELEASE    = var.pre_release_location
      SES_FROM_EMAIL       = var.ses_from_email
      ALLOWED_ORIGIN       = var.allowed_origin
    }
  }

  depends_on = [
    aws_iam_role_policy.lambda,
    aws_cloudwatch_log_group.lambda
  ]

  tags = {
    Project = "grad-party"
  }
}

resource "aws_apigatewayv2_api" "rsvp" {
  name          = "grad-party-rsvp"
  protocol_type = "HTTP"

  cors_configuration {
    allow_origins = [var.allowed_origin]
    allow_methods = ["GET", "POST", "PUT", "OPTIONS"]
    allow_headers = ["authorization", "content-type"]
    max_age       = 300
  }

  tags = {
    Project = "grad-party"
  }
}

resource "aws_apigatewayv2_integration" "rsvp" {
  api_id                 = aws_apigatewayv2_api.rsvp.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.rsvp.invoke_arn
  integration_method     = "POST"
  payload_format_version = "2.0"
  timeout_milliseconds   = 10000
}

resource "aws_apigatewayv2_route" "submit_rsvp" {
  api_id    = aws_apigatewayv2_api.rsvp.id
  route_key = "POST /rsvps"
  target    = "integrations/${aws_apigatewayv2_integration.rsvp.id}"
}

resource "aws_apigatewayv2_route" "get_venue" {
  api_id    = aws_apigatewayv2_api.rsvp.id
  route_key = "GET /venue"
  target    = "integrations/${aws_apigatewayv2_integration.rsvp.id}"
}

resource "aws_apigatewayv2_route" "get_rsvp" {
  api_id    = aws_apigatewayv2_api.rsvp.id
  route_key = "GET /rsvps/{rsvpId}"
  target    = "integrations/${aws_apigatewayv2_integration.rsvp.id}"
}

resource "aws_apigatewayv2_route" "update_rsvp" {
  api_id    = aws_apigatewayv2_api.rsvp.id
  route_key = "PUT /rsvps/{rsvpId}"
  target    = "integrations/${aws_apigatewayv2_integration.rsvp.id}"
}

resource "aws_apigatewayv2_route" "verify_email" {
  api_id    = aws_apigatewayv2_api.rsvp.id
  route_key = "POST /rsvps/verify-email"
  target    = "integrations/${aws_apigatewayv2_integration.rsvp.id}"
}

resource "aws_apigatewayv2_route" "recover_rsvp" {
  api_id    = aws_apigatewayv2_api.rsvp.id
  route_key = "POST /rsvp-recovery"
  target    = "integrations/${aws_apigatewayv2_integration.rsvp.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.rsvp.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    detailed_metrics_enabled = false
    throttling_burst_limit   = 5
    throttling_rate_limit    = 2
  }

  tags = {
    Project = "grad-party"
  }
}

resource "aws_lambda_permission" "submit_rsvp" {
  statement_id  = "AllowHttpApiPostRsvp"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.rsvp.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.rsvp.execution_arn}/*/POST/rsvps"
}

resource "aws_lambda_permission" "get_venue" {
  statement_id  = "AllowHttpApiGetVenue"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.rsvp.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.rsvp.execution_arn}/*/GET/venue"
}

resource "aws_lambda_permission" "get_rsvp" {
  statement_id  = "AllowHttpApiGetRsvp"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.rsvp.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.rsvp.execution_arn}/*/GET/rsvps/*"
}

resource "aws_lambda_permission" "update_rsvp" {
  statement_id  = "AllowHttpApiPutRsvp"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.rsvp.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.rsvp.execution_arn}/*/PUT/rsvps/*"
}

resource "aws_lambda_permission" "verify_email" {
  statement_id  = "AllowHttpApiVerifyEmail"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.rsvp.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.rsvp.execution_arn}/*/POST/rsvps/verify-email"
}

resource "aws_lambda_permission" "recover_rsvp" {
  statement_id  = "AllowHttpApiRecoverRsvp"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.rsvp.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.rsvp.execution_arn}/*/POST/rsvp-recovery"
}
