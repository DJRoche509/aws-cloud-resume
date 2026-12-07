# Graduation party RSVP backend

This Terraform root is intentionally separate from `infra/`, which owns the
resume visitor counter. Its local Terraform state, RSVP and short-lived access
token tables, Lambda, HTTP API, log group, and IAM role are party-only resources.

The API routes are:

- `POST /rsvps` saves or updates a response for a pre-seeded invite token.
- `GET /rsvps/{rsvpId}` and `PUT /rsvps/{rsvpId}` require the invitation or
  short-lived recovery token in the `Authorization` header.
- `POST /rsvps/verify-email` consumes a short-lived, single-use verification
  link before changing the confirmation address.
- `POST /rsvp-recovery` sends a rate-limited recovery link when the email
  matches an active invitation. Its response does not reveal whether it matched.
- `GET /venue` returns the public city until the release time, then reads the
  full address from the exact SSM SecureString parameter.

There is no unauthenticated RSVP read, list, or search route. The RSVP ID is
only an identifier; the invitation/recovery token is the credential. The
Lambda sends confirmations only to the verified email on the invitation.
Email changes remain pending until verified. Guest counts include the invitee
and are limited by both the invitation allowance and the maximum of six. Gift
links/QR codes are static page content and are not processed by this backend.

## Local checks

Run the standard-library unit tests without AWS access:

```sh
python3 infra/grad-party/tests/test_app.py
python3 infra/grad-party/tests/test_seed_invites.py
```

The Lambda uses the AWS SDK available in the managed Lambda Python runtime.
`seed_invites.py` uses `boto3` on the operator's local machine to create
invitation records with one atomic DynamoDB transaction.

## Before Terraform apply

1. Authenticate locally with the intended operator role (prefer IAM Identity
   Center/SSO temporary credentials). Never use the GitHub static deployment
   credentials for Terraform apply.
2. Verify SES sending access in the chosen region and verify the sender
   identity. SES sandbox accounts cannot send to unverified recipients.
3. Create `/grad-party/venue/full-address` as a standard SSM `SecureString`
   encrypted with the AWS-managed `alias/aws/ssm` key using a private local
   method. Terraform reads that key alias to grant the Lambda decrypt access
   only through SSM for this exact parameter. Do not pass the value as a
   Terraform variable: Terraform state would retain it.
4. Choose/confirm the location release instant and apply with the verified
   sender:

   ```sh
   cd infra/grad-party
   terraform init
   terraform validate
   terraform plan -out=party.tfplan -var='ses_from_email=verified-sender@example.com'
   terraform apply party.tfplan
   terraform output -raw api_base_url
   ```

5. Keep `terraform.tfstate`, plans, the generated Lambda zip, and the private
   invite files out of Git. The project `.gitignore` already excludes these.
   Protect the local state because it contains infrastructure metadata.
6. Put the API endpoint (public, not a credential) in
   `website/grad-party/config.js` as `apiBaseUrl`. Never put AWS access keys,
   invitation tokens, guest data, or the full address in frontend config.

Do not apply until reviewing the plan and confirming it does not change the
existing resume distribution, visitor counter, or `cloudresume` table.

## Seeding invited guests

Prepare a private JSON file with mode `600` containing only invitee name,
invitation email, and the maximum party size authorized for that invitation
(1–6, including the invitee):

```json
[
  {
    "name": "Example Guest",
    "email": "guest@example.net",
    "maxPartySize": 2
  }
]
```

Run the seed script from an authenticated operator environment:

```sh
chmod 600 /path/to/private-invites.json
python3 infra/grad-party/seed_invites.py \
  --input /path/to/private-invites.json \
  --table grad-party-rsvps \
  --profile party-operator
```

The script writes invitation URLs to
`infra/grad-party/private/invitations.json`, creates that file with mode `600`,
and uses a conditional atomic transaction so duplicate token records cannot
overwrite existing invites. Share each URL only with its intended guest. Do
not paste invitation URLs into source, logs, or the public page. Omit
`--profile` only when the intended temporary operator credentials are already
active in the standard AWS credential chain.

## GitHub deployment identity

Do not add AWS access-key secrets or put credentials in JSON. The party
website deployment should use GitHub OIDC to assume a dedicated role trusted
only for this repository's protected `grad-party-production` environment.
That role should be restricted to the party S3 prefix and the exact existing
CloudFront distribution/path invalidation; it must not be able to apply
Terraform or access RSVP records. The account-specific trust and permissions
are intentionally not provisioned until the existing hosting resources and
account are reviewed with the owner.
