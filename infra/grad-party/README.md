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
- `GET /venue` is public and always returns the city only, before and after the
  release time. The full address is read from the exact SSM SecureString
  parameter and returned only by the token-authenticated `GET /rsvps/{rsvpId}`
  for a valid invitation or recovery token once the release time has passed.
  Authorization is checked before the SSM parameter is read; invalid or
  expired tokens never trigger that read.

### What each visitor sees

| Visitor | Before release | After release |
| --- | --- | --- |
| General public | North Bethesda, MD | North Bethesda, MD |
| Invitee with a valid invitation or recovery link | North Bethesda, MD, plus “Exact location will be shared two days before the celebration.” | Full address; no timing note |

The page shows the timing note only after the RSVP API has accepted the
invitee's token. Invalid or expired links receive no address and do not cause
an SSM parameter read.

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
python3 infra/grad-party/tests/test_rsvp_metrics.py
```

The Lambda uses the AWS SDK available in the managed Lambda Python runtime.
The local invite and metrics tools use `boto3`; the workbook converter also
uses `openpyxl`.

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

## Prepare, seed, and update guest invitations

The `Guest List` sheet has contact, invitation tracking, RSVP, party-size, and
notes columns. Only a guest's name, a stable invite ID, and the host-approved
maximum party size are copied to DynamoDB. Email, phone, current RSVP status,
actual party size, dietary notes, and follow-up notes stay in the workbook.
Guests enter and verify their own confirmation email on the site.

### 1. Set up a private local workspace and Python tools

Run these commands from a terminal. The AWS profile name below is an example;
use the Identity Center/operator profile your AWS administrator grants you:

```sh
mkdir -p "$HOME/Documents/grad-party-private"
chmod 700 "$HOME/Documents/grad-party-private"
python3 -m venv "$HOME/Documents/grad-party-private/venv"
source "$HOME/Documents/grad-party-private/venv/bin/activate"
python -m pip install --upgrade pip boto3 openpyxl
```

### 2. Make a private workbook copy with stable invite IDs

The command never edits the original spreadsheet. It creates a private copy
of the workbook and adds `Invite ID` and `Invitation Party Limit` columns to
the `Guest List` sheet:

```sh
python infra/grad-party/prepare_invites_from_xlsx.py prepare \
  --workbook "$HOME/Documents/MS_Graduation_Party.xlsx" \
  --output-workbook "$HOME/Documents/grad-party-private/MS_Graduation_Party_with_Invite_IDs.xlsx"
```

Open the new copy in Excel. Review the `Invitation Party Limit` for each
invitee and set the allowed total (1–6, including the invitee). The existing
`Party Size (incl. guest)` column is the RSVP response count; it is **not**
the authorized limit and is not used by the converter. Leave `Invite ID`
unchanged. For guests with an unknown allowance, the tool initializes the
limit to 1.

### 3. Convert the reviewed copy to private JSON

```sh
python infra/grad-party/prepare_invites_from_xlsx.py convert \
  --workbook "$HOME/Documents/grad-party-private/MS_Graduation_Party_with_Invite_IDs.xlsx" \
  --output-json "$HOME/Documents/grad-party-private/invites.json"
```

The JSON contains only `guestId`, `name`, and `maxPartySize`. The workbook
copy and JSON contain private guest information; keep them in the mode-700
folder and do not attach them to chat, email invitations, or Git.

### 4. Sign in with an operator AWS profile and verify it

If the profile uses IAM Identity Center/SSO:

```sh
aws sso login --profile party-operator
aws sts get-caller-identity --profile party-operator
```

Confirm the caller is the intended operator role. Do not use the GitHub
deployment identity or Lambda execution role. Use the profile name your AWS
administrator actually configured.

### 5. Preview, then seed

Run the dry run first; it validates the input and reports counts without
changing DynamoDB or the private link manifest:

```sh
python infra/grad-party/seed_invites.py \
  --input "$HOME/Documents/grad-party-private/invites.json" \
  --table grad-party-rsvps \
  --region us-east-2 \
  --profile party-operator \
  --dry-run
```

After checking the counts, run the same command without `--dry-run`:

```sh
python infra/grad-party/seed_invites.py \
  --input "$HOME/Documents/grad-party-private/invites.json" \
  --table grad-party-rsvps \
  --region us-east-2 \
  --profile party-operator
```

The script saves `infra/grad-party/private/invitations.json` as a mode-600
manifest. It contains the private invitation links and stable IDs; keep it
safe, retain it for all later updates, and share each link only with its
intended guest. The seed operation uses a conditional DynamoDB transaction,
supports at most 100 invitations per run, and does not print links.

### 6. Make future guest-list changes safely

Use the prepared workbook copy as the working copy. To add guests or make
changes, run `prepare` on that copy with a new output-workbook path. Existing
invite IDs are retained and blank IDs for new rows are generated. Review the
new copy, update the invitation limits, convert it to a new JSON path, and
run the same seeder command using the same private manifest path.

For an existing `guestId`, the seeder keeps the current invitation URL and
RSVP ID. It updates only host-controlled `invitedName` and `maxPartySize`
(plus the record expiry), preserving the guest-entered name, email, RSVP
status, party size, notes, and songs. Lowering a limit below a guest's saved
party size is rejected by DynamoDB's conditional transaction.

Adding a guest creates one new link. Removing a row from Excel/JSON does **not**
delete or revoke that invitation. Do not delete or regenerate the private
manifest to "start over"; that would lose the mapping to links already sent.
If an invitation must be revoked or deliberately replaced, pause and use an
explicitly reviewed revocation procedure rather than re-seeding it.

## Aggregate RSVP metrics

There is no SQL interface for DynamoDB. `rsvp_metrics.py` performs a
read-only, paginated scan of active RSVP records and prints counts only; it
does not print names, email addresses, notes, tokens, or song titles. It never
reads the short-lived access-token table.

```sh
python infra/grad-party/rsvp_metrics.py \
  --table grad-party-rsvps \
  --region us-east-2 \
  --profile party-operator
```

The report includes active invitation count, responses/pending response
count/rate, attending and declined invitation counts, attending headcount
(party size includes each invitee), maximum authorized capacity, verified
email count, pending verifications, the count of attending guests with
dietary/accessibility notes, and music opt-in/song-request counts. Treat even
aggregate counts as private planning information.

## AWS roles and DynamoDB permissions

This repository does **not** create a human admin/operator role. The
`grad-party-rsvp` Lambda execution role can get/update RSVP records and query
the verified-email index for the guest API; it is not an admin role and has no
table scan permission. The GitHub party deployment role can deploy static
assets and invalidate CloudFront only; it has no DynamoDB access. The
operator profile used above must be granted separately, preferably through
IAM Identity Center rather than long-lived access keys.

For the seed and aggregate-metrics scripts, the operator needs these actions
on only `arn:aws:dynamodb:us-east-2:<ACCOUNT_ID>:table/grad-party-rsvps`:

- `dynamodb:GetItem` and `dynamodb:TransactWriteItems` to preserve and update
  invitations without rotating links.
- `dynamodb:Scan` to produce the aggregate metrics. The script projects only
  metric fields and does not print guest details, but a principal with Scan
  permission can technically read the table; grant it only to a trusted
  operator.

Do not grant access to `grad-party-access-tokens`, the resume `cloudresume`
table, venue SSM parameters, or other resources for these tasks. The scripts
do not delete records, and the operator policy does not need
`dynamodb:DeleteItem`, `PutItem`, or broad `dynamodb:*` permissions. Omit
`--profile` only when the intended temporary operator credentials are already
active in the standard AWS credential chain.

An AWS administrator can attach a policy like this to a dedicated
IAM-Identity-Center permission set; replace `<ACCOUNT_ID>` before saving it:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadAndMaintainPartyInvitations",
      "Effect": "Allow",
      "Action": [
        "dynamodb:GetItem",
        "dynamodb:TransactWriteItems",
        "dynamodb:Scan"
      ],
      "Resource": "arn:aws:dynamodb:us-east-2:<ACCOUNT_ID>:table/grad-party-rsvps"
    }
  ]
}
```

For stricter separation, omit `dynamodb:Scan` from the invite-maintainer
permission set and grant it only to a trusted metrics operator. DynamoDB IAM
does not make the Python aggregate output an access boundary: a principal with
table `Scan` permission can retrieve guest fields directly.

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
