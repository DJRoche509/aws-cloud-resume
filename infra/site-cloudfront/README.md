# Existing resume-site CloudFront distribution

This Terraform root imports and manages the existing distribution
`E2HLKB07HA2J79`; it does not create a bucket or distribution. It owns the
distribution's complete configuration, so do not edit the distribution through
another Terraform state, CloudFormation stack, or the console.

The only intended routing change is a published viewer-request CloudFront
Function on the default cache behavior. It redirects exactly `/grad-party` to
`/grad-party/`, then rewrites exactly `/grad-party/` to
`/grad-party/index.html`; every other URI is returned unchanged. The trailing
slash gives the browser the correct base for relative CSS, JavaScript, and QR
image URLs. The distribution has `prevent_destroy` enabled because it also
serves the resume site.

## Current status

The existing distribution has been imported and the function association
applied. Terraform reports no drift; the distribution is deployed and the
resume homepage has been verified with HTTP 200. The party assets are not yet
deployed, so `/grad-party/` is expected to return 403 until the static-page
deployment is completed.

## Review and apply

Use an authenticated operator profile. Initialize and validate this root, then
review the complete import/update plan:

```sh
cd infra/site-cloudfront
terraform init
terraform validate
terraform plan -out=site-cloudfront.tfplan
```

Before any apply, confirm that:

- The import targets only the existing distribution ID above.
- The only distribution configuration change is the default behavior's
  `viewer-request` function association.
- The function redirects only `/grad-party` and rewrites only `/grad-party/`.
- No origins, aliases, certificate settings, cache behavior, DNS, bucket, or
  unrelated resources are changed.
- The function code matches `rewrite-grad-party.js`.

CloudFront deployment takes time to propagate. After an explicitly approved
apply, verify `/grad-party` and `/grad-party/` render the party page, while
other site paths remain unchanged. The function itself does not add another
distribution or origin.

Do not run `terraform destroy` in this root. The root intentionally protects
the shared production distribution from destruction.