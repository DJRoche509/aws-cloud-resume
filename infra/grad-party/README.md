# Graduation party RSVP backend

This Terraform root is intentionally separate from `infra/`, which owns the
resume visitor counter. Its local Terraform state, RSVP and short-lived access
token tables, Lambda, HTTP API, log group, and IAM role are party-only resources.
Use `us-east-2` for these regional resources. CloudFront is global, and the
existing site bucket/distribution can host the page; this Terraform root does
not create another bucket or distribution.
The current distribution's root object does not rewrite subdirectory URLs;
associate a reviewed viewer-request CloudFront Function that maps only
`/grad-party` and `/grad-party/` to `/grad-party/index.html` before using the
short path.

The API routes are:

- `POST /rsvps` saves or updates a response for a pre-seeded invite token.
- `GET /rsvps/{rsvpId}` and `PUT /rsvps/{rsvpId}` require the invitation or
  short-lived recovery token in the `Authorization` header.
- `POST /rsvps/verify-email` consumes a short-lived, single-use verification
  link before changing the confirmation address.
- `POST /rsvp-recovery` sends a rate-limited recovery link when the email
  matches a saved RSVP's verified, guest-supplied email. Its response does not
  reveal whether it matched.
- `GET /venue` returns the public city until the release time, then reads the
  full address from the exact SSM SecureString parameter.

SES production access is now enabled in `us-east-2`, with the `jdroche.com`
domain identity, DKIM, and monitored bounce/complaint SNS subscription ready.
The backend has been provisioned with `no-reply@jdroche.com`. Its verification,
confirmation, and recovery messages state that replies are not monitored. The
venue endpoint and CORS were smoke-tested; the frontend config has the API
base URL, but the party page assets are not deployed yet. No invitations have
been seeded and no guest email has been sent. Invitations will be sent
separately through the host's existing email or SMS channel; SES is not used
for invitation campaigns.

There is no unauthenticated RSVP read, list, or search route. The RSVP ID is
only an identifier; the invitation/recovery token is the credential. Guests
enter their email when first saving an RSVP; it becomes available for recovery
and confirmations only after verification. Replacement email addresses remain
pending until verified. Guest counts include the invitee and are limited by
both the invitation allowance and the maximum of six. Guests may optionally
submit up to three complete song/artist pairs. These are stored on their RSVP
record, returned only by their authorized RSVP read, and cleared if they
update their reply with music requests turned off. Gift links/QR codes are
static page content and are not processed by this backend.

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
   credentials for Terraform apply. Check the active identity locally with
   `aws sts get-caller-identity --profile <operator-profile>`; do not paste its
   output into chat.
2. Check SES in the intended region:

   ```sh
   aws sesv2 list-email-identities --region us-east-2 --output table
   aws sesv2 get-account --region us-east-2 \
     --query '{SendingEnabled:SendingEnabled,ProductionAccessEnabled:ProductionAccessEnabled}' \
     --output table
   ```

   Manage the `jdroche.com` SES identity, DKIM records, and bounce/complaint
   notification topic through
   [`infra/grad-party-ses/`](../grad-party-ses/README.md). Subscribe a
   monitored inbox to the SNS topic in the console and confirm it before
   requesting production access. Sandbox sending is limited to verified
   recipients. Follow its seven-step console guide for the production request.
3. Use the separate `infra/grad-party-venue` Terraform root to create the
   `/grad-party/venue/full-address` Standard `SecureString` with the AWS-managed
   `alias/aws/ssm` key. That root uses Terraform 1.11+'s ephemeral input and
   AWS provider's write-only `value_wo`, so the plaintext is not saved in its
   plan or state. Follow that root's README to enter the value without putting
   it in shell history. Create the parameter before applying this backend.
   To verify setup without retrieving the value:

   ```sh
   aws ssm describe-parameters --region us-east-2 \
     --parameter-filters "Key=Name,Option=Equals,Values=/grad-party/venue/full-address" \
     --query 'Parameters[].{Name:Name,Type:Type,Tier:Tier,KeyId:KeyId}' \
     --output table
   ```

   Standard Parameter Store parameters currently have no additional storage
   charge. A customer-managed KMS key is possible, but costs about $1 per
   key-month before applicable request/rotation charges; the AWS-managed key
   is the simpler choice for this temporary single parameter. See
   [Systems Manager pricing](https://aws.amazon.com/systems-manager/pricing/)
   and [KMS pricing](https://aws.amazon.com/kms/pricing/).
4. The configured location release is December 31, 2026 at 7:00 PM Eastern
   (48 hours before the January 2 party). Use the no-reply sender
   `no-reply@jdroche.com`; the verified domain identity authorizes it and
   the Lambda policy restricts SES to that exact `From` address. The messages
   state that replies are not monitored:

   ```sh
   cd infra/grad-party
   terraform init
   terraform validate
   terraform plan -out=party.tfplan -var='ses_from_email=no-reply@jdroche.com'
   terraform apply party.tfplan
   terraform output -raw api_base_url
   ```

5. Keep `terraform.tfstate`, plans, the generated Lambda zip, and the private
   invite files out of Git. The project `.gitignore` already excludes these.
   The no-reply sender is recorded in backend state and Lambda configuration;
   it does not require a mailbox. The host chose to send invitations through
   an existing email or SMS channel, so this project adds no MX records.
   Protect the local state because it contains infrastructure metadata.
6. Put the API endpoint (public, not a credential) in
     `website/grad-party/config.js` as `apiBaseUrl`. Never put AWS access keys,
     invitation tokens, guest data, or the full address in frontend config.

Do not apply until reviewing the plan and confirming it does not change the
existing resume distribution, visitor counter, or `cloudresume` table.

## Seeding invited guests

Prepare a private JSON file with mode `600` containing the invitee name and
the maximum party size authorized for that invitation (1–6, including the
invitee). `email` is optional if it is already known; guests may provide and
verify their own email when submitting an RSVP:

```json
[
  {
    "name": "Example Guest",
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
are defined in the separate `infra/grad-party-deploy` Terraform root. Review
its plan and apply it only after explicit approval. It does not configure
GitHub environment protection or create AWS access keys.

The deployment workflow expects these GitHub Environment variables:
`GRAD_PARTY_DEPLOY_ROLE_ARN`, `GRAD_PARTY_AWS_REGION`,
`GRAD_PARTY_S3_BUCKET`, and `GRAD_PARTY_CLOUDFRONT_DISTRIBUTION_ID`. Restrict
the environment to `main` and use the exact repository/environment subject in
the role trust.
