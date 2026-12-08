# Temporary venue parameter

This root manages only `/grad-party/venue/full-address` in `us-east-2`.
It uses the AWS-managed `alias/aws/ssm` KMS key and the Standard Parameter
Store tier. Standard parameters have no additional storage charge; no custom
KMS key is needed for this temporary value.

The secret is passed through Terraform's ephemeral variable and the AWS
provider's write-only `value_wo` argument. Terraform 1.11 or later is required.
The plaintext is not written to Terraform state or saved plan files. Do not
replace `value_wo` with `value`, add the address to a `.tfvars` file, or put it
in a command-line argument.

## Create or update

1. Use an authenticated, least-privilege operator profile in `us-east-2`.
2. In a macOS `zsh` terminal, enter the value with hidden input. Keep the
   variable set in this same terminal until both plan and apply finish:

   ```zsh
   cd infra/grad-party-venue
   terraform init
   terraform validate
   read -s "TF_VAR_venue_address?Enter the full venue address (input hidden): "
   echo
   export TF_VAR_venue_address
   terraform plan -out=venue.tfplan
   terraform apply venue.tfplan
   unset TF_VAR_venue_address
   ```

3. Review the plan before applying. The plan/state contain parameter metadata
   and the write-only version number, not the address. If any command fails,
   run `unset TF_VAR_venue_address` before leaving the terminal.
4. Verify only metadata; do not request or print the decrypted value:

   ```sh
   aws ssm describe-parameters --region us-east-2 \
     --parameter-filters "Key=Name,Option=Equals,Values=/grad-party/venue/full-address" \
     --query 'Parameters[].{Name:Name,Type:Type,Tier:Tier,KeyId:KeyId}' \
     --output table
   ```

To intentionally change the address, increment `venue_parameter_version` in
the plan command (for example `-var=venue_parameter_version=2`) while supplying
the new hidden value. Terraform cannot compare write-only values, so the
version is how it detects a requested update.

## Teardown

After the event and retention period, review and run `terraform destroy` from
this root to remove the parameter. Destroying the parameter is independent of
the backend and site CloudFront roots. Do not destroy it while guests still
need the released venue address.