# Graduation-party SES identity and feedback

This root manages only the `jdroche.com` SES identity in `us-east-2`, its
verification/DKIM records in the existing public Route 53 zone, and an SNS
topic for bounce and complaint notifications. It does not create or alter
mailboxes, MX records, SPF, or DMARC records.

The sender domain is verified with SES Easy DKIM. The SNS topic is restricted
to SES publishing for this domain identity. A notification email subscription
is intentionally not stored in Terraform: subscribe a monitored mailbox in
the SNS console after apply, then confirm the subscription from that mailbox.
The address is therefore not written into the repository or Terraform state.
Treat the resulting notifications as private because they can include
recipient addresses.

## Current status

As of December 8, 2026, the domain identity and Easy DKIM both report
`SUCCESS`, the feedback topic is configured for bounce and complaint events,
the host has confirmed its monitored SNS email subscription, and SES
production access is enabled in `us-east-2`.

The Route 53 zone has no MX records for `jdroche.com`. SES identity
verification permits outbound sending but does not create an inbox or forward
replies. No MX records were changed. A monitored `@jdroche.com` sender requires
an email provider or forwarding service to create the mailbox/alias; a
no-reply sender does not require inbound mail.

The RSVP backend uses `no-reply@jdroche.com` for transactional mail and
explicitly tells recipients that replies are not monitored. The host chose not
to add a hosted mailbox; invitations will be sent separately through an
existing email or SMS channel. Do not add MX records for this project.

## Plan and apply

Use the authenticated operator profile in `us-east-2`, not the GitHub
deployment role:

```sh
cd infra/grad-party-ses
terraform init
terraform fmt -check
terraform validate
terraform plan -out=grad-party-ses.tfplan
```

Review that the plan only adds SES identity/DKIM records, Route 53 records
under `jdroche.com`, and the party feedback topic/notifications. Apply only
after review:

```sh
terraform apply grad-party-ses.tfplan
```

In the SNS console (Ohio), open `grad-party-ses-feedback`, create an Email
subscription for an inbox you monitor, and confirm the subscription. Do not
add the address to Terraform variables or source files.

## Request SES production access

The RSVP service is a transactional sender. The SNS email subscription must
be confirmed before acknowledging a bounce/complaint handling process.

1. In the SES console, select **US East (Ohio) `us-east-2`**. Open
   **Account dashboard** and choose **Get set up** or **Request production
   access**.
2. Select **Transactional**. Messages are sent one-to-one after a guest
   submits an RSVP, verifies an address, or requests a recovery link.
   Invitations are sent separately by the host; this SES integration is not
   for marketing or bulk mail.
3. For **Website URL**, use the currently live site
   `https://resume.jdroche.com/`. The `/grad-party` page is not public until
   its assets are deployed.
4. For **Additional contacts**, enter an address you monitor for AWS account
   communications (up to four addresses). Enter it directly in the AWS
   console; never put it in this repository or chat.
5. Select **English** for **Preferred contact language**, if that is your
   preference.
6. Read and acknowledge the statement that mail will only go to people who
   explicitly requested it and that bounce/complaint notifications will be
   handled. The SNS subscription must be confirmed, and its inbox monitored:
   stop retrying hard-bounced addresses and honor complaints.
7. Review the details and submit the production-access request. AWS says an
   initial response is normally provided within 96 hours; do not send to
   unverified guest addresses until SES reports production access enabled.

If the form offers a free-text description, a truthful summary is: “We send
low-volume, transactional RSVP confirmations, email-verification links, and
recovery links only in response to actions by invited guests. We do not send
marketing or purchased-list email. Bounce and complaint events are routed to
a monitored SNS email subscription; we will stop sending to hard-bounced
addresses and honor complaints.” Adjust any expected-volume estimate to your
actual plan rather than copying an estimate blindly.

## Identity recommendations shown in the console

The December 8, 2026 screenshot showed the domain as **Verified**, but the
recommendations panel still reported DKIM failure and a non-aligned MAIL FROM
record. After DNS propagation, the SES API reported both domain verification
and DKIM as `SUCCESS`. Refresh the identity and choose **Check for
recommendations** before relying on that panel; do not manually replace the
Terraform-managed DKIM records.

The MAIL FROM recommendation is separate from identity verification. This
setup uses SES's default MAIL FROM domain, so SPF alignment may not match the
visible `From` domain. Verified Easy DKIM can provide DMARC alignment; a
custom MAIL FROM domain is not required for this production-access request.
Do not change the root MX/SPF records to clear the recommendation. If a
custom MAIL FROM domain is desired later, use a dedicated subdomain and
review the required MX/SPF records first.

Check the SES domain and DKIM status without reading any guest or message
content:

```sh
aws sesv2 get-email-identity \
  --email-identity jdroche.com \
  --region us-east-2 \
  --query '{Verification:VerificationStatus,Dkim:DkimAttributes.Status}' \
  --output table
```

Wait for both statuses to report success and follow the production-access
steps above.

The RSVP backend accepts a `ses_from_email` under `jdroche.com`; its Lambda
policy uses the domain identity ARN and additionally restricts `ses:FromAddress`
to the configured sender. The selected no-reply sender does not require a
mailbox. Do not put personal email addresses in this repository.

Keep the local state and plan files private. Do not destroy the domain
identity or DNS records if another SES workload starts using them.
