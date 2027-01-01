# `openbao` role

Stands up an OpenBao node as a member of a 3-node integrated-Raft
cluster (`srvvault1/2/3`). On first apply against a greenfield cluster
the elected bootstrap node (lowest-sorted member, i.e. `srvvault1`)
runs `bao operator init`; the other two then Raft-join. Later applies
are no-ops on an already-initialized cluster.

Design context:
[`/work/AnsibleSpecs/phases/completed/openbao.md`](../../../../AnsibleSpecs/phases/completed/openbao.md).

## What it does

1. **Elect** a bootstrap candidate by hostname sort; probe each peer's
   `/v1/sys/health` to learn whether the cluster is already
   initialized. The cluster-init signal is per-host but every host
   reaches the same answer (it polls the network, not local state),
   so a rebuilt bootstrap candidate doesn't re-init on top of a live
   cluster — it falls through to the join path instead.
2. **Install** the pinned OpenBao `.deb` from GitHub releases, sha256-
   verified before `apt install`. The OpenBao project does not
   maintain an apt repository, so upgrades are Ansible-driven: bump
   `openbao_version` and `openbao_deb_sha256` together, next drift
   cycle picks it up.
3. **Issue** a homelab-CA TLS leaf for the listener via the
   [`internal_tls`](../internal_tls/README.md) role, declared in
   `tasks/internal_tls.yml`. SANs cover the node's short hostname, its
   `.home` FQDN, and the shared VIP `secrets.home`. The `Reload openbao`
   handler SIGHUPs the openbao process and carries `throttle: 1`, so one
   Raft peer reloads at a time whatever drove the play — which is what
   lets the un-serialised `playbooks/renew-internal-tls.yml` renew all
   three listener leaves in one batch. That playbook, run weekly by
   `IaC/Scheduled Certs`, is what keeps these leaves inside their
   validity window.
4. **Render** `/etc/openbao/openbao.hcl` (Raft storage, TLS listener,
   `seal "static"`, `api_addr` / `cluster_addr`) and drop the
   ansible-vault'd static seal key at `/etc/openbao/seal/static.key`.
5. **Start** the service; wait for `/v1/sys/health` to be reachable.
6. **Initialize** the cluster (`bao operator init`) on the bootstrap
   node, but only when no peer reports initialized. Captures the root
   token + Shamir recovery keys to `/dev/shm` for the operator to
   transfer to Roboform.
7. **Join** the cluster from each non-bootstrap node, but only when
   the cluster is initialized and the local node hasn't already
   joined (sys/health still reports `initialized: false`). The
   static seal auto-unseals each follower once the leader has
   streamed the Raft snapshot to it.
8. **Port-front** the listener via [`haproxy`](../haproxy/README.md) in
   `mode tcp` so clients reach the cluster on `https://secrets/` (edge
   port 443 → local `127.0.0.1:8200`). HAProxy does **not** terminate
   TLS — the per-node `internal_tls` cert is forwarded straight to the
   client, so a follower upgrade or VIP migration doesn't need cert
   synchronisation.
9. **Bind the VIP** via [`keepalived`](../keepalived/README.md) in
   leader-tracking mode against `homelab_vips.openbao`. A `vrrp_script`
   polls `/v1/sys/leader` every 2s; only the Raft leader's check
   passes, raising its effective priority above the followers so the
   VIP (`secrets.home`) follows leadership. Failover ~4 s.
10. **Layer a systemd hardening drop-in** on top of the .deb's
    bundled `openbao.service`. Conservative Protect*/Restrict* set
    that doesn't intersect with OpenBao's HTTPS listener / file
    audit / Raft requirements; see
    [`templates/openbao-hardening.conf.j2`](templates/openbao-hardening.conf.j2)
    for the rationale.
11. **Provision auth** on the bootstrap node — enable approle and tune
    its `max_lease_ttl`, write the kv-v2 mount, render and write policies
    (`openbao-admin`, `iac-agent`, `jenkins`, `eso`, `eso-dev`, `backup`,
    `rotator`), write the AppRoles bound to each. `rotator` is
    SecretRotator's AppRole, and its secret_ids are bound to srviac's
    address (`secret_id_bound_cidrs`). Optionally mint secret-ids
    (`-e openbao_rotate_secret_ids=true`) and retire the root token
    (`-e openbao_retire_root_token=true`).
    Gated on a controller token: `openbao_admin_token` (operator-
    supplied) or an admin AppRole login via vault'd
    `openbao_admin_role_id` / `_secret_id`. Skips cleanly when neither
    is configured so the drift cycle no-ops before first provisioning.
12. **Enable the file audit device** at
    `/var/log/openbao/audit.log` via an `audit "file"` stanza in
    `openbao.hcl`. OpenBao 2.5 rejects the API enable path; audit
    devices must be declarative. The parent directory is created
    by `dirs.yml` ahead of the config render so the daemon can open
    the log on first restart. logrotate rotates the log daily
    (`/etc/logrotate.d/openbao`, run by the stock `logrotate.timer`),
    keeps `openbao_audit_log_retention_days` rotated logs gzipped one
    rotation late, and skips a day the log stayed empty, as an idle
    standby's does. Its postrotate `systemctl reload openbao` sends the
    SIGHUP on which OpenBao reopens the path and creates the new file
    itself. With an unchanged `openbao.hcl` that reload is node-local,
    so nothing staggers the peers' rotations, unlike the `Reload
    openbao` handler. Two `logrotate.service` failures are the audit
    log's own: postrotate fails when OpenBao is down, and, with no
    `missingok`, the run after a rotation OpenBao never reopened finds
    no `audit.log`.
13. **Configure ufw** on each node with the documented allow-list
    (22/tcp from `srviac`, 443/tcp from `k8s_prd` + `srviac`,
    8200/tcp from peers + `srviac`, 8201/tcp + VRRP from peers).
    Rules are inserted unconditionally; ufw is only `state: enabled`
    when `openbao_ufw_enable` is `true` (default `false`).
14. **Run a daily backup** on each node via a leader-guarded systemd
    timer. On the Raft leader only, the wrapper authenticates with the
    `backup` AppRole, assembles a `.tgz` (a native Raft snapshot plus
    a plaintext JSON export of policies, auth methods, mounts, and the
    KV-v2 tree), and POSTs it to the in-cluster backup-server;
    followers exit 0. A failing run names the call that broke.
    SecretRotator starts the same unit for the backup its runs end with.
    Self-skips until the `backup` AppRole creds and the upload token are
    both available, and installs a staged secret_id only once a login
    proves it — see §Backup pipeline below.

## Inputs

Required (the role asserts these):

- `openbao_seal_current_key_id` — permanent identifier for the bytes
  in `roles/openbao/files/static.key`. Bump whenever the key file
  changes. Suggested scheme: `YYYYMMDD-N`. Set in
  `inventories/prd/group_vars/openbao.yml`.

Optional (defaults in [`defaults/main.yml`](defaults/main.yml)):

- `openbao_version` — release tag (default pinned in defaults).
- `openbao_deb_sha256` — checksum for the pinned `.deb`.
- `openbao_san_list` — listener SANs. Defaults cover short hostname,
  `.home` FQDN, and the VIP in both `secrets` / `secrets.home` forms
  so the bare `https://secrets/` URL HAProxy fronts validates against
  the same per-node cert HAProxy passes through.
- `openbao_recovery_shares` / `openbao_recovery_threshold` — Shamir
  shape for the recovery keys. Defaults 5/3.

Auth + audit + ufw inputs:

- `openbao_audit_log_retention_days` — how many daily rotated audit
  logs logrotate keeps. Default 90.
- `openbao_admin_token` — operator-supplied (via `-e`) on the first
  apply (root token from init) and any rescue run. Leave unset for
  steady-state — the role logs in via the admin AppRole instead.
- `openbao_admin_role_id` / `openbao_admin_secret_id` — admin AppRole
  credentials. Vault these into `group_vars/openbao.yml` after the
  first apply prints them.
- `openbao_iac_agent_kv_paths` / `openbao_jenkins_kv_paths` /
  `openbao_eso_kv_paths` — KV-v2 read paths granted to each
  consumer's policy. Empty list = inert policy (AppRole exists, reads
  return 403 until a path is added). Extend per migrated ref.
- `openbao_rotate_secret_ids` — when `true`, mints a fresh secret-id
  for each AppRole in `openbao_rotate_secret_id_roles` and stages every
  one but `backup` to `openbao_credential_staging_dir` for capture.
  Default `false`; flip it on the first apply, and for a role's first
  secret_id or a recovery. Routine rotation is SecretRotator's
  ([`docs/runbooks/openbao.md`](../../../docs/runbooks/openbao.md) §5).
  Steady-state runs skip the mint and the staging entirely — nothing
  is written or printed. It destroys no secret_id.
  `scripts/rotation/accessor_cleanup.py` destroys the ones no consumer
  holds (§5 too).
- `openbao_rotate_secret_id_roles` — the AppRoles such a run mints
  for. Default: all seven (`openbao-admin`, `iac-agent`, `jenkins`,
  `eso`, `eso-dev`, `backup`, `rotator`). Narrow it to mint one role's
  secret_id alone:
  `-e '{"openbao_rotate_secret_id_roles": ["rotator"]}'`.
- `openbao_admin_secret_id_ttl` / `openbao_iac_agent_secret_id_ttl` /
  `openbao_jenkins_secret_id_ttl` / `openbao_eso_secret_id_ttl` /
  `openbao_eso_dev_secret_id_ttl` / `openbao_backup_secret_id_ttl` /
  `openbao_rotator_secret_id_ttl` — the `secret_id_ttl` each AppRole
  declares: how long a secret_id minted for it lives. Default `0`,
  never expires. The AppRole write sends it and the drift check
  compares it, so a converge applies a change. Keep it `0`:
  SecretRotator mints each secret_id with an expiry of its own, and
  under a nonzero `secret_id_ttl` OpenBao refuses (HTTP 400) a mint
  whose ttl exceeds it.
- `openbao_approle_max_lease_ttl` — the approle auth method's
  `max_lease_ttl`, which caps every secret_id's ttl without an error.
  Default `8640h`, which covers SecretRotator's longest mint, 360 days.
- `openbao_rotator_bound_hostname` — the host the `rotator` AppRole's
  secret_ids are bound to, resolved to its address at converge.
  Default `srviac.home`. OpenBao sees a client of the 443 HAProxy front
  door as `127.0.0.1`, so the rotator logs in on the listener port,
  8200.
- `openbao_credential_staging_dir` — controller-side directory where
  rotation runs drop one `<approle>-role-id` and one
  `<approle>-secret-id` file per operator-facing AppRole, mode `0600`.
  Default: `tmp/openbao-credentials` under the playbook. The operator
  captures each into its destination and `shred -u`s the directory
  afterwards.
- `openbao_retire_root_token` — when `true` and
  `openbao_admin_token` is the root token, revokes it via
  revoke-self. One-shot; set only once admin AppRole creds are in
  vault.
- `openbao_ufw_enable` — `false` by default (rules written, ufw not
  activated). Flip to `true` to lock the host down to the allow-list
  in `tasks/ufw.yml`. Doing so closes wrkdev's SSH path to
  `srvvaultN`; future runs must come through srviac/Jenkins.

OIDC inputs (Keycloak-backed login — see §OIDC below):

- `openbao_oidc_client_secret_leaf` — the leaf under `openbao_kv_mount`
  whose `client_secret` key holds the Keycloak client secret. Default
  `rotator/oidc-auth-client`, SecretRotator's leaf. While the leaf is
  absent or holds no `client_secret`, the whole OIDC provisioning skips.
- `openbao_oidc_discovery_url` — Keycloak realm issuer URL
  (`https://<keycloak>/realms/<realm>`). Set in
  `group_vars/openbao.yml` plaintext.
- `openbao_oidc_client_id` — defaults to `openbao`.
- `openbao_oidc_default_role` / `openbao_oidc_admin_bound_group` /
  `openbao_oidc_admin_policies` — default to `openbao-admin` 1:1:1.
- `openbao_oidc_admin_user_claim` / `_groups_claim` — defaults
  `preferred_username` / `groups`; match the Keycloak mappers.
- `openbao_oidc_admin_token_ttl` / `_max_ttl` — default 1h / 8h.
- `openbao_oidc_admin_redirect_uris` — defaults cover the UI callback
  and `bao login -method=oidc`'s localhost:8250.

Backup pipeline inputs:

- `openbao_backup_server_url` — in-cluster backup-server base URL
  (default `https://backup-server.home`); every backup POSTs here.
- `openbao_backup_oncalendar` / `openbao_backup_randomized_delay` —
  systemd `OnCalendar` + `RandomizedDelaySec` for the timer. Defaults
  fire before the staggered unattended-reboot windows.
- `openbao_backup_staging_dir` — controller-side directory the three
  backup inputs are staged through (default: the playbook's `tmp/`).
  See §Backup pipeline.
- `openbao_backup_secret_id` — the `backup` secret_id that
  `playbooks/openbao-backup-secret-id.yml` proves and writes on every
  node. Passed in an extra-vars file, never on the command line. See
  §Backup pipeline, "SecretRotator's delivery".

The pipeline takes no group_vars/vault input of its own: it consumes
the `backup` AppRole creds (provisioned by the auth tasks) and the
backup-server upload token captured by `site-openbao.yml` Play 0 from
`terraform output openbao_backup_token`.

## First-apply procedure

Run-once, operator-driven, with the bootstrap-captured root token.
Two applies separate the provisioning from the retire so the operator
can capture the admin AppRole creds into vault between them.

1. **Provision auth + mint creds:**

   ```
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml \
       -e openbao_admin_token=<root token from Roboform> \
       -e openbao_rotate_secret_ids=true
   ```

   `approle.yml` writes the freshly minted role_ids + secret_ids for
   `openbao-admin`, `iac-agent`, `jenkins`, `eso`, `eso-dev` and
   `rotator` to mode-`0600` files in `openbao_credential_staging_dir`
   (`ansible/tmp/openbao-credentials/` by default). Nothing is printed
   to stdout. `backup` is excluded — `backup.yml` delivers its creds
   directly to each node.

2. **Vault the admin AppRole creds** into
   `inventories/prd/group_vars/openbao.yml`:

   ```
   ansible-vault encrypt_string --name openbao_admin_role_id   "$(cat tmp/openbao-credentials/openbao-admin-role-id)"
   printf '%s' "$(cat tmp/openbao-credentials/openbao-admin-secret-id)" | ansible-vault encrypt_string --stdin-name openbao_admin_secret_id
   ```

   The secret_id goes in on stdin (`--stdin-name`; `printf` is a shell
   builtin), so it is on no process's argv.

   Commit. The drift cycle now authenticates via the admin AppRole.

3. **Paste the iac-agent creds** into `srviac:/etc/iac/secrets.yaml`
   (`OPENBAO_ROLE_ID`, `OPENBAO_SECRET_ID`). Paste the jenkins,
   eso and eso-dev creds into their respective consumer configs (Jenkins Vault
   plugin, ESO SecretStore CR). Write the rotator's into the KV leaf
   `iac/rotator-approle` (keys `role_id` and `secret_id`), as
   [`secret-rotator-go-live.md`](../../../docs/runbooks/secret-rotator-go-live.md)
   does. Source each value from the matching
   `<approle>-role-id` / `<approle>-secret-id` file under
   `tmp/openbao-credentials/`.

4. **Wipe the staging directory** once every credential is captured:

   ```
   shred -u tmp/openbao-credentials/*
   ```

   secret_ids are not recoverable from OpenBao after the files are
   gone — re-run step 1 to mint fresh ones if a capture was missed.

5. **Retire the root token:**

   ```
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml \
       -e openbao_admin_token=<root token> \
       -e openbao_retire_root_token=true
   ```

   This revokes the root token via `revoke-self`. Delete the
   Roboform entry afterwards; the recovery keys (Shamir 3-of-5) can
   mint a new root token if needed.

6. **Flip ufw on** when ready — see the next section.

## Locking down with ufw

`openbao_ufw_enable` defaults to `false`: the role inserts the allow
rules on every apply but never activates ufw. To lock the host down:

```
poetry run ansible-playbook playbooks/site-openbao.yml --diff \
    -e openbao_ufw_enable=true
```

**Consequence**: 22/tcp gets locked to `srviac` only. Future
`ansible-playbook` runs from `wrkdev` will fail to reach `srvvaultN`;
all OpenBao management must flow through `iac` on `srviac` (the
Jenkins-driven pipelines or interactive `iac` from VSCode Remote-SSH
into the Jenkins agent VM). Disable ufw out-of-band (`ufw disable`)
to break-glass.

## OIDC (Keycloak-backed UI + CLI login)

OIDC is opt-in. `tasks/oidc.yml` reads the client secret from the KV
leaf `openbao_oidc_client_secret_leaf` (`kv/rotator/oidc-auth-client`)
with the role's token, in check mode too. While that leaf is absent
or holds no `client_secret`, it prints `… holds no client_secret
(HTTP <status>)` and `OIDC provisioning skipped`, and leaves the OIDC
auth method, config and admin role as they are: it never writes an
empty secret. A read answered with anything but 200 or 404 fails the
run. The defaults wire a 1:1 mapping: the Keycloak group `openbao-admin` →
OpenBao OIDC role `openbao-admin` → OpenBao policy `openbao-admin`. Adding
a second persona later means another group + another OIDC role + another
policy; the defaults are parameterised so a sibling task file can stand
up additional roles without forking the admin path.

Prerequisites on the Keycloak side (one-time, done out of band):

1. Group `openbao-admin` exists; the operator's user is a member.
2. Client `openbao` exists, confidential, with redirect URIs:
   - `https://secrets/ui/vault/auth/oidc/oidc/callback`
   - `http://localhost:8250/oidc/callback`
3. A Group Membership mapper on the client emits the `groups` claim
   into both the ID token and the access token, with **Full Group
   Path = off** (so values look like `openbao-admin`, not
   `/openbao-admin`).

First-apply procedure:

1. **Store the client secret** in the leaf, key `client_secret`: the
   secret on the `openbao` client's Credentials tab in Keycloak.
   [`secret-rotator-kinds.md`](../../../docs/runbooks/secret-rotator-kinds.md#keycloak-client)
   § `keycloak-client` copies it there through the rotator's Keycloak client; by hand:

   ```
   read -rs s && printf %s "$s" | bao kv put -mount=kv rotator/oidc-auth-client client_secret=-; unset s
   ```

2. **Set the discovery URL** in `inventories/prd/group_vars/openbao.yml`
   (plaintext — it's not a secret):

   ```yaml
   openbao_oidc_discovery_url: "https://<keycloak-host>.home/realms/<realm>"
   ```

   Use the realm's issuer URL — the same value Keycloak prints under
   *Realm settings → OpenID Endpoint Configuration*'s `issuer` field.

3. **Commit** it.

4. **Apply.** Same playbook, no extra flags:

   ```
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml --limit openbao
   ```

   The provisioning runs on the bootstrap host; reads/writes go through
   Raft and replicate to followers. Every real run re-writes the
   config (the client secret isn't readable through the API, so we
   always write — cheap server-side, keeps the leaf's secret
   authoritative), but reports changed only when the discovery URL,
   client id or default role differ. The admin role is written only
   when it differs. A `--check` run reports either difference as a
   change.

5. **Verify** by hitting `https://secrets/` in a browser — pick
   "Sign in with OIDC", leave the role field blank (the default is
   set), authenticate against Keycloak. The resulting token should
   carry the `openbao-admin` policy.

   For CLI: `BAO_ADDR=https://secrets bao login -method=oidc`.

Rotation is SecretRotator's, by its `keycloak-client` kind, every 14
days once the rotator's `kinds_enabled` lists that kind. Its plan of
`rotator/oidc-auth-client` has Keycloak regenerate the `openbao`
client's secret, which ends the old one, writes the new one to the
leaf, then writes it into `auth/oidc/config`, keeping every other
field of the config it reads first. OIDC login fails between the
regenerate and that write. The `rotator` policy's `read` and `update`
on `auth/oidc/config` (`templates/rotator-policy.hcl.j2`) allow it,
so a converge must have written that policy before the kind first
rotates the leaf. No re-apply follows a rotation: the next converge
writes the same secret from the leaf. A secret changed in Keycloak by
hand goes into the leaf, then a re-apply writes it; the apply reports
the config task ok, as nothing readable changed.

## Backup pipeline

A daily systemd timer on each node runs a leader-guarded backup to
the in-cluster backup-server — a `.tgz` bundling a native Raft
snapshot (the restore artifact) and a plaintext JSON export (KV tree,
policies, auth methods, mounts) for break-glass reads. SecretRotator
starts the same `openbao-backup.service` for the backup its runs end
with ([`openbao.md`](../../../docs/runbooks/openbao.md) §5), so that the
newest backup has what the run rotated. Bring it online after the
cluster is provisioned:

1. **Mint the upload credential** (operator runs Terraform):

   ```
   cd terraform/prd && terraform apply
   ```

   This creates `homelab_backup_credential.openbao` and exposes the
   scope-bound token as the `openbao_backup_token` output.

2. **Provision the backup AppRole + deploy the timer:**

   ```
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml \
       --diff -e openbao_rotate_secret_ids=true
   ```

   Play 0 stages the token; `approle.yml` mints the `backup` secret-id
   and stages it with the role_id; `backup.yml` on each node proves the
   staged secret_id with an AppRole login, then delivers all three to
   `/etc/openbao/` and enables `openbao-backup.timer`. The
   rotate flag is required only on this first run — it is what mints
   the `backup` secret-id.

Steady-state applies need no flag: the role_id re-delivers
idempotently, the secret-id file persists, the timer stays enabled.
To rotate the upload token, `terraform taint
homelab_backup_credential.openbao` then re-apply both steps.

**Credential transport.** The three inputs reach each node through
controller-side staging files in `openbao_backup_staging_dir` (the
playbook's `tmp/`): `approle.yml`, on the bootstrap host, writes the
`backup` AppRole `role_id` every provisioning run and the `secret_id`
on rotation runs; `site-openbao.yml` Play 0 writes the upload token.
`backup.yml` on every node reads them back. The handoff cannot use
`hostvars` — the values are `no_log`, and ansible-core 2.20 no longer
exposes `no_log` data across hosts. The staging files persist: they
are the rendezvous between the bootstrap host's converge and the
later `serial: 1` batches, and they keep `backup.yml` evaluable under
a drift `--check`. `tmp/` is gitignored.

**Proving a staged secret_id.** A staged secret_id outlives the
rotation run that minted it, so a leftover file in a persistent
checkout could otherwise install a dead credential. Before installing
it, each node's `backup.yml` pass logs in with the staged `role_id` and
`secret_id` at `openbao_admin_api_addr`, under `--check` too. It then
revokes the token it got back, which is why the `backup` policy grants
`auth/token/revoke-self`, and fails the run if that revoke does. The
login's answer decides the rest:

- **200** — the secret_id is delivered.
- **400** (the AppRole rejects the pair) — the run fails at `Refuse a
  staged backup secret_id the backup AppRole rejects`. A staged
  secret_id goes stale once SecretRotator has delivered a newer one;
  the message says to delete `tmp/openbao-backup-secret-id` then, and
  otherwise to mint for `backup` alone with
  `-e openbao_rotate_secret_ids=true`. Nothing is re-minted without
  that flag.
- **403 `permission denied`** (no AppRole auth mounted, as on a
  whole-cluster recovery converge before the snapshot restore) —
  nothing is installed, the run goes on, and it prints `Backup AppRole
  secret_id not delivered`. A converge after the restore delivers it
  ([`openbao.md`](../../../docs/runbooks/openbao.md) §3).
- **Anything else** (OpenBao unreachable or sealed) — the run fails
  with the status and OpenBao's error text.

With no staged secret_id, a node that already holds one keeps it.

**SecretRotator's delivery.** SecretRotator rotates the `backup`
secret_id: it mints the new one itself and hands it to
`playbooks/openbao-backup-secret-id.yml` (tag
`openbao_backup_secret_id`) as `openbao_backup_secret_id`, in a `0600`
extra-vars file. The playbook runs `tasks/backup-secret-id.yml` on
every node and nothing else of the role: it mints nothing and
converges nothing. Each node logs in with its own
`/etc/openbao/backup-role-id` and the secret_id, revokes that token,
then writes `/etc/openbao/backup-secret-id`. A node without
`backup-role-id`, whose pipeline `backup.yml` has not configured, is
refused. The play is `any_errors_fatal`, so a node that fails before
the write leaves all three as they were.

**When a backup fails.** The unit fails, and its journal
(`journalctl -u openbao-backup`) names the call that broke. An OpenBao
call is named by method and path, with the HTTP status and OpenBao's
error strings (`POST auth/approle/login failed: HTTP 400: invalid role
or secret ID`). A call with no complete response logs curl's exit
code, and the upload logs its URL and status alone. No response body,
token or secret_id is logged.

**What counts as an upload for SecretRotator.** A follower's run ends
well too, so SecretRotator goes by the journal: a node has uploaded when
its unit succeeded and its last line begins `openbao-backup: backup
uploaded`. Those words in `templates/openbao-backup.sh.j2` change
together with SecretRotator's `src/secret_rotator/backup.py`; otherwise
every run reports the snapshot as not uploaded.

**Freshness.** The upload declares `valid_for=52h` (`UPLOAD_VALID_FOR`
in the wrapper). `backup-server` records it beside the backup, and
production Prometheus raises `BackupOverdue` once 52 h pass without a
new `openbao` backup landing, from the timer or from a SecretRotator
run: one night without either stays quiet, two in a row alert. The alert
watches what landed in cloud storage, not the nodes' unit status, so the
followers' exit 0 hides nothing. Triage:
[`backup-freshness.md`](../../../docs/runbooks/backup-freshness.md).

## Bootstrap procedure

One-time, operator-driven, before this role's first apply. Mirrored in
the phase-2 doc §Bootstrap procedure.

1. **Generate the seal key** off the controller, on a host the
   operator trusts (operator workstation is fine):

   ```bash
   openssl rand -out /tmp/openbao-static.key 32
   ```

2. **Encrypt with ansible-vault** and copy the passphrase to Roboform:

   ```bash
   ansible-vault encrypt /tmp/openbao-static.key
   cp /tmp/openbao-static.key /work/Ansible/ansible/roles/openbao/files/static.key
   shred -u /tmp/openbao-static.key   # original cleartext gone
   ```

3. **Set the key identifier** in
   `inventories/prd/group_vars/openbao.yml`:

   ```yaml
   openbao_seal_current_key_id: "20260521-1"
   ```

4. **Wire the role into the playbook** —
   `playbooks/site-openbao.yml`'s converge play has a placeholder
   comment between `managed_filesystems` and `ssh_host_cert` where the
   role include goes.

5. **Commit** all of (2)–(4) in one go. This is the only window where
   the cleartext seal key exists outside Roboform's passphrase before
   the role takes over.

6. **First apply** (operator runs):

   ```
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml --ask-vault-pass --diff
   ```

   On `srvvault1` the role inits the cluster; `srvvault2` and
   `srvvault3` then Raft-join (the converge play runs `serial: 1`,
   so srvvault2/3's elect-bootstrap probe sees srvvault1 already
   initialized and routes through `tasks/join.yml`).

7. **Capture** the init output into Roboform — root token + 5 recovery
   keys — and delete the staged file:

   ```bash
   ssh srvvault1 sudo cat /dev/shm/openbao-init.json
   ssh srvvault1 sudo rm  /dev/shm/openbao-init.json
   ```

8. **Verify auto-unseal across a reboot** of `srvvault1`. After reboot, `bao status` (with
   `BAO_ADDR=https://srvvault1.home:8200`) reports `Sealed: false`
   without any operator action.

## Notes

- **disable_mlock = true.** The .deb's systemd unit doesn't grant
  `CAP_IPC_LOCK` and sets `MemorySwapMax=0` (swap off at the cgroup
  level), and OpenBao's integrated-storage guidance recommends
  `disable_mlock = true` for the same reasons. The role's HCL
  template sets it explicitly.

- **Seal-key ownership.** The phase doc and the
  [`openbao-static-seal`](../../../../AnsibleSpecs/slices/completed/openbao-static-seal.md)
  slice pin the seal key at `root:openbao 0440`. This role installs
  it as `openbao:openbao 0400` instead — the .deb postinst runs
  `chown --recursive openbao:openbao /etc/openbao` on every
  install/upgrade, so the slice's ownership would drift on every
  dpkg run. `0400 owner=openbao` is equally tight (only the openbao
  process reads it; root can read anything) and stays stable.

- **Upgrade flow.** Bump `openbao_version` + `openbao_deb_sha256`
  together; the next `IaC/Scheduled Drift` cycle downloads the new
  `.deb`, sha256-verifies, and reinstalls. The bundled systemd unit
  restarts on `state: present` only when the package version actually
  changes; config/cert/seal-key drift triggers their own handlers.
