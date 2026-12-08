# GitHub Actions OIDC deployment role

This separate Terraform root creates the GitHub OIDC provider (if absent),
the dedicated party page deploy role, and its limited permissions. It does
not manage the bucket, CloudFront distribution, RSVP data, SES, or runtime
resources.

The trust policy requires both `aud=sts.amazonaws.com` and the exact GitHub
Environment subject
`repo:DJRoche509/aws-cloud-resume:environment:grad-party-production`. The role
can list and write/delete only objects under `grad-party/` in the existing
site bucket and create invalidations only for the existing distribution. It
cannot read objects or access the RSVP backend.

## Current status

The provider, deploy role, and scoped inline policy are applied. Terraform
reports no drift. GitHub's `grad-party-production` Environment variables and
branch/approval protections still need to be configured by the repository
owner.

Before applying, confirm no other identity in the AWS account already manages
the GitHub OIDC provider at `https://token.actions.githubusercontent.com`.
OIDC providers are account-level and can be shared; do not create a duplicate
or destroy one another role uses.

## Provision

Use the authenticated operator profile, not GitHub access-key credentials:

```sh
cd infra/grad-party-deploy
terraform init
terraform validate
terraform plan -out=grad-party-deploy.tfplan
```

Review the trust subject, S3 prefix, and CloudFront distribution ARN in the
plan. Apply only after explicit approval:

```sh
terraform apply grad-party-deploy.tfplan
```

Then copy the four Terraform outputs into the GitHub
`grad-party-production` Environment as variables:

- `deploy_role_arn` → `GRAD_PARTY_DEPLOY_ROLE_ARN`
- `aws_region` → `GRAD_PARTY_AWS_REGION`
- `site_bucket_name` → `GRAD_PARTY_S3_BUCKET`
- `cloudfront_distribution_id` → `GRAD_PARTY_CLOUDFRONT_DISTRIBUTION_ID`

In GitHub, restrict the environment to deployments from `main` and enable
required approval if available. Those GitHub environment settings are not
managed by this AWS Terraform root. The workflow must retain `id-token: write`,
the named environment, and manual dispatch.

Teardown: remove the GitHub environment variables/workflow use first, then
review and destroy this root only if no other role depends on its OIDC provider.