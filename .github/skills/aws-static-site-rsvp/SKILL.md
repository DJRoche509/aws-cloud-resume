---
name: aws-static-site-rsvp
description: Use when implementing or operating a short-lived RSVP flow for a static AWS-hosted site, especially where invitations, guest data, or one-time event details must stay private.
---

# Static-site RSVP on AWS

Use this skill when extending a static S3/CloudFront site with a private RSVP
backend. Keep public content, invite authorization, guest records, deployment
permissions, and optional external payments as separate concerns.

## Architecture boundaries

- Keep RSVP processing independent from unrelated site features such as a
  visitor counter. Use a separate API, Lambda execution role, DynamoDB table,
  and Terraform state so the event backend can be removed without affecting
  the main site.
- Keep one infrastructure-as-code source of truth for each AWS resource.
  Extend the repository's existing Terraform approach instead of adding a
  second tool such as CDK for the same deployment.
- Expose only the routes required by the guest flow. `GET`/`PUT
  /rsvps/{rsvpId}` must require a high-entropy invitation or short-lived
  recovery bearer token; the RSVP ID is never authorization. Do not add
  unauthenticated guest-list reads, search, or public admin routes.
- If an administrator UI is added later, use a managed identity provider,
  MFA, and a distinct `/admin/*` authorization boundary; never store raw
  passwords in the RSVP table. Record authorized guest actions rather than
  calling token-based guest access a login.
- Give the Lambda `GetItem`/`UpdateItem` on the RSVP table, `Query` only on
  its email-lookup index, and narrowly scoped access to a short-lived token
  table. Keep unrelated tables inaccessible.
- When using SES with a verified domain, restrict Lambda sending to the
  domain identity ARN and an exact `ses:FromAddress` condition. Manage domain
  verification/DKIM DNS in Terraform; route bounce and complaint events to a
  scoped SNS topic, and keep the monitored email subscription out of Terraform
  state when it contains a personal address.
- A verified SES domain authorizes outbound `From` addresses but does not
  create an inbox. If using a no-reply sender, say so in every transactional
  message; keep human invitation mail and SNS feedback notifications separate.
- Use on-demand DynamoDB capacity and TTL for temporary event records, but
  also reject expired invitations in application code because TTL deletion
  is asynchronous.

## Invitation and guest-data handling

- Generate a high-entropy token for each invitation. Put it in the URL
  fragment (for example `#invite=...`) so it is not sent in the initial HTTP
  request or referrer. Read it in browser memory, remove it from browser
  history, and submit it only in the HTTPS request body.
- Store only a cryptographic hash of the token as the DynamoDB partition key.
  Seed invitations through an authenticated private operator workflow; never
  put guest lists, tokens, or invite URLs in source control or static assets.
- Bind each invite to a host-assigned party-size limit; host email is optional.
  Let guests enter an email during RSVP and verify it through a short-lived,
  single-use link before enabling email recovery or sending confirmations.
  Keep replacement emails pending until verified. Party counts include the
  invitee and cannot exceed six or the invitation's assigned maximum.
- Generate a stable UUID per invitation and return it only to that guest.
  Treat the UUID as a locator, not a credential. For lost links after RSVP
  email verification, use a generic email recovery request with per-email
  cooldown and a short-lived bearer link; email is a destination, not
  authorization. If a guest loses the invite before verifying an email, the
  host must reissue it. Do not use last-name/phone lookup.
- Validate body size, field lengths, enum values, party-size bounds, and
  expiry on the server. Use conditional updates so a missing/deleted
  invitation cannot be recreated through the public endpoint.
- Optional structured guest requests (such as music) should have a small
  server-enforced item limit, validate every required field, and live on the
  guest's existing RSVP record. Return them only through that guest's
  token-authorized RSVP read; do not add a public list/search endpoint.
- Rate-limit the API and confirmation emails per invite. Save the RSVP
  independently of email delivery and make the UI distinguish “saved” from
  “confirmation email not delivered.”
- Do not log request bodies, tokens, emails, notes, or full addresses. Keep
  logs to operation names, request IDs, and sanitized service error codes.

## Event details and external gifts

- Keep unreleased venue details out of HTML, JavaScript, and static JSON.
  Store the full value in a narrowly permissioned SSM `SecureString`; return
  only the approved public location until the server-side release time.
  Grant decrypt only for the exact parameter and through SSM using the
  parameter encryption context.
- Treat the public frontend config as public. It may contain an API endpoint
  or intentional public payment handle; it must never contain AWS
  credentials, invitation tokens, guest data, or unreleased event details.
- Optional gifts should be framed as optional and visually separated from
  RSVP. Link directly to host-verified payment-provider destinations and use
  official QR images. Keep all transfer details out of the RSVP API,
  confirmation email, and database.
- On mobile, make the payment link/button the primary action; a QR shown on
  the same phone cannot be scanned by that phone. Identify the recipient
  before sending guests to a provider.

## GitHub deployment identity

- Prefer GitHub OIDC with a dedicated role over access-key secrets or a
  private JSON credential file. Restrict the role trust to the exact repo
  and protected GitHub Environment subject; do not use wildcard repository
  or subject conditions.
- Give the deployment role only S3 list access for the event prefix,
  object write/delete access within that prefix, and invalidation access to
  the exact CloudFront distribution. It must not administer IAM, Terraform,
  RSVP records, SSM, or SES.
- Keep deployment manual and environment-protected until the hosting path,
  API, and role are reviewed. If an existing full-site `sync --delete`
  workflow exists, explicitly exclude the event prefix and let a dedicated
  workflow own that prefix.
- Inventory the current bucket, CloudFront origin/distribution, path rewrite,
  DNS, and certificate before changing hosting configuration. Never assume
  that checked-in Terraform owns the live distribution. A CloudFront Function
  can be declared separately, but its association is part of the distribution
  configuration; update the distribution's existing IaC owner or carefully
  import and review the whole distribution before managing that association
  from Terraform.

## Validation and teardown

- Test invalid tokens, expired tokens, input limits, party-size limits,
  optional request item count/completeness, authenticated RSVP reads/updates,
  email verification, generic/rate-limited recovery, email failures/cooldown,
  venue release before and after its threshold, and the absence of
  unauthenticated guest reads.
- Review the Terraform plan for unrelated changes before apply. Deploy only
  after SES identity/sending access and the exact hosting route are confirmed.
- Do not request SES production access until a monitored bounce/complaint
  feedback path is active; sandbox identities can send only to verified
  recipients.
- Set a dated retention target. Remove or verify expiration of the table,
  SSM parameter, Lambda, API, log groups, workflow, and page assets after the
  event; do not rely on DynamoDB TTL alone for exact-time deletion.
- Keep operator audit events separate from guest RSVP data and operational
  logs. Restrict access, retain only the actor/action/RSVP/time fields needed,
  and set an explicit deletion date.

## Repository reference

In this repository, the implementation lives under `website/grad-party/` and
`infra/grad-party/`. Run the focused backend tests with:

```sh
python3 infra/grad-party/tests/test_app.py
python3 infra/grad-party/tests/test_seed_invites.py
```

The local invite seeder requires a private mode-600 input file and creates its
link output in the ignored `infra/grad-party/private/` directory. Do not copy
real invite data into this skill or any other tracked documentation.
