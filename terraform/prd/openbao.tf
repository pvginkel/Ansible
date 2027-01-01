# OpenBao's backups on backup-server: the nightly one and the one after
# every SecretRotator run, each uploaded by the Raft leader of the three
# srvvaultN. site-openbao.yml reads the upload token with `terraform
# output` and ships it to /etc/openbao/backup-token on each of them.
# Rotate it with `terraform taint homelab_backup_credential.openbao`,
# then apply and re-run site-openbao.yml.
resource "homelab_backup_credential" "openbao" {
  scope     = "openbao"
  retention = 100
}

output "openbao_backup_token" {
  description = "Bearer token authorizing srvvaultN to POST to the `openbao` scope on the backup-server. Sensitive; persisted in tfstate."
  value       = homelab_backup_credential.openbao.token
  sensitive   = true
}

# srviac's /etc/iac/secrets.yaml with every OpenBao reference resolved,
# uploaded by SecretRotator after every run: what a cold boot starts from
# (docs/runbooks/iac-cold-boot.md). SecretRotator asks backup-server for
# the upload token when it needs it, so the token has no output. Rotate it
# with `terraform taint homelab_backup_credential.srviac_secrets`, then
# apply; there is nothing to deliver.
resource "homelab_backup_credential" "srviac_secrets" {
  scope     = "srviac-secrets"
  retention = 100
}
