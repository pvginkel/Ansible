# OpenBao operator runbook

Day-to-day administration and disaster recovery for the homelab
OpenBao cluster. Read this when you need to reach the cluster as an
admin, recover a lost node, recover the whole cluster, or read a
secret out of a backup.

Design context:
[`../../../AnsibleSpecs/phases/completed/openbao.md`](../../../AnsibleSpecs/phases/completed/openbao.md),
"Secrets — OpenBao" and "OpenBao backup / DR" in
[`../../../AnsibleSpecs/decisions.md`](../../../AnsibleSpecs/decisions.md),
and the role README at
[`../../ansible/roles/openbao/README.md`](../../ansible/roles/openbao/README.md).
The IaC-agent escape hatch is [`iac-cold-boot.md`](iac-cold-boot.md).

## Conventions

- The operator runs every `terraform` and `ansible-playbook`
  invocation. Claude prepares changes; it does not apply them.
- "Roboform" is the password manager of record: it holds the
  ansible-vault passphrase, the Shamir recovery keys (3-of-5), and
  the age private key for backup decryption.
- Ansible runs from `ansible/`; Terraform from `terraform/prd/`.
- Once `openbao_ufw_enable` is `true`, `srvvaultN` SSH is reachable
  from `srviac` only — drive recovery from `srviac` (or flip ufw off
  out-of-band first; see the role README §Locking down with ufw).

## Cluster facts

| Host | VMID | PVE node | IPv4 | Raft role |
|---|---|---|---|---|
| `srvvault1` | 913 | `pve` | `10.1.0.40` | bootstrap candidate |
| `srvvault2` | 914 | `pve1` | `10.1.0.41` | — |
| `srvvault3` | 915 | `pve2` | `10.1.0.42` | — |

- **Client endpoint**: `https://secrets/` — leader-tracking VIP
  `secrets.home` (`10.1.0.39`), HAProxy 443 → 8200.
- **Direct node API**: `https://srvvaultN.home:8200`.
- **Seal**: static auto-unseal. The key is ansible-vault'd at
  `roles/openbao/files/static.key`; its id is
  `openbao_seal_current_key_id` in
  `inventories/prd/group_vars/openbao.yml`.
- **Root token**: retired on 2027-01-01, at 18:14 UTC; no token has the
  policy `root` since. Mint a fresh one from the
  Shamir recovery keys with `bao operator generate-root` when an
  admin path outside the `openbao-admin` AppRole is needed. A node
  refuses that command until its config allows it: §3 step 5 has the
  way.
- **OS updates**: `unattended-upgrades` installs them at 23:30, 00:00
  and 00:30 on `srvvault1`, `2` and `3`, and reboots a node that asks
  for it four hours later. All are local times. An install can restart
  `haproxy`, `keepalived` and `sshd` and execute systemd again. On the
  leader, the address of `https://secrets` then moves: for about 0.6 s no
  node has it, for about 4 s a follower does, which answers too, and then
  the leader again. Each move cuts the connections open at that moment.
  OpenBao itself isn't restarted. SecretRotator's nightly run at 05:30 UTC
  stays clear of the updates, and waits such a gap out.
- **Convergence playbook**: `playbooks/site-openbao.yml` — runs
  bootstrap → baseline → managed_filesystems → openbao →
  ssh_host_cert against the `openbao` group.
- **Listener cert renewal**: `playbooks/renew-internal-tls.yml`, run
  weekly by `IaC/Scheduled Certs`, reissues the listener leaf on each
  peer once it is inside its 14-day window. It reaches the hosts over
  the plain `ansible.cfg` args — no Terraform `known_hosts` handoff, no
  Proxmox credentials — so it can run without the setup
  `site-openbao.yml` needs. The window allows two attempts before a leaf
  lapses, so a red Friday is worth chasing before the next one. The
  daily `IaC/Scheduled Drift` build reds once a peer's leaf is under
  7 days — a Friday that was missed, not one still to come. A leaf that
  has already lapsed: [`internal-tls-expiry.md`](internal-tls-expiry.md).

## 1 — Admin access

Routine reads/writes go through a consumer's AppRole, not an admin
session. For interactive administration:

- **Web UI** — `https://secrets/ui/` in a browser. The listener cert
  chains to the homelab CA, so it validates on any `.home` client
  with the CA trust root. Log in with the `openbao-admin` AppRole or
  a recovery-key-minted root token.
- **CLI** — on a host with `/usr/bin/bao` (every `srvvaultN`, or
  `srviac`):

  ```bash
  export BAO_ADDR=https://secrets
  read -rs secret_id    # paste the openbao-admin secret_id, then Enter
  export BAO_TOKEN=$(printf '%s' "$secret_id" | bao write -field=token auth/approle/login \
      role_id=<openbao-admin role_id> secret_id=-)
  unset secret_id
  ```

  `secret_id=-` reads the value from stdin, and `printf` is a shell
  builtin, so the secret_id is in neither the host's shell history nor
  its process table — the same route `scripts/bao-login.sh` takes.

  AppRole login is `bao write auth/approle/login`, not
  `bao login -method=` — the CLI's `-method` flag has no approle
  handler. The `openbao-admin` creds are ansible-vault'd inline in
  `inventories/prd/group_vars/openbao.yml`; read them back with:

  ```bash
  cd ansible && poetry run ansible srvvault1 -m debug \
      -a 'msg="role_id={{ openbao_admin_role_id }} secret_id={{ openbao_admin_secret_id }}"'
  ```

## 2 — Single-node loss

One `srvvaultN` is gone (PVE host down, disk failure, corruption).
The other two hold quorum, the VIP rides the surviving leader, and
clients are unaffected. One more node down stops OpenBao, so leave the
other two alone until the node is back. Goal: rebuild the node and
return it to a voter. It takes about 11 minutes
([Drill log](#drill-log)).

1. **Recreate the VM.** Terraform refuses to replace a prd VM, so
   destroy it on Proxmox first if it is still there, then apply —
   Terraform's refresh finds it gone and recreates it. Its `vm_id` and
   `pve_node` are under its key in `terraform/prd/vms.tf`:

   ```bash
   ssh root@<pve_node> 'qm stop <vm_id> && qm destroy <vm_id>'
   cd terraform/prd && terraform apply
   ```

2. **Converge the node.** A full run is safe — the two healthy nodes
   reconverge to a no-op:

   ```bash
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml
   ```

   `elect-bootstrap.yml` probes all peers, sees the cluster already
   initialized, and routes the rebuilt node through `join.yml` — it
   targets a live initialized peer, so this works even when the
   rebuilt node is `srvvault1`. The leader then streams the Raft
   snapshot and the static seal auto-unseals the node. The node's own
   journal (`journalctl -u openbao`) shows it as `storage.raft:
   Installed remote snapshot`.

   (To converge only the rebuilt node, add
   `--limit '<srvvaultN>,localhost'` — `localhost` must stay in the
   limit or Play 0's known-hosts seeding is skipped.)

3. **Give it its backup login.** The converge prints `OpenBao backup
   pipeline not configured` for the rebuilt node: it holds no `backup`
   secret_id, and a converge mints none. Without one, no backup is made
   once this node leads. Copy the one the other nodes hold, which goes
   over stdin and shows nowhere:

   ```bash
   ssh ansible@<other srvvaultN> 'sudo cat /etc/openbao/backup-secret-id' \
     | ssh ansible@<srvvaultN> 'sudo install -o openbao -g openbao -m 0400 /dev/stdin /etc/openbao/backup-secret-id'
   ssh ansible@<srvvaultN> 'sudo stat -c "%s bytes" /etc/openbao/backup-secret-id'
   ```

   Expect `36 bytes`; `0 bytes` means the other node gave nothing. Then
   converge as in step 2 again, and see the timer:

   ```bash
   ssh ansible@<srvvaultN> 'systemctl list-timers openbao-backup.timer --no-pager'
   ```

   Expect one timer with a next run.

4. **Verify.**

   ```bash
   BAO_ADDR=https://srvvaultN.home:8200 bao operator raft list-peers
   bao operator raft autopilot state
   ```

   Expect three voters, `Healthy: true` and `Failure Tolerance: 1`.
   Confirm the VIP never moved off a surviving node (`ip -br addr show`
   on each), and that a known secret reads back on the rebuilt node.

## 3 — Whole-cluster loss

All three nodes are gone simultaneously. The cluster is rebuilt empty
and the latest backup's Raft snapshot is restored into it.

1. **Fetch and unpack the latest backup.** `backup-server` is
   upload-only — pull the object from the rclone destination it
   ships to (`backupServer.rcloneRemote` in HomelabAppsDeploy's `storage/config/prd/values.yaml`).
   The newest `openbao/<ts>_openbao-backup.tgz.age` is the one you
   want, not the `.metadata.json` file beside it:

   ```bash
   age -d -i <age-key-from-Roboform> \
       openbao/<ts>_openbao-backup.tgz.age > openbao-backup.tgz
   tar xzf openbao-backup.tgz        # yields raft.snap + *.json
   ```

   Note its `<ts>`, the backup's time in UTC: step 8 asks for it.

2. **Rebuild all three VMs.** Destroy each `srvvaultN` still on
   Proxmox (`vm_id` and `pve_node` under its key in
   `terraform/prd/vms.tf`), then apply; Terraform recreates the three:

   ```bash
   ssh root@<pve_node> 'qm stop <vm_id> && qm destroy <vm_id>'   # each srvvaultN still on Proxmox
   cd terraform/prd && terraform apply
   ```

3. **Converge a fresh empty cluster.** Same seal key, so it
   auto-unseals; `srvvault1` initialises, `srvvault2/3` join:

   ```bash
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml
   ```

   Take the fresh root token from the init output into a variable,
   without showing it — it authorises the restore in the next step.
   Don't run the `cat` of that file that the playbook's message
   proposes: it prints the token.

   ```bash
   root=$(ssh srvvault1 sudo cat /dev/shm/openbao-init.json | jq -r .root_token)
   ```

   This converge leaves the backup pipeline unconfigured. The empty
   cluster has no AppRole auth to prove a staged backup secret_id
   against, so it prints `Backup AppRole secret_id not delivered`, or
   `OpenBao backup pipeline not configured` when none is staged.
   Step 7 delivers it.

   Until the next step is done, the empty cluster already answers on
   `https://secrets`, where no login works.

4. **Restore the snapshot.** It goes over the API, so `raft.snap`
   stays where step 1 put it. Give it to the node that leads: this
   prints `false` for that one. It is `srvvault1`, unless the
   converge's restarts have moved the lead:

   ```bash
   for n in 1 2 3; do curl -s https://srvvault$n.home:8200/v1/sys/health | jq .standby; done
   ```

   ```bash
   BAO_ADDR=https://srvvault1.home:8200 BAO_TOKEN=$root \
       bao operator raft snapshot restore raft.snap
   unset root
   ```

   Then restart each of the two standbys, one after the other. Until
   then it can't write its audit log, `failed to persist salt: cannot
   write to readonly storage` in its journal, so it refuses what is
   asked of it directly with `500` and `internal error`. Its health
   shows nothing of that, and neither does `https://secrets`, which
   goes to the leader:

   ```bash
   ssh srvvaultN sudo systemctl restart openbao; sleep 15
   curl -s -o /dev/null -w '%{http_code}\n' https://srvvaultN.home:8200/v1/sys/generate-root/attempt
   ```

   `405` is right, and `500` means the restart is still owed.

   The restore replaces cluster state with the snapshot's. The fresh
   root token is overwritten in the process; from here authenticate
   as the `openbao-admin` AppRole (step 5). The fresh init file at
   `/dev/shm/openbao-init.json` is now stale — leave it; tmpfs clears
   on reboot and the keys it holds are inert.

   Every AppRole is back with the secret_ids it held at the snapshot.
   A consumer outside OpenBao keeps the secret_id it was last given,
   so a consumer whose AppRole was rotated after the snapshot is
   rejected. Every SecretRotator run ends with a backup, so there may
   be none (step 8). Steps 5 to 8 give each rejected consumer a fresh
   one:
   `openbao-admin` first, because the playbook logs in with it; then
   `iac-agent` by the playbook, because srviac resolves the rotator's
   own credentials through it; then the rest with the rotator. The
   rotator's own pair needs nothing: it lives in
   `kv/iac/rotator-approle`, restored together with its AppRole.

5. **The admin AppRole.** From the Ansible checkout, define `drop`,
   which steps 5 to 8 use, then log in:

   ```bash
   drop() { for a in $(bao list -format=json "auth/approle/role/$1/secret-id" | jq -r '.[]'); do
       bao write "auth/approle/role/$1/secret-id-accessor/destroy" secret_id_accessor="$a"; done; }
   . scripts/bao-login.sh
   ```

   `drop` destroys every secret_id an AppRole holds. Run it only for
   an AppRole whose consumer is rejected: then no consumer holds any
   of them, and the rotator's mint for `openbao-admin`, `iac-agent`,
   `jenkins` and `backup` fails while the role holds more than one.

   `bao-login: BAO_ADDR=…` means the inventory's `openbao-admin`
   secret_id still logs in: go to step 6. `approle login failed`
   means the snapshot predates the admin's last rotation. The
   `openbao` role then skips every auth task without failing, so the
   playbook runs below would deliver nothing. Mint a root token from
   the Shamir recovery keys in Roboform, 3 of 5.

   OpenBao refuses `bao operator generate-root` by default since
   2.5.3 (`disable_unauthed_generate_root_endpoints`), on the VIP and
   on each node. So one node allows it for the length of this step. It
   must not be the leader: `standby` has to read `true` here, else
   take another node, in the blocks below too.

   **Tried on 2027-01-01,** with the cluster up: three of the keys in
   Roboform made a root token on `srvvault3`, which was ended at once.
   A script opened and closed the node as here, and made the token over
   the API. The `bao` commands below were run on a test node of the same
   version, 2.5.4.

   ```bash
   curl -s https://srvvault3.home:8200/v1/sys/health | jq .standby
   ssh srvvault3 "sudo sed -i '/tls_disable_client_certs/a\  disable_unauthed_generate_root_endpoints = false' /etc/openbao/openbao.hcl && sudo systemctl restart openbao"
   sleep 15
   export BAO_ADDR=https://srvvault3.home:8200
   (umask 077; bao operator generate-root -init -format=json >/dev/shm/genroot.json)
   jq -c '{started, progress, required}' /dev/shm/genroot.json
   ```

   `{"started":true,"progress":0,"required":3}` is right.
   `unsupported operation` means the line is not in the file, or the
   node has not restarted. systemd refuses a fourth start within a
   minute, and the node then stays down: `sudo systemctl reset-failed
   openbao`, and restart it again. Then type one recovery key at each
   of the three prompts, in b64 or in hex; the last line must have
   `"complete":true`. `root generation aborted` at the third means that
   at least one of the three is wrong, and not which. Start again:
   `bao operator generate-root -cancel`, the `-init` line above, and
   this block with three different keys:

   ```bash
   for i in 1 2 3; do read -rsp "recovery key $i: " s; echo
     (umask 077; printf %s "$s" | bao operator generate-root -format=json \
       -nonce="$(jq -r .nonce /dev/shm/genroot.json)" - >/dev/shm/genroot-$i.json)
     jq -c '{progress, required, complete}' /dev/shm/genroot-$i.json; done; unset s
   export BAO_TOKEN=$(jq -j .encoded_token /dev/shm/genroot-3.json \
     | bao operator generate-root -decode=- -otp="$(jq -r .otp /dev/shm/genroot.json)")
   rm /dev/shm/genroot.json /dev/shm/genroot-*.json
   ```

   Close the node again. Where no token was made, first run `bao
   operator generate-root -cancel`: the leader keeps the attempt, and
   the restart of this node doesn't end it. The `curl` must answer
   `405`:

   ```bash
   ssh srvvault3 "sudo sed -i '/disable_unauthed_generate_root_endpoints/d' /etc/openbao/openbao.hcl && sudo systemctl restart openbao"
   sleep 15
   curl -s -o /dev/null -w '%{http_code}\n' https://srvvault3.home:8200/v1/sys/generate-root/attempt
   export BAO_ADDR=https://secrets
   ```

   Drop the admin's, then mint a fresh one straight into the vault
   format:

   ```bash
   drop openbao-admin
   bao write -f -field=secret_id auth/approle/role/openbao-admin/secret-id \
       | (cd ansible && poetry run ansible-vault encrypt_string --stdin-name openbao_admin_secret_id)
   ```

   Replace the `openbao_admin_secret_id: !vault |` block in
   `ansible/inventories/prd/group_vars/openbao.yml` with the printed
   one, commit and push. Then retire the root token and log in as the
   admin:

   ```bash
   bao token revoke -self
   unset BAO_TOKEN && . scripts/bao-login.sh
   ```

   **A backup from before 2027-01-01, 18:14 UTC, brings the cluster's
   first root token back,** the one of 2026-05-21 08:55:09 UTC, which
   never expires. End it again by its accessor, which needs no root
   token. The first command names every token with the policy `root`,
   and must print nothing once the second has run:

   ```bash
   bao list -format=json auth/token/accessors | jq -r '.[]' | while read -r a; do
       bao write -format=json auth/token/lookup-accessor accessor="$a" </dev/null \
         | jq -r '.data | select(.policies | index("root")) | "\(.accessor) \(.path) \(.creation_time | todate)"'; done
   bao write auth/token/revoke-accessor accessor=<accessor>
   ```

   Steps 6 to 8 use `drop` under this admin session.

6. **The `iac-agent` AppRole.** If srviac runs on a cold boot's file,
   first put the one with the references back, by step 5 of
   [`iac-cold-boot.md`](iac-cold-boot.md). On the cold boot's, `iac`
   starts without a login to OpenBao, and this check shows nothing:

   ```bash
   ssh ansible@srviac 'sudo iac -c true'
   ```

   Exit 0 means srviac's `OPENBAO_SECRET_ID` still logs in: go to
   step 7. A failed OpenBao login means `iac-agent` was rotated after
   the snapshot. Drop its secret_ids and mint it alone:

   ```bash
   drop iac-agent
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml \
       -e openbao_rotate_secret_ids=true -e '{"openbao_rotate_secret_id_roles": ["iac-agent"]}'
   ```

   Put `tmp/openbao-credentials/iac-agent-secret-id` into srviac's
   `/etc/iac/secrets.yaml` as the `OPENBAO_SECRET_ID` literal, wipe
   the staging files with the `shred -u` the run's closing message
   prints, and run `iac -c true` again.

7. **Converge again, to deliver the backup credential.** The rebuilt
   nodes hold no backup secret_id: step 3 had no `backup` AppRole to
   prove one against. This converge authenticates as the
   `openbao-admin` AppRole, re-stages the restored `backup` role_id,
   and logs in with the staged secret_id before installing it:

   ```bash
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml
   ```

   The outcome depends on the checkout's `tmp/openbao-backup-secret-id`:

   - **Staged, and the restored role accepts it**: delivered to every
     node, with `openbao-backup.timer` enabled.
   - **Staged, and the restored role rejects it**: the run fails at
     `Refuse a staged backup secret_id the backup AppRole rejects`,
     naming `-e openbao_rotate_secret_ids=true`.
   - **None staged** (a fresh clone, as every Jenkins run is): the
     run completes with `OpenBao backup pipeline not configured`, and
     no timer is installed.

   For either of the last two, drop the `backup` secret_ids (no node
   holds one) and converge once more, minting for `backup` alone:

   ```bash
   drop backup
   cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml \
       -e openbao_rotate_secret_ids=true -e '{"openbao_rotate_secret_id_roles": ["backup"]}'
   ```

   It mints and stages a fresh `backup` secret_id, which every node
   proves and receives. Once the nodes hold it, delete the staged
   copy: the rotator's next `backup` rotation makes it stale, and a
   converge from a checkout holding a stale one fails at its login.

   ```bash
   shred -u tmp/openbao-backup-secret-id
   ```

8. **The rotations that the backup misses.** Every SecretRotator run
   ends with a backup (§5), so the newest one holds every rotation but
   those of two kinds of run: one whose backup failed, and one that was
   cut off before its backup. Nothing reports the second kind. So
   neither is looked for in a report: take the time in the backup's
   name (step 1), and see what ran after it. OpenBao has lost those
   rotations, while the consumers may hold the newer values.

   **The Ansible key comes first,** before any plan below and before
   the night's run. Its plan cannot repair it: the rotator logs in as
   `ansible` with the key the leaf holds. Compare that one with
   srviac's own copy, which every rotation switches and nothing writes
   from the leaf, so it is the key the hosts take:

   ```bash
   bao kv get -mount=kv -field=private iac/ansible-ssh-key | ssh-keygen -y -f /dev/stdin
   ssh ansible@srviac 'sudo ssh-keygen -y -f /var/lib/iac/ansible-ssh-key/id_ed25519_ansible'
   ```

   The same key in both, the `AAAA…` field: leave it as it is. The same
   holds where srviac has no copy and the leaf's is the key in
   `ansible/roles/bootstrap/files/ansible.pub` on `main`. Two different
   keys: the restore has set the leaf back to one the hosts no longer
   take. Write srviac's copy to the leaf and its catalog copy, without
   showing it:

   ```bash
   key=$(ssh ansible@srviac 'sudo cat /var/lib/iac/ansible-ssh-key/id_ed25519_ansible')
   printf '%s\n' "$key" | bao kv patch -mount=kv iac/ansible-ssh-key private=-
   printf '%s\n' "$key" | bao kv patch -mount=kv eso/prd/kubecoder/prd/catalog ssh-key-ansible=-
   unset key
   bao kv get -mount=kv -field=private iac/ansible-ssh-key | ssh-keygen -y -f /dev/stdin
   git fetch -q
   git show origin/main:ansible/roles/bootstrap/files/ansible.pub
   ```

   The two public halves carry the same key now. The next `iac` start
   on srviac takes it, and each KubeCoder environment at its next
   start, once ESO has synced the catalog.

   **Then what ran after the backup,** from a KubeCoder environment.
   `since` is the time in the backup's name:

   ```bash
   . scripts/rotator-agent.sh
   since=<ts>
   ```

   ```bash
   at=$(jq -rn --arg t "$since" '$t | strptime("%Y%m%dT%H%M%SZ") | mktime')
   jcurl '/job/IaC/job/Scheduled%20Secret%20Rotation/api/json?tree=builds[number,result,timestamp,duration,building]' \
     | jq -r --argjson at "$at" '.builds | reverse[]
         | select(.building or (.timestamp + .duration) / 1000 > $at) | "\(.number) \(.result)"' \
     | while read -r n result; do echo "build $n: $result"
         night "$n" </dev/null | grep -E '^(── |backup: |    rotated)'; done
   on_srviac "sudo journalctl _COMM=sudo --since @$((at - 1209600)) -o json --output-fields=MESSAGE,_PID" </dev/null \
     | jq -rs --argjson at "$at" 'def time: .__REALTIME_TIMESTAMP | tonumber / 1000000 | floor;
         map(select(.MESSAGE | type == "string")) | group_by([._BOOT_ID, ._PID])[]
         | (map(.MESSAGE | capture("(?<run>secret-rotator (run [\\w./-]+|ui))").run)[0] // empty) as $run
         | (map(select(.MESSAGE | endswith("session closed for user root")) | time)[0]) as $end
         | select($end == null or $end > $at)
         | "by hand: \($run), from \(.[0] | time | todate) to \(if $end then $end | todate else "no end" end)"'
   ```

   Elsewhere, read the same in Jenkins and in srviac's journal.

   - **The nightly builds** that ended after the backup was made. One
     with `backup: the OpenBao snapshot is uploaded by …` is the run
     that made it, or a later one: all its rotations are in a backup.
     Any other one, with `backup: the OpenBao snapshot is not uploaded:
     …` or without such a line, has lost its rotations. They are its
     plans, each a line `── <kind> plan of <leaf> (<keys>) · …`, that
     end in `rotated`, and one that the log breaks off in.
   - **The plans run by hand** that ended after it. `to no end` is one
     that was cut off, or still runs. `secret-rotator run <leaf>` names
     its leaf. What a session
     of the UI, `secret-rotator ui`, rotated is in no log: the operator
     who worked in it knows, and Grafana's `Secret rotation` dashboard
     has the day of each key's last rotation, until the next run
     replaces it with what OpenBao holds now.

   Nothing listed, or only the run that made the backup: no rotation is
   lost, and this step is done. Else run each lost one again, on
   srviac, one after the other (§5). For a vendor token that was pasted
   since, that takes a new token, since the store holds the one before
   it:

   ```bash
   ssh -t ansible@srviac secret-rotator-run <leaf>
   ```

   For an AppRole leaf, `rotator/approle/<role>`, run `drop <role>`
   first: its consumer holds a secret_id the store does not know.
   Steps 5 to 7 have done `openbao-admin`, `iac-agent` and `backup`,
   and `iac/rotator-approle` needs nothing, so skip those.

9. **Verify.**

   ```bash
   export BAO_ADDR=https://secrets
   bao operator raft list-peers      # three voters
   bao secrets list                  # kv/ present
   bao policy list                   # the seven role policies present
   # a real secret reads back: its keys' names, never its values
   bao kv get -format=json kv/<a known path> | jq -c '.data.data | keys'
   ```

   Run one backup on the node `list-peers` shows as leader:

   ```bash
   ssh srvvaultN sudo systemctl start openbao-backup.service
   ssh srvvaultN sudo journalctl -u openbao-backup -n 5 --no-pager
   ```

   Expect `openbao-backup: backup uploaded (…)`. A failed run names
   the call that broke.

   Each consumer logs in again: `iac -c true` on srviac exits 0
   (iac-agent), ClusterSecretStore `openbao-prd` reads `Valid` (eso),
   a `withVault` build passes (jenkins), and the backup run above
   uploaded (backup).

## 4 — Break-glass: read a secret without a cluster

The backup `.tgz` carries a plaintext `kv.json` alongside the
snapshot. To read one secret when no OpenBao is running — e.g. a
credential needed to bring the cluster itself back:

```bash
age -d -i <age-key-from-Roboform> \
    openbao/<ts>_openbao-backup.tgz.age | tar xzOf - kv.json \
    | jq '."kv/<path>"'
```

This is for reading, not restoring. A full recovery always goes
through the snapshot (§3).

## 5 — Rotation

SecretRotator rotates the secrets of the `kv` mount, by the
annotations of
[`secret-rotation/design.md`](../../../AnsibleSpecs/secret-rotation/design.md)
§5 on each key (below). Every night at 05:30,
`IaC/Scheduled Secret Rotation` runs it on srviac: it rotates each
key that is due, rolls the new value out to its consumers and stamps
the key. Its findings and failures go on one standing YouTrack card
tagged `Rotator Standing Card`, and to Telegram. Its switches (`dry_run`,
`paused`, `kinds_enabled`, `max_rotations_per_run`) are committed in
SecretRotator's `src/secret_rotator/switches.yaml`. Disabling the job
stops it at once. Bringing it up is
[`secret-rotator-go-live.md`](secret-rotator-go-live.md).

**Every run ends with a backup**, so that a restore loses no rotation.
It has two parts, and neither waits on the other's success:

- the OpenBao snapshot: the run starts `openbao-backup.service` on the
  nodes until one has uploaded. The timer at 02:00 stays beside it;
- srviac's `/etc/iac/secrets.yaml` with each reference's value in its
  place, uploaded to backup-server's scope `srviac-secrets`. srviac
  starts from it while OpenBao is down
  ([`iac-cold-boot.md`](iac-cold-boot.md)).

That holds for every nightly run, a dry run and one that found the lock
held among them, for `run <leaf>` once it has tried a plan, and in the
UI for each plan that has ended. Only a run that `paused` stopped takes
none. Each part is a line of the output, `backup: <part> is uploaded …`
or `backup: <part> is not uploaded: <why>`. A failed one is told in
Telegram too, and a nightly run's is on the standing card. It rolls
nothing back and changes no exit status, and the next run takes both
parts again. backup-server keeps the newest 100 of each.

The nightly run skips a due plan whose rollout targets are not Ready
with their Argo Application Healthy, or whose Argo Application to sync
(every `terraform` plan has one) is not Synced and Healthy.

A plan with a step on a VM that may be off starts with a `vm.start` of
that VM:

- srvk8sdev, off by default: the plans with a step on the dev cluster,
  which are the `k8s-sa-token` plans of the KubeCoder catalog's
  `kubeconfig` and `kubeconfig-dev-write`, the dev plans of `cephx` and
  `rgw-admin`, and the `approle` plan of `rotator/approle/eso-dev`;
- srvk8sdev and wrkdev, which runs by default: the plans of `ssh-key`
  and `operator-password`. `ssh-key` has the scratch VMs too, while
  they exist.

It starts the VM through its PVE node if it is stopped, then waits up
to 15 min until what the plan acts on in it answers, for a minute
without a break if the plan started the VM. Once the plan is
done, rolled back or stopped failed, the rotator shuts the VM down
again if the plan started it; one it found running stays running. If
the VM does not answer within the 15 min, the nightly run skips the
plan, and `run <leaf>` fails it. A skipped plan changes nothing and
rolls nothing back. The standing card lists it with the reason,
Telegram does not, and it is due again the next night;
`secret-rotator run <leaf>` runs it by hand.

A VM that the rotator started and could not shut down, srvk8sdev,
wrkdev or a scratch VM, stays the rotator's until it is down; the
rotation itself stands. The rotator tries again when the
next plan with a step on that VM ends, and after the plans of every
nightly run, but for a dry run. Until it is down, each night has it on
the standing card under *VMs left up*, with the day of the first
failed shutdown and why the last one failed. Telegram says nothing of
it.

- To take it down sooner, shut it down by hand. The next nightly run
  that is no dry run finds it stopped and takes it off the card.
- To use it, shut it down and start it again first. The rotator leaves
  running a VM that somebody started after its failed shutdown. One
  only left running goes down at the next nightly run that is no dry
  run, whoever is using it by then.

Its state is in Prometheus too. At its end, every nightly run,
`run <leaf>`, `stamp` and `secret-rotator ui` push the run state (each
key's due day and rotation stamp, each leaf's status) to the
Pushgateway in `prometheus-prd`, through the Kubernetes API with the
rotator's ServiceAccount token. A nightly run also pushes the audit's
findings and its own run health; one that found the lock held or that
`paused` stopped pushes the run health alone (design §3.4). A push
that fails is one line of the output, `metrics: the <group> group is
not pushed: <error>`, and changes nothing else. PlatformAddOnsDeploy's
`prometheus/` alerts on the series, all three at warning:

- `SecretRotatorStale`: no nightly run has pushed for 48 h, in dry
  run too.
- `SecretRotationFailed`: while a leaf's status is `failed` or
  `failed-activation`.
- `SecretRotationOverdue`: a key is over 7 days past its due day,
  and its leaf's status is not `skipped`. A `never` key falls due at
  its expiry less 7 days whether the rotator has stamped it or not; a
  key never stamped that has an interval has no due day and never
  fires it.

The last two fire only while the nightly run's push says the rotator
is out of dry run. Grafana's `Secret rotation` dashboard charts the
same series: when each key falls due and last rotated, the keys
never stamped, each leaf's status, the findings and the nightly
run's health. SecretRotator's build publishes it from
`dashboards/secret-rotation.json` as its last stage, with Jenkins'
Grafana token from `kv/jenkins/grafana-api`; until the operator has
stored that token, the stage fails and the dashboard is not
published. A change made in Grafana's UI is lost at the next publish.

Its commands run on srviac, because its AppRole is bound to srviac's
address. The VS Code tasks `secret-rotator plan (srviac)`,
`secret-rotator run (srviac)` and `secret-rotator ui (srviac)` run the
last three:

```bash
ssh -t ansible@srviac "sudo iac -c 'secret-rotator audit'"             # the whole mount against the annotation contract
ssh -t ansible@srviac "sudo iac -c 'secret-rotator annotate'"          # dry run: the entries the seed adds or changes, the keys it removes
ssh -t ansible@srviac "sudo iac -c 'secret-rotator annotate --apply'"  # writes them, and creates the marker leaves
ssh -t ansible@srviac "sudo iac -c 'secret-rotator stamp <leaf> <key> --rotated-at <date>'"  # a key's rotation stamp (below)
ssh -t ansible@srviac "sudo iac -c 'secret-rotator plan <leaf>'"       # the leaf's plans: when each falls due, every step
ssh -t ansible@srviac secret-rotator-run <leaf>                        # runs one of them, its operator steps as prompts; run it again to reattach
ssh -t ansible@srviac secret-rotator-ui                                # every plan with an operator step, worked one at a time; run it again to reattach
```

A plan with an operator step runs only by hand: a `manual` or
`external` key's (below), the `iac-agent` and `openbao-admin`
AppRoles', those of `pve-root-password`, `operator-password`,
`step-ca-password` and the personal Samba account, and one whose
activation has a `manual:` text, such as
`eso/prd/argocd/prd/webhook`'s. The nightly run starts no such plan;
it marks the leaf manual-due and says so in Telegram.
`secret-rotator ui` is where they are worked. It lists every such plan, due or not: the plans in flight
and failed first, then by when they fall due, the earliest first, then
those of keys with no due date, which read `no due date configured`.
It runs one plan at a time as a wizard: each operator step is a
screen, and the tool steps between them show their progress.
`f` narrows the list to the selected box's type (a `manual` key's
credential type, else its kind), and `f` again shows every box.
`run <leaf>` runs one plan of a leaf in the terminal, any plan, so it
also rotates a key by hand. A plan that failed stays stopped where it
failed; both offer Retry, Abort (roll back) and Details. Neither heeds
`dry_run`, `paused` or `kinds_enabled`. A value is pasted into a
masked field or typed at a hidden prompt, never on a command line.

The UI and `run <leaf>` each run in a tmux session of their own on
srviac, `secret-rotator` and `secret-rotator-run`. A lost terminal
leaves the plan running, and the same command shows it again. Come
back to it: a plan that waits for an answer holds the rotator's lock,
and a nightly run that starts then rotates nothing. There is one `run`
session at a time: while it is there, `secret-rotator-run` attaches to
it, whichever leaf it is given. A run that has ended stays on the
screen with its exit status, done or failed. `Ctrl-b PgUp` scrolls
back through it and `q` leaves that; Enter then closes the session,
and the next leaf can start.

In the UI the backup after a plan runs on its own. The plan's box shows
its outcome at once, with `the backup runs` beside it. Until the backup
has ended no other plan starts or goes on, and `q` closes the app only
then. A plan that failed waits for no backup: its Retry and Abort work
at once. When quitting leaves a plan tried in that session failed or in
flight, the app takes the backup before it closes. What a backup failed
on is shown in a dialog, `The backup failed`.

A `manual` key's screen, or its prompt, shows the standard
instructions of its credential type, the `type` in its entry's `args`
(SecretRotator's `src/secret_rotator/kinds/manual/types/<type>.md`),
with the key's `notes` below them. For a type whose credential
expires it asks the new credential's expiry too: the UI's `expires`
field comes filled with today plus the key's interval, and
`run <leaf>` asks `expires on (YYYY-MM-DD, blank for none)`. A blank
expiry means the credential never expires.

An `external` key is one the tool never rotates: its value changes by
a procedure of its own, which the key's `notes` give or point at. The
bootstrap tier is `external`; the catalog lists the rest. It falls due
like any key; once `external` is among `kinds_enabled`, the nightly
run announces it as it does a `manual` key. Its box in
`secret-rotator ui` shows the notes and **Done**, which stamps the key
and writes no value: [`external-key-due.md`](external-key-due.md).

- **Backup upload tokens** — the one of the scope `openbao`:
  `terraform taint homelab_backup_credential.openbao`, then re-apply
  Terraform and `site-openbao.yml`. The role rewrites
  `/etc/openbao/backup-token`. The one of `srviac-secrets`: `terraform
  taint homelab_backup_credential.srviac_secrets`, then re-apply
  Terraform. There is nothing to deliver: the rotator asks
  backup-server for the token at each upload.
- **AppRole secret-ids** — the rotator's `approle` kind rotates the
  seven AppRoles, from `iac/rotator-approle` for its own and from the
  marker leaves `rotator/approle/<role>` for the rest. It mints a
  secret_id that expires after four times the role's interval, and
  never sooner than 90 days, and records that date as the key's
  `expires_at`. It proves the new secret_id with a login, delivers
  it, then destroys the one the consumer held. `eso-dev`'s goes into
  the Secret on the dev cluster, and its old one is destroyed once
  dev's external-secrets has restarted and synced with the new. Every
  AppRole keeps `secret_id_ttl` `0`. A role's first secret_id, and
  recovery (§3), go through the playbook instead:

  ```bash
  cd ansible && poetry run ansible-playbook playbooks/site-openbao.yml \
      -e openbao_rotate_secret_ids=true -e '{"openbao_rotate_secret_id_roles": ["<role>"]}'
  ```

  It mints a secret_id that never expires, for each role listed (all
  seven without the list), and destroys none. Recapture the staged
  creds per the role README §First-apply procedure. While `jenkins`,
  `backup`, `iac-agent` or `openbao-admin` holds more than one
  secret_id, the rotator's mint for it fails before minting. Once
  every consumer holds its new secret_id,
  `scripts/rotation/accessor_cleanup.py` destroys each accessor that
  no consumer holds: run it dry first, then with `--apply` (its
  header gives the rest).
- **OIDC client secret** — the rotator's `keycloak-client` kind
  rotates it in the leaf `rotator/oidc-auth-client`, which the
  `openbao` role reads its client secret from: Keycloak regenerates client
  `openbao`'s secret in realm `homelab`, which ends the old one, and
  the rotator writes the new one to the leaf, then into
  `auth/oidc/config`. OIDC login fails between the two. Nothing else
  follows: the role's next converge writes the same secret (role
  README §OIDC).
- **Ceph client key** — the rotator's `cephx` kind rotates
  `shared/prd/ceph-csi` and `shared/dev/ceph-csi`, the Ceph client
  the CSI drivers and Argo CD's Terraform hook authenticate as. Two
  clients with the same caps, `client.k8s` and `client.k8s-b`, take
  turns in the leaf. A rotation gives the client the leaf does not
  hold a new key and the caps of the one it holds, moves the leaf
  onto it, syncs every reader, and ends no key. Mounted volumes keep
  the client they were mounted with until their pods restart, so a
  rotation first asks the monitors whether any client still uses the
  one it would re-key. If one does, the rotation is **blocked**: the
  plan fails before any change, and Telegram names the k8s nodes those
  clients run on. The monitors know a client by its entity and its
  node's address, never by pod. The nightly run tries again each
  night, and after three failed nights the standing card holds the
  leaf. To clear it, restart the Ceph-backed pods on the nodes named,
  or let the next node update round that reboots them move them. Then
  close the card: the next night rotates, or `run <leaf>` does it at
  once.

  A caps change made by hand on prd Ceph goes on both clients:
  `ceph auth caps client.k8s …`, then the same for `client.k8s-b`.
  Each rotation gives the client it re-keys the caps of the one the
  leaf holds, so a change made on the idle client alone is lost. Made
  on the active client alone, it is missing from the idle one until
  the next rotation. On dev, both take the caps of one anchor in
  `ansible/inventories/prd/group_vars/ceph_dev.yml`, which the
  `microceph` role converges.
- **Static seal key** — generate a new key, bump
  `openbao_seal_current_key_id`, and follow the seal-rekey path; the
  old key id must stay declared until every node has migrated.

### Custom metadata: the rotation entries; the run state

OpenBao KV-v2 supports per-path `custom_metadata` — string→string
pairs that travel alongside the secret data but are invisible to
consumers (ESO, the Jenkins Vault plugin, the iac-impl `!bao`
resolver). The rotator keeps the annotations there: one entry per
data key, and nothing else.

**The entries**: `rotation_<key>`, `<key>` the data key's name, a
JSON object of the key's `kind`, `interval` (`14d` when absent),
`args`, `activate`, `expires_at` and `notes` — for example
`{"kind":"random","activate":"auto"}`. A copy's entry holds its
`kind` and `activate`, a `none` key's its `kind`, each with any
`notes`. Their values come from
[`secret-rotation/catalog.md`](../../../AnsibleSpecs/secret-rotation/catalog.md).
`secret-rotator annotate --apply` writes them by metadata patch from
SecretRotator's seed, `src/secret_rotator/seed.yaml`, which is
transcribed from the catalog: a change to a catalog row is made in
the seed too. The apply makes a seed leaf's custom metadata exactly
its entries: it removes every other key, which its dry run lists
first, and sets `max_versions` 20 on a leaf with a key whose kind is
neither `manual` nor `none`. `secret-rotator audit`, and every
nightly run, check the whole mount against the contract; a key
without its entry is a finding on the standing card. So is an
`activate` that names a workload the prd cluster does not hold:

```
<leaf>: rotation_<key>: activate: the prd cluster has no <namespace>/deployment/<name>
```

No rotation of that key then starts, by night or by hand, nor of the
primary it is a copy of. A plan in flight can still be finished or
aborted. So when a Deployment, StatefulSet or DaemonSet is renamed or
removed, change each `activate` that names it, in the catalog and the
seed, then run the apply.

The go-live's apply on 2027-01-01
([`secret-rotator-go-live.md`](secret-rotator-go-live.md) §6) put this
layout in place of the one
[`openbao-hygiene-cutover.md`](openbao-hygiene-cutover.md) wrote on
2026-10-04 (`rotation_mechanism`, `rotation_interval`,
`rotation_activate`, `key_<key>`, …). A store restored from an older
backup has the old one again: run the apply once more, and the stamps
of that section.

A key's `expires_at` is the date its current credential stops
working; the key falls due 7 days before it. Rotations write it:
`approle` the expiry of the secret_id it minted, a `manual` rotation
of a type that expires the date the operator enters, every other
rotation clears it. `annotate` writes the seed's `expires_at` only
when it creates the key's entry.

**The run state** is not on a secret leaf. It is the rotator's own
leaf, `kv/rotator/state`, one JSON object per secret leaf: each
scheduled key's rotation stamp (the date it was last rotated), the
leaf's status, last run, last error, consumers and backoff. Beside
them, under `vm:<PVE name>`, it holds a record of each VM a plan
started and could not shut down: since when, and why the last try
failed. The rotator writes the leaf by check-and-set. A key is due at
its stamp plus its interval, or 7 days before its `expires_at` when
that comes first; a key with no stamp is due at once. A rotation
stamps exactly the keys it rotated. A key that is a copy or `none`
carries no stamp: a copy is written with its primary. A plan in
flight is its staging leaf, `kv/rotator/staging/<kind>/<leaf>`, which
lasts until the plan is stamped or rolled back.

A key whose value was written outside a rotation gets its stamp from
`secret-rotator stamp`, after the `bao kv put` of the value (an
`external` key's Done stamps it instead):

```
ssh -t ansible@srviac "sudo iac -c 'secret-rotator stamp <leaf> <key> --rotated-at $(date -uI)'"
```

It prints `<leaf>#<key>: rotation stamp <date>, was <date|none>`.
`--rotated-at` takes the date the value was written, never after
today (UTC). `--expires-at <date>` sets the key's `expires_at`, and
`--clear-expires-at` clears it, for a credential whose expiry
changed outside a rotation; either goes with `--rotated-at` or
alone. Then it pushes the run state, so the dashboard shows the
stamp at once.

Never use `bao kv metadata put` here. It replaces the leaf's whole
custom metadata, so the leaf loses its entries.

Inspect one leaf with `secret-rotator plan <leaf>`, which says when
each key falls due, or the stamps in bulk, without the VM records:

```
bao kv get -mount=kv -format=json rotator/state \
  | jq '.data.data | with_entries(select(.key | startswith("vm:") | not))
      | map_values(fromjson | .stamps // {})'
```

At go-live no key had a stamp, the values exposed during the
migration among them (Jenkins-credentials-dump, HelmCharts configs,
the iac-impl `secrets.yaml` capture during the runtime-secrets-sweep
slice). The rotator's first pass rotates them, at most
`max_rotations_per_run` a night, kind by kind as each is enabled.

#### A new leaf

A leaf written to the store also needs:

1. a catalog row;
2. its leaf in SecretRotator's `src/secret_rotator/seed.yaml`, and
   its key names in `src/secret_rotator/store-keys.json`, which
   SecretRotator's tests hold the seed to. A push to SecretRotator's
   `main` reaches srviac once its build, green at its lint and
   tests, has rebuilt the `iac` image;
3. `secret-rotator annotate --apply` on srviac, once the leaf exists.

**A key added to an existing leaf** needs the same, but for the leaf
itself: its kind in the leaf's catalog row, an entry of its own in
the seed, its name in `store-keys.json`, and the apply. The entry
goes under the leaf's `keys:` and names the key's `kind`, whatever
the leaf's default is. A key a person writes is `manual`, or `none`
for a user name or a client id.

**OpenBao keeps no other value that is no secret.** A user name or a
client id stands there beside its secret. A chat id, a URL, a public
key or any other such value goes into the settings of the app that
reads it. SecretRotator's tests refuse `none` on every other key but
the rotator's own `role_id`. They go by the key's name: `user`,
`username`, `client_id` or `client-id`, alone or after a `-` or a
`_`, as in `admin-user`. A copy goes by the name of the key it
copies. So a user name gets a key named that way.

Without that entry the leaf's default decides what the key gets, at
the next `annotate --apply`, even one run for another leaf. Both the
dry run and `--apply` print what that is:

- **The default takes any key** (`random`, `manual`, `external`, a
  copy or `none`). The new key gets an entry of that kind, and the
  audit then finds nothing wrong. With `random` the nightly run
  overwrites the value; with a copy, the primary's next rotation
  does. The line is:

  ```
  takes the leaf's default random: <leaf>#<key>
  ```

  Seven keys are meant to take their leaf's default and have this
  line at every run: five tokens of the notification registrations
  ([`notifications.md`](notifications.md#adding-a-registration),
  step 4) and the `bearer-token` of jenkins-mcp and of trello-mcp.
  The Terraform states' public key has it too, in three places and
  as `manual`, until it is out of OpenBao ([the
  go-live](secret-rotator-go-live.md#6--the-annotations-and-the-first-stamps)).
  Any other key it names needs an entry of its own. That includes
  the key that was the leaf's only one until now: it had no line
  while it was alone.
- **The default is bound to one key or to named keys** (every other
  kind). The new key gets no entry, so the audit goes on reporting it
  as missing, and it does not rotate. The line is:

  ```
  no kind in the seed, no entry: <leaf>#<key>
  ```

  `keycloak-client`, `cnpg-role`, `elastic-user` and
  `operator-password` are bound to named keys, which keep their
  entries. The other kinds are bound to
  one key, and a key takes such a default only while it is the leaf's
  single one without a kind in the seed. A key that had it that way
  loses it as the new one joins: the line names both, the apply
  removes the old key's entry, the audit reports both as missing, and
  neither rotates until the seed names the new key's kind.

In both cases SecretRotator's tests are red as well, from when
`store-keys.json` has the key until the seed has the entry.

A key at interval `never`, or of kind `external`, joins a list
SecretRotator's tests pin to a ruling of the design (R84 for `never`,
R82 for `external`): adding one amends that ruling's list and the
test with it.

Until the apply has run, the audit reports each new key as
`rotation_<key>: missing`. A new key has no stamp, so it is due at
once: stamp a freshly minted value with today's date, as above,
unless it should rotate at the next run.

A key's `notes` are freeform context in its entry — what consumer it
serves, the account, scopes or project a re-mint needs. A `manual`
key's prompt shows them below its type's standard instructions. The
audit requires `notes` on a key whose interval is `never`. Change
them in the seed: the apply replaces a live note with the seed's, and
removes one the seed does not carry.

## Consumer cold-boot

Three consumers read from OpenBao at runtime: the iac-agent
container on srviac, the Jenkins controller, and ESO inside each
microk8s cluster. When OpenBao is unreachable (whole-cluster loss
mid-recovery, network partition, listener cert expired), each one
degrades differently. The right intervention depends on which one
is on fire. An expired listener cert is renewed per
[`internal-tls-expiry.md`](internal-tls-expiry.md).

### iac-agent

`iac-impl` resolves every `!bao kv/iac/<leaf>#<key>` reference in
`/etc/iac/secrets.yaml` at container startup, before any iac flow
runs. With OpenBao unreachable the container exits non-zero and
the iac CLI prints the failed path / property.

Escape hatch: [`iac-cold-boot.md`](iac-cold-boot.md). Every
SecretRotator run uploads that file with each reference's value in
its place. The newest one, decrypted, takes the place of srviac's
until OpenBao is back. It needs the age key from Roboform, and a
registry that answers.

### Jenkins (HashiCorp Vault plugin)

In-flight pipelines that hit `withVault` block at the resolution
step and fail with the path/property the plugin couldn't read.
Pipelines already past `withVault` keep running on the values they
captured into the closure body. Queued pipelines retry per the
plugin's retry config (default: none — they fail immediately).

Escape hatch: Jenkins → Manage Credentials → System → Global —
re-create the now-deleted Secret-text credential with the same
ID as the `withVault` block's `envVar`. The pipeline reads the
*Secret text* credential at the same env-var name; if it sees one
that matches, it doesn't touch Vault. Restore the value from
Roboform. Delete the credential entry when OpenBao is back.

Tokens already minted by `withVault` (during a successful
pipeline run) have a 1h TTL (`openbao_jenkins_token_ttl`); a
mid-pipeline OpenBao outage past that window kills the next
in-pipeline resolution attempt. Long-running pipelines that need
to span an outage should pre-resolve every secret at the top.

### ESO (External Secrets Operator)

Existing k8s Secrets keep working (ESO caches the last successful
sync). New `ExternalSecret` values stall at
`status.conditions.reason=SecretSyncError`; consumer pods don't
see updates, but the cached Secret content is still served from
the API server. Pods that restart pull the *cached* value, not a
fresh one — that's a footgun on rolling deploys during an outage.

Escape hatches:

1. **Edit the target Secret directly.** Replace the ESO-managed
   data field with the Roboform value, then add
   `external-secrets.io/suspend: "true"` as an annotation on the
   ExternalSecret so ESO doesn't overwrite the edit on the next
   sync attempt. Remove the annotation when OpenBao is back.
2. **Hand-stage Secrets in the namespace** with the same name,
   then delete the ExternalSecret. Re-deploy the chart later to
   restore the ExternalSecret CR.

Bootstrap-tier reminder: each cluster's ESO AppRole `secret_id`
(`eso` on the prd cluster, `eso-dev` on the dev cluster) reaches
ESO via the `openbao-eso-approle` Secret in that cluster's
`external-secrets-prd` namespace — not via ESO. It is staged by hand
once, and the rotator's `approle` kind writes each new secret_id into
it. Losing that Secret (or minting a secret_id by the playbook and
destroying the old one without re-staging) breaks that cluster's ESO
until you re-create it: with the secret_ids in Roboform, "OpenBao eso
AppRole" and "OpenBao eso-dev AppRole", only until the rotator's first
rotation of the role, and after that with one the playbook mints (§5).

## Drill log

Timings from the recovery drills:

- **Single-node loss** (drill of 2027-01-01 on `srvvault3`, a
  follower; times in UTC):

  | | At | Took |
  |---|---|---|
  | Destroyed, with its disk | 12:57:32 | 6 s, the shutdown included |
  | VM up | 12:58:58 | 50 s of `terraform apply` |
  | Joined, with the leader's snapshot | 13:03:28 | 4m30s into the converge |
  | Converged | 13:04:11 | 5m13s, of which 2m30s the new node's own play |
  | Backup login in place (step 3) | 13:08:09 | 3m36s, the second converge |

  A backup was made while the node was gone. The lead and the VIP
  stayed on `srvvault1`, and a probe of `https://secrets` every second
  had an answer each time.
- **Whole-cluster loss** (drill of 2027-01-01, all three VMs
  destroyed and the backup of 17:07:48 restored; times in UTC):

  | | At | Took |
  |---|---|---|
  | All three stopped, each old disk kept | 17:14:09 | 21 s |
  | Destroyed | 17:14:19 | 6 s |
  | VMs up | 17:15:21 | 54 s of `terraform apply` |
  | Empty cluster converged | 17:22:36 | 7m07s |
  | Restored, and `https://secrets` has its data | 17:22:49 | under 1 s, and 6 s until a node led again |
  | Backup login in place (step 7) | 17:27:29 | 3m52s, the second converge |
  | Verified (step 9) | 17:31:58 | a Jenkins build that read its token was the last check |

  OpenBao was down for 8m52s, from 17:13:57 to 17:22:49. The empty
  cluster answered on `https://secrets` for the last 4m29s of it. The
  store came back the same by version, 130 leaves and seven AppRoles,
  and the logins of the admin and of srviac still worked. Running
  apps kept their Secrets. Five Argo CD Applications were Degraded
  meanwhile, since their Secrets couldn't refresh, and no alert came of
  it. The disks were kept until the last check had passed; nobody had
  to go back to them, so that way is untried
  ([`secret-rotator-pre-go-live.md`](secret-rotator-pre-go-live.md#if-it-fails-half-way)).

  The drill of 2026-05-23 had 6m32s for the converge.

## What can go wrong

- **A converge fails at `Refuse a staged backup secret_id the backup
  AppRole rejects`** — the checkout's `tmp/openbao-backup-secret-id`
  is a leftover the live `backup` AppRole no longer accepts, and
  nothing was installed. When the rotator has delivered a `backup`
  secret_id since it was staged, delete the file: the nodes keep the
  one they hold. Otherwise mint one for `backup` alone, as §3 step 7
  does.
- **A backup failed** — once none has landed for 52 h, neither the
  02:00 timer's nor a SecretRotator run's, `BackupOverdue` fires for
  the `openbao` scope;
  [`backup-freshness.md`](backup-freshness.md) §1 is its triage.
  `journalctl -u openbao-backup` on the node that was leader names
  the call that broke, with its HTTP status and OpenBao's error text.
  `POST auth/approle/login failed: HTTP 400: invalid role or secret
  ID` means the AppRole rejected the nodes'
  backup credentials: deliver a fresh one with
  `secret-rotator run rotator/approle/backup` on srviac (§5). An
  upload that fails with `HTTP 401` has a bad upload token: rotate it
  per §5.
- **Snapshot endpoint returns 403** — the `backup` AppRole policy is
  missing `read` on `sys/storage/raft/snapshot`. Re-apply the role.
  (`read` alone is sufficient — confirmed against OpenBao 2.5.4.)
- **Restore rejected for a seal mismatch** — the rebuilt cluster
  must use the same static seal key as the snapshot. Confirm
  `openbao_seal_current_key_id` and `files/static.key` match what
  was live when the snapshot was taken.
- **VIP duplicated during a partition** — a minority node may briefly
  hold the VIP on its segment. Raft denies writes without quorum, so
  correctness holds; clients on the wrong side just get errors.

## Pre-flight checklist

- [ ] The age private key is in Roboform — needed for every backup
      decrypt.
- [ ] The Shamir recovery keys (3-of-5) are in Roboform — needed to
      mint a root token post-restore.
- [ ] The ansible-vault passphrase is in Roboform — needed for the
      static seal key on every converge.
- [ ] You know the rclone destination path where `backup-server`
      stores the `openbao/` scope.
