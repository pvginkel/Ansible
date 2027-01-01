# Runbook: expired SSH host certificate (host is UNREACHABLE to Ansible)

## Symptom

Every Ansible play against the host dies before its first task:

```
fatal: [srvk8s1]: UNREACHABLE! => {"msg": "Task failed: Data could not be sent to
remote host \"srvk8s1\". Make sure this host can be reached over ssh:
Certificate invalid: expired\r\nHost key verification failed.", "unreachable": true}
```

The host itself is fine — it answers SSH, the workloads on it are running. Only
host-key *verification* fails.

## Cause

Every managed host serves a step-ca SSH host certificate (the `ssh_host_cert`
role); clients trust them through the `@cert-authority` line in
`ansible/files/known_hosts.d/homelab` (two lines while an
[SSH host CA rotation](ssh-host-ca-rotation.md) is under way). The certificates last **47 days** and
`ssh_host_cert` re-signs inside the last **14**, so an apply has to reach each
host at least every 33 days. When none does, the certificate lapses and ssh
refuses the host.

`IaC/Scheduled Certs` (weekly, `Jenkinsfile.iac-scheduled-certs`) exists to make
that cadence guaranteed — for these host certificates and, in stages of its own,
for the `internal_tls` X.509 leaves, whose lapse has its own runbook,
[`internal-tls-expiry.md`](internal-tls-expiry.md). A lapse means that job has been failing or
unscheduled — **check it before doing anything else**, or you will be back here
in 47 days.

## Confirm it (read-only)

Certificates are world-readable, so this needs no sudo. From a host that still
verifies, or with `-o HostKeyAlgorithms=ssh-ed25519` to bypass the bad cert:

```sh
ssh -o HostKeyAlgorithms=ssh-ed25519 ansible@srvk8s1 \
    'ssh-keygen -L -f /etc/ssh/ssh_host_ed25519_key-cert.pub | grep Valid:'
```

To sweep the fleet, loop that over the hosts in `inventories/prd/hosts.yml`.
Anything inside 14 days is due; anything past its `to` date is already lapsed.

## Fix

`playbooks/reissue-host-cert.yml` re-signs over a bootstrap channel that does not
depend on the broken certificate. It pins the target's bare host key and connects with
`HostKeyAlgorithms=ssh-ed25519` alone, so sshd serves that bare key instead of the
expired certificate. Either route below needs the `step` CLI on the controller (wrkdev
or the iac container) and the fleet vault passphrase.

### VMs Terraform builds from scratch

For these (`from_scratch = true` in `terraform/prd/vms.tf`) the playbook pins the key
from `terraform output host_pubkeys` — authoritative, no TOFU. Several hosts at once,
comma-separated:

```sh
cd ansible && poetry run ansible-playbook playbooks/reissue-host-cert.yml \
    -e reissue_target=srvk8s1,srvk8s2,srviac
```

### Any other host: pve, pve1, pve2, the workstations

Terraform does not know these hosts' keys, so you supply the key, and verify it first.
Read its fingerprint on the host itself, over a channel that does not use SSH: the
machine's console, or for a PVE node its own web UI (log in at
`https://<node>.home:8006` on that node, then open its **Shell**):

```sh
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

From the controller, fetch the key over the network and compare fingerprints. They must
match; if they do not, something other than that host answered — stop.

```sh
ssh-keyscan -t ed25519 pve1 2>/dev/null | ssh-keygen -lf -
ssh-keyscan -t ed25519 pve1 2>/dev/null | cut -d' ' -f2-   # the key to pass
```

Pass the key in `reissue_host_pubkeys`, one entry per target:

```sh
cd ansible && poetry run ansible-playbook playbooks/reissue-host-cert.yml \
    -e reissue_target=pve1 \
    -e '{"reissue_host_pubkeys": {"pve1": "ssh-ed25519 AAAA…"}}'
```

Then confirm normal verification is restored, through the committed
`@cert-authority` line with no special flags:

```sh
cd ansible && poetry run ansible srvk8s1,srvk8s2,srviac -m ping
```

## Notes

- **Do not** reach for `HostKeyAlgorithms=ssh-ed25519-cert-v01@openssh.com,ssh-ed25519`
  as a workaround. sshd serves the first algorithm the client offers that it can
  satisfy, and an expired-cert host still has one to serve — so listing the cert
  type first hands you back the very certificate you are trying to replace, and
  there is no client-side fallback to the bare key. Offer `ssh-ed25519` alone.
- A certificate that is *missing* rather than expired (cloud-init regenerating
  host keys on a new instance-id) has the same symptom and the same fix.
- For a brand-new VM, use `rebuild-k8s.yml` — full bootstrap — not this. The exception is a VM whose
  certificate the controller signs (`ssh_host_cert_sign_on_controller` in its host_vars, today the
  test VM `srvk3stest`): there this playbook comes first and `site.yml` after it
  ([`test-vm.md`](test-vm.md#3-the-certificate-and-everything-else)).
- **srvk8sdev** is off more than it is on, and `IaC/Scheduled Certs` skips a dev host it cannot
  reach, so its certificate lapses while it is off. Re-issue it when it is back:
  `-e reissue_target=srvk8sdev`, by the "VMs Terraform builds from scratch" path above.
- **srvk3stest** is switched off while wrkmariska runs. Nothing skips it, so `IaC/Scheduled Certs` is
  red on a Friday when it is off, and its certificate can lapse once it was off for more than a week
  ([`test-vm.md`](test-vm.md#while-it-is-switched-off)). Re-issue it the same way, with
  `-e reissue_target=srvk3stest`.
- Renewal design and the role's inputs: `ansible/roles/ssh_host_cert/README.md`.
  CA-side provisioner setup: [`step-ca-bootstrap.md`](step-ca-bootstrap.md). Replacing the CA's
  key: [`ssh-host-ca-rotation.md`](ssh-host-ca-rotation.md).
