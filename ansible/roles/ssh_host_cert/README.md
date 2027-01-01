# `ssh_host_cert` role

Issues and renews a homelab `step-ca` **SSH host certificate** for a
managed host's ed25519 host key, and serves it from `sshd`. Once every
host carries a certificate, host-key verification collapses from a
per-host pinned key in `files/known_hosts.d/` to a single committed
`@cert-authority` line, whose pattern names the homelab's hosts.

Design: `/work/AnsibleSpecs/slices/ssh-host-ca.md`.

## How it is used

`ssh_host_cert` is a **top-level role**, not an `include_role` consumer
like `internal_tls`. Every managed host gets exactly one host
certificate for its own hostname, so it composes via play ordering —
listed **last** in `site.yml`, `site-k8s.yml` and `rebuild-k8s.yml`,
after `baseline` (and, on k8s nodes, after `microk8s`).

It needs no per-inclusion vars: principals and paths are derived from
`inventory_hostname` and role defaults.

A host that can't reach the CA sets `ssh_host_cert_sign_on_controller`
in its `host_vars`, and the controller then has the CA sign for it.
Set it there and never with `-e`, since the weekly renewal reads it
there too. Today that is the test VM `srvk3stest`
([`test-vm.md`](../../../docs/runbooks/test-vm.md)), which doesn't
resolve `ca.home`.

## Behaviour

1. **Install** — adds Smallstep's apt repository and installs
   `step-cli` (a verbatim parallel of `internal_tls`'s install step;
   each role owns its dependency). Only a host without `step-cli`
   refreshes apt, so a source that doesn't answer costs no other host
   its renewal. Skipped where the controller signs.
2. **Check** — `ssh-keygen -L` against the existing certificate; the
   role re-signs when the certificate is missing or within
   `ssh_host_cert_renewal_threshold_days` of expiry, and is otherwise
   a no-op.
3. **Issue (split)** — mirrors `internal_tls`:
   - On the **controller**: write the JWK password to a `/dev/shm`
     tempfile, `step ca token --ssh --host` to mint a short-lived
     token scoped to this host's principals, delete the tempfile in an
     `always` block. The provisioner password never reaches the target.
   - On the **target**: `step ssh certificate --host --sign --token …`
     signs the existing `ssh_host_ed25519_key.pub` into
     `ssh_host_ed25519_key-cert.pub`. The host private key never moves.
   - With `ssh_host_cert_sign_on_controller` the second half runs on the
     **controller** as well: it reads the public host key, has the CA
     sign it and puts the certificate on the host. Only the public key
     and the certificate travel. Like the signing on the target, it is
     skipped under `--check`.
4. **Activate** — write a `sshd_config.d` drop-in with `HostKey` +
   `HostCertificate`, validate the merged config with `sshd -t`, and
   notify a `reload` (not restart — the running SSH connection
   survives).

## Renewal cadence — read this before assuming it is covered

Certificates last 47 days and the role re-signs inside the last 14, so
**something must apply the role for real at least every 33 days**, per
host. **`IaC/Scheduled Certs` is what does that** — weekly, running
`playbooks/renew-host-certs.yml`, which reaches `srviac` too. Two
attempts inside every 14-day renewal window. The same job also renews
the `internal_tls` X.509 leaves, in stages of its own — so "certs job
is red" no longer means the host certs by itself.

Nothing else can be relied on for it:

- `IaC/Scheduled Drift` runs `check-ansible-drift.sh`, i.e.
  `ansible-playbook --check`. The signing task is a `command`, so
  check-mode skips it — skipped, not reported as pending. Drift
  neither renews a host cert nor flags one that is due; the certs
  job's own build is the only signal for a renewal that stopped.
- `IaC/Apply` applies for real, but only when someone starts it *and*
  every earlier stage passes. That is an accidental cadence, not a
  guarantee — and since the apply stages were split out of the on-push
  pipeline it is not even tied to a push any more.
- `srviac` (`iac_agent`) is excluded from the convergence pipelines
  (`--limit '!iac_agent'`), so only the certs job reaches it.

This is not theoretical: before the certs job existed it is what took
`srvk8s1`, `srvk8s2` and `srviac` off the network in July 2026. The
applying pipeline had been red since 2026-06-30 and the drift job's cron
had been lost from the controller, so no apply reached the fleet inside
the renewal window.

Recovery for a host that has already lapsed is
`playbooks/reissue-host-cert.yml`.

## Inputs

All optional — see `defaults/main.yml`.

| Variable | Default | Meaning |
|---|---|---|
| `ssh_host_cert_host_key` | `/etc/ssh/ssh_host_ed25519_key` | Host key signed; cert installed at `<key>-cert.pub`. |
| `ssh_host_cert_principals` | `[hostname, hostname.home]` | Names a client may verify the host as. |
| `ssh_host_cert_renewal_threshold_days` | `14` | Re-sign when fewer than this many days remain. |
| `ssh_host_cert_ca_url` | `https://ca.home` | Homelab CA endpoint. |
| `ssh_host_cert_provisioner` | `ansible-jwk` | step-ca provisioner (SSH host policy required). |
| `ssh_host_cert_sign_on_controller` | `false` | The controller has the CA sign, for a host that can't reach it. |

`ssh_host_cert_jwk_provisioner_password` defaults to the fleet-wide
vaulted `internal_tls_jwk_provisioner_password` (`group_vars/all/vips.yml`)
— one provisioner issues both the X.509 leaves and the SSH host certs.
The role asserts it resolves.

## Requirements

- **Controller** (the iac agent container / `wrkdev`): the `step` CLI
  on `PATH`. The token mint anchors CA trust against the repo's copy
  of the homelab root (`roles/baseline/files/homelab-root.crt`).
- **Target**: `baseline` must have run — the role asserts the homelab
  root cert is in the trust store so the target trusts `ca.home`. A
  host that the controller signs for needs neither that nor the `step`
  CLI, so it can have its certificate before anything else has run on
  it, with `playbooks/reissue-host-cert.yml`.
- The `ansible-jwk` provisioner must have `enableSSHCA: true` and SSH
  host claims (47-day default duration). Its SSH host **policy** is
  left empty (allow-all on principals). What scopes a forged cert is
  the `@cert-authority` line, which names the homelab's hosts alone in
  each of the four places it lives
  (`docs/runbooks/ssh-host-ca-rotation.md`), and, for those names,
  ssh's own principal-vs-connect-target check. Adding a host needs no
  CA change, only a name that the line's pattern matches. See
  `docs/runbooks/step-ca-bootstrap.md`.

## Notes

- The drop-in re-states `HostKey` for the ed25519 key only. Hosts
  therefore serve their ed25519 host key + certificate; the
  non-deterministic rsa/ecdsa keys `sshd` auto-generates are no longer
  offered — consistent with `ansible.cfg`'s long-standing
  `HostKeyAlgorithms=ssh-ed25519` pin.
- No cert-expiry metric is published (unlike `internal_tls`). A failed
  renewal reds `IaC/Scheduled Certs` and pages, which is the signal
  that matters. Worth revisiting: that only fires once renewal is
  already failing, and the July 2026 lapse happened with every job
  green-or-absent rather than red.
- Recovering a host whose certificate has already lapsed:
  [`docs/runbooks/ssh-host-cert-expiry.md`](../../../docs/runbooks/ssh-host-cert-expiry.md).
