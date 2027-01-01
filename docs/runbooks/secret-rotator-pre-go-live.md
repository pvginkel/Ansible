# Before SecretRotator's go-live

What is done before section 1 of [the go-live](secret-rotator-go-live.md). The sections run in this
order, one at a time:

1. [The restore drills](#1-the-restore-drills-of-openbao). From the go-live on, most rotated secrets
   exist in OpenBao alone, so its restore is proven first. Done: both drills.
2. [A token of its own for each secret that shares
   one](#2-a-token-of-its-own-for-each-secret-that-shares-one). Done: neither pair shares one.
3. [The missing facts in the notes](#3-the-missing-facts-in-the-notes). Done. The notes are in
   the seed, so they come before the counts.
4. [The SSH host CA](#4-the-ssh-host-ca).
5. [The counts and lists, and the seed kept still](#5-the-counts-and-lists-and-the-seed-kept-still).
   Done. The seed may change again since 2027-01-01, when section 6 of the go-live was done.
6. [The gate](#6-before-section-1-of-the-go-live).

An agent runs every step without the mark **The operator's**, by the
[ruling D1](https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D1) of this project. How
it does that, and the helpers `bao`, `k`, `srviac` and `jcurl` below, is in
[§ How an agent runs a step](secret-rotator-go-live.md#how-an-agent-runs-a-step). A block that uses
a helper sources them itself, because an agent's shell keeps nothing between two calls.

## 1. The restore drills of OpenBao

**Both drills were done on 2027-01-01.** The procedures are [`openbao.md`](openbao.md) §2 and §3, and
the times are in its [Drill log](openbao.md#drill-log). This section gives what a drill adds to them.

Drill A, the loss of one node, went first. The other two nodes hold the data whatever happens to the
third. It proved each part drill B needs: the VM from Terraform, the converge and the join. Its
times say how long drill B takes OpenBao down.

**The deletes are asked once.** What A2, B5 and B9 delete can't be undone. One question covers the
three: https://pilot.ginbov.nl/projects/secret-rotation/items/103/blocks/D1. Read its answer before
A2. Without a yes there, neither drill starts. With it, no step asks again.

Neither drill runs between 01:30 and 06:00 by the nodes' clock, when the backups and the nodes' own
reboots run.

**The working files** of drill B are in `/work/scratch/drill`. A restart of the environment and a
promotion of KubeCoder leave them there; only a reset of the environment takes them. None of them
holds a secret in the clear: OpenBao's seal encrypts the snapshot, and age the bundle. What does hold
one, a token or a Terraform plan file, is used up in the step that makes it. After a restart that
step is run again.

### Drill A: one node lost

**Done on 2027-01-01.** Every reading below held, and clients noticed nothing. The times are in
[`openbao.md` § Drill log](openbao.md#drill-log).

It takes `srvvault3` (VM 915 on `pve2`) and no other node, since the operator's answer names no
other, and it takes it as a follower. Where A1 shows it as the leader, run `bao operator step-down
</dev/null`, and read A1 again until another node leads and the cluster is healthy. On 2027-01-01 it
was a follower, so the step-down is untried here.

**A0. The backup job's time limit.** The job had none until this step, so one that hung would never
have ended, and no later backup would have started on that node. In
`ansible/roles/openbao/templates/openbao-backup.service.j2` it got a line under `[Service]`:

```ini
TimeoutStartSec=10min
```

It was pushed and converged at once, since `IaC/Scheduled Drift` is red until then:

```sh
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
for n in 1 2 3; do ssh ansible@srvvault$n 'systemctl show openbao-backup.service -p TimeoutStartUSec'; done
```

**Reading:** `failed=0`, and three times `TimeoutStartUSec=10min`.

**A1. The state before.** All three nodes healthy, a fresh backup, and nothing waiting in Terraform:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao operator raft autopilot state </dev/null | head -n 3
bao operator raft list-peers </dev/null
k -n storage-prd exec deploy/backup-server -- rclone lsl 'gdrive-pieter:Homelab Backups/openbao/' \
  --include '*_openbao-backup.tgz.age' | sort -k2,3 | tail -n 3
cd terraform/prd && cexec iac terraform init -input=false >/dev/null
cexec iac terraform plan -input=false | tail -n 5
```

**Reading.**

- `Healthy: true`, `Failure Tolerance: 1`, and three voters, one of them the leader. Else stop: with
  a node down already, a second one ends the quorum.
- The newest backup is last night's, and about as large as the two before it. Else read
  [`backup-freshness.md`](backup-freshness.md) first.
- `No changes.` Settle any other change before the drill, so that A3's plan is the VM alone.

**A2. The node goes.** **Can't be undone, and [asked already](#1-the-restore-drills-of-openbao):**
the node's disk goes, with its copy of the data, which the other two nodes hold, and its audit log,
which exists nowhere else.

```sh
date -u +%T; ssh root@pve2 'qm shutdown 915 --timeout 120 && qm destroy 915'
```

The backup must go on with a node missing. Run it on the leader:

```sh
ssh ansible@srvvault1 'sudo systemctl start openbao-backup.service; sudo journalctl -u openbao-backup -n 5 --no-pager -o cat'
```

**Reading:** `openbao-backup: backup uploaded (snapshot … bytes, bundle … bytes)`. `not the Raft
leader; nothing to do` means the leader is another node: run it there. Until A3 is done, autopilot
says `Healthy: false` and a failure tolerance of 0.

**A3. The node comes back**, by [`openbao.md`](openbao.md) §2:

```sh
cd /work/Ansible/terraform/prd && cexec iac terraform plan -input=false -out=/dev/shm/tf.plan | tail -n 12
```

**Reading:** `Plan: 1 to add, 0 to change, 0 to destroy.`, the VM of `srvvault3`. Stop at anything
else.

```sh
date -u +%T
cd /work/Ansible/terraform/prd && cexec iac terraform apply -input=false /dev/shm/tf.plan | tail -n 3; rm /dev/shm/tf.plan
date -u +%T
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
date -u +%T
ssh ansible@srvvault3 'sudo journalctl -u openbao --since -30min --no-pager -o cat | grep -i "installed remote snapshot"'
```

**Reading.**

- `Apply complete! Resources: 1 added`. A create that fails:
  [`vm-rebuild.md`](vm-rebuild.md#if-a-rebuild-goes-sideways), "Prd VM".
- The recap reads `failed=0`, with `changed=0` on the two nodes that stayed.
- The journal has the line `[INFO]  storage.raft: Installed remote snapshot`: the leader's snapshot
  is in.

**A4. The node's backup login**, by [`openbao.md`](openbao.md) §2 step 3, with a second converge.

**Reading:** `36 bytes`, `failed=0`, changes on `srvvault3` alone, and one timer with a next run.

**A5. The proof.**

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao operator raft autopilot state </dev/null | grep -E '^Healthy|Tolerance|Name:|Healthy:|Last Index'
for n in 1 2 3; do echo "srvvault$n $(ssh ansible@srvvault$n 'ip -br addr' | grep -c '10\.1\.0\.39/')"; done
```

**Reading:** `Healthy: true` for the cluster and for each node, a failure tolerance of 1, and a last
index on `srvvault3` within a few of the leader's. The address of `secrets.home` is on one node, the
leader, the same as before A2.

Write the times from A2 and A3 into `openbao.md` § Drill log, under **Single-node loss**: destroyed,
VM up, converged and joined.

### Drill B: the whole cluster restored

**Done on 2027-01-01.** The restored store lacked nothing. What the drill showed to be otherwise is
corrected in the steps below.

All three nodes are destroyed, and an empty cluster gets the newest backup.

- **What goes down:** OpenBao, from B5 until the restore in B7. That was 8m52s:

  | Part | Took |
  | --- | --- |
  | Stop, keep and destroy the three (B5) | 31 s |
  | Plan and create the VMs (B6) | 62 s |
  | Converge the empty cluster (B6) | 7m07s |
  | Restore (B7) | under 1 s, and 6 s until a node led again |

  B7's second converge, 3m52s, and B8 come after it, with OpenBao up. From the operator's second
  Done to the end of B9 it was 20 minutes. Between the converge and the restore the empty cluster
  already answers on `https://secrets`, where no login works.
- **What stops with it:** Jenkins builds that read a secret, every `iac` container on srviac and so
  every `IaC/*` job, and the refresh of the Kubernetes Secrets. The Secrets themselves stay, so
  running apps go on. `FilesystemSpaceBlind` can fire for the three nodes.
- **What is lost:** what was written to OpenBao after the backup of B2. B5 shows that this is
  nothing.
- **The way back:** B5 keeps the three old disks until the restore is proven
  ([If it fails half-way](#if-it-fails-half-way)).

**The agent is a session Pilot runs.** It reaches the operator through a document alone: it
registers one with an action for them, ends its turn, and goes on after their Done. So the drill is
three turns:

| Turn | The agent | The operator, after it |
| --- | --- | --- |
| 1 | B0: the document that starts the drill | presses Done at a moment that suits them |
| 2 | B1 to B3: Jenkins quiet, the backup, the script that opens it | runs one command and pastes the age key, then Done |
| 3 | B4 to B10, without a stop | nothing, unless it fails half-way |

Between two turns this environment can stop, and the working files stay. A turn that finds
`/work/scratch/drill` gone all the same, after a reset, starts again at B1 and asks for the typing
anew. **From B5 to B8** nobody promotes KubeCoder and nobody restarts this environment: either one
stops the agent while OpenBao is down.

**B0. The operator starts it.** First A1's block reads as it did there. Then register the document.
Nothing is stopped or made quiet before their Done on it. It says:

- **What they bring**, from RoboForm: the age private key, the one line that starts with
  `AGE-SECRET-KEY-1`. The recovery keys were tried on 2027-01-01 and aren't asked for again.
- **What they do:** press Done when they can stay near. A second document follows once the builds
  that still run have ended and the backup is made. There they paste the age key. After that nothing
  is asked of them.
- **How long it takes:** Jenkins builds nothing from this Done to the end. OpenBao is down only
  after their second Done, for about 9 minutes. Ask them to count on 20, since the agent reads each
  step's outcome before the next. From that Done to the end of the drill is about 20 minutes.
- **When:** this Done comes between 06:00 and 23:00.
- **Until the drill has reported,** no session writes a secret to OpenBao.
- **From their second Done until then,** nobody promotes KubeCoder and nobody restarts this
  environment, since that stops the agent while OpenBao is down.

**B1. Quiet.** Jenkins starts no build from here on. It goes quiet at a moment when nothing runs or
waits: quiet mode pauses a running pipeline at its next step, and that build then never ends. This
waits for such a moment, 9 minutes at most; after `still busy` run it again:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
busy() { jcurl '/computer/api/json?tree=computer[executors[currentExecutable[url]],oneOffExecutors[currentExecutable[url]]]' \
    | jq '[.computer[] | (.executors[], .oneOffExecutors[]).currentExecutable | select(.)] | length'
  jcurl '/queue/api/json?tree=items[id]' | jq '.items | length'; }
end=$((SECONDS + 540)); until [ "$(busy | xargs)" = '0 0' ] || [ $SECONDS -gt $end ]; do sleep 4; done
if [ "$(busy | xargs)" = '0 0' ]; then jcurl /quietDown -X POST -o /dev/null; else echo 'still busy'; fi
```

Then check that nothing else is running:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl '/api/json?tree=quietingDown'; echo
jcurl '/computer/api/json?tree=busyExecutors'; echo
ssh ansible@srviac 'sudo docker ps --format "{{.Names}} {{.Image}}"'
k -n argocd-hooks get pods --field-selector=status.phase=Running --no-headers
k -n argocd-prd get applications.argoproj.io -o json \
  | jq -r '.items[] | select(.status.operationState.phase == "Running") | .metadata.name'
```

**Reading:** `"quietingDown":true` and `"busyExecutors":0`. On srviac `jenkins-agent` alone. No hook
pod, no Application. Wait for a hook or an Application that still runs. A build that slipped in is
paused and doesn't end by waiting: `jcurl /cancelQuietDown -X POST -o /dev/null`, and B1 again.

**B2. The backup.** A fresh one, then the list of all that the store holds, by version:

```sh
mkdir -p /work/scratch && mkdir -p -m 700 /work/scratch/drill && rm -rf /work/scratch/drill/{raft.snap,snap}
cat > /work/scratch/drill/inventory <<'E'
w() { bao kv list -mount=kv -format=json "$1" | jq -r '.[]' | while read -r k; do
  case $k in */) w "$1$k" ;; *) bao kv metadata get -mount=kv -format=json "$1$k" \
    | jq -r --arg l "$1$k" '"\($l) \(.data.current_version) \(.data.updated_time)"' ;; esac; done; }
w ''
for r in $(bao list -format=json auth/approle/role | jq -r '.[]'); do
  echo "approle $r $(bao list -format=json "auth/approle/role/$r/secret-id" 2>/dev/null | jq length)"; done
E
cd /work/Ansible && . scripts/rotator-agent.sh
bao operator raft autopilot state </dev/null | head -n 3
ssh ansible@srvvault1 'sudo systemctl start openbao-backup.service; sudo journalctl -u openbao-backup -n 5 --no-pager -o cat'
cexec iac sh /work/scratch/drill/inventory </dev/null >/work/scratch/drill/before.txt; wc -l /work/scratch/drill/before.txt
d='gdrive-pieter:Homelab Backups/openbao'
f=$(k -n storage-prd exec deploy/backup-server -- rclone lsf "$d/" --include '*_openbao-backup.tgz.age' | sort | tail -n 1)
k -n storage-prd exec deploy/backup-server -- rclone lsl "$d/$f"
k -n storage-prd exec deploy/backup-server -- rclone cat "$d/$f" >/work/scratch/drill/bundle.tgz.age
stat -c %s /work/scratch/drill/bundle.tgz.age
```

**Reading.**

- `Healthy: true`, and `backup uploaded (…)`. The leader is `srvvault1` here; else run the backup on
  the node that leads.
- The list has a line for each leaf and for each of the seven AppRoles.
- The newest object is minutes old, a little larger than the bundle in the journal, and the file
  here has its exact size.

**The recovery keys' part is done, on 2027-01-01.** They are the only way in when a snapshot is older
than the last rotation of the login `openbao-admin`. At 16:47 UTC three of the operator's five made a
root token on the running cluster, which was tried and ended at once, and `srvvault3`, which had
allowed it for that minute, was closed again. The restore brings the same keys back. So the drill
opens no node and asks for none of them. The way is [`openbao.md`](openbao.md) §3 step 5.

**B3. What the operator types for.** The age private key, the only thing that opens the backup. It
opened the newest one on 2027-01-01 too, and is typed again for the fresh one. The script asks again
for a key that is refused:

```sh
cat > /work/scratch/drill/type <<'E'
#!/bin/bash
# Drill B, the operator's part. Nothing that is typed here is shown.
set -o pipefail; umask 077; d=/work/scratch/drill
until [ -s $d/raft.snap ]; do
  read -rsp 'age private key: ' s || exit; echo; s=${s//[^A-Za-z0-9-]/}
  printf '%s\n' "$s" | cexec iac age -d -i - $d/bundle.tgz.age | tar xz -C $d raft.snap manifest.json \
    || { rm -f $d/raft.snap; echo 'Refused. Type it again.'; }
done
echo 'The key is taken. Press Done in the document.'
E
bash -n /work/scratch/drill/type && echo ready
```

It takes the snapshot out of the bundle alone. The bundle's `kv.json`, all secrets in the clear, is
not written.

**The operator's:** register the second document, and end the turn. Its one action:

- Open a terminal in this environment, which the document names by `$KUBECODER_ENVIRONMENT_ID`, and
  run `bash /work/scratch/drill/type`. Paste the age private key. Nothing of it shows on the screen.
- It ends on `The key is taken.` Then press Done. Jenkins stands still until then.
- Where the key stays refused, stop with Ctrl-C and say so in the document. `No such file or
  directory` means that the environment was reset meanwhile: press Done, and the agent prepares it
  again.

**B4. What the key opened is whole:**

```sh
cd /work/scratch/drill && ls && jq -c . manifest.json \
  && mkdir -p snap && tar xzf raft.snap -C snap && (cd snap && sha256sum -c SHA256SUMS)
```

**Reading.**

- `exported_at` is B2's minute, and each file of the snapshot reads `OK`. Anything else: stop. The
  cluster still runs, and the backups are what has to be mended.
- No `raft.snap`: the key was not taken. Read what the operator wrote, and put the second document to
  them again.
- No `/work/scratch/drill`: the environment was reset. Start again at B1. Each of its steps can be
  run twice.
- An age key that stays refused: stop the drill, and `jcurl /cancelQuietDown -X POST`. No backup can
  then be opened, and the operator decides.

**B5. The cluster goes down.** **Can't be undone, and [asked
already](#1-the-restore-drills-of-openbao):** the running cluster goes, and with it each write after
B2. The old disks are the way back until B9. From here the drill runs to B8 in one turn, so start
only where that ends before 01:30. Too late for that: `jcurl /cancelQuietDown -X POST`, and B0 again
for another day. First show that there was no such write:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
cexec iac sh /work/scratch/drill/inventory </dev/null | diff /work/scratch/drill/before.txt - && echo same
```

**Reading:** `same`. A line that differs is a secret written since. Then take B2 again, and the
operator types the age key for the new bundle, by a new document as in B3. B2 removes the old
snapshot, so the script asks for the key again, and B4 follows it.

Then the room for the disks, and Terraform. Each old disk stays beside the new one of 24 GB, and a
thin pool that is full stalls every VM on its node. Terraform is made ready while nothing is gone
yet, since B6 has to plan with OpenBao down:

```sh
for h in pve pve1 pve2; do echo "$h: $(ssh root@$h "pvesm status --storage local-lvm | awk 'NR > 1 {print int(\$6 / 1048576), \"GB free\"}'; lvs --noheadings -o data_percent,metadata_percent pve/data" | xargs)"; done
cd /work/Ansible/terraform/prd && cexec iac terraform init -input=false >/dev/null; echo "init $?"
cexec iac terraform plan -input=false -no-color | grep -E '^(Plan|No changes)'
```

**Reading:** at least 30 GB free on each node, and neither percentage, data and metadata, above 85.
`init 0` and `No changes.` Without all of it, don't stop a node.

Stop the nodes, the leader last, and keep each disk as a thin snapshot on its own Proxmox node:

```sh
date -u +%T
for x in 'pve2 915' 'pve1 914' 'pve 913'; do set -- $x
  ssh root@$1 "qm shutdown $2 --timeout 120 && v=\$(qm config $2 | sed -n 's/^scsi0: local-lvm:\([^,]*\),.*/\1/p') \
    && lvcreate -s -n keep-$2 pve/\$v && cp /etc/pve/qemu-server/$2.conf /root/keep-$2.conf"
  ssh root@$1 "qm status $2; lvs --noheadings -o lv_name,origin pve/keep-$2"; done
```

**Reading:** for each node `status: stopped`, then `keep-<id> vm-<id>-disk-<n>`. Without all three,
start the nodes again (`qm start <id>`) and stop. With all three:

```sh
for x in 'pve2 915' 'pve1 914' 'pve 913'; do set -- $x; ssh root@$1 "qm destroy $2"; done
```

**B6. An empty cluster.** Until B7 is done no login works, so `scripts/rotator-agent.sh` fails, and
these blocks do without it:

```sh
cd /work/Ansible/terraform/prd && cexec iac terraform plan -input=false -out=/dev/shm/tf.plan | tail -n 12
```

**Reading:** `Plan: 3 to add, 0 to change, 0 to destroy.`, the three VMs. The plan file can hold
secrets in the clear, so it stays in `/dev/shm`. Where it is gone, after a restart, plan again.

```sh
date -u +%T
cd /work/Ansible/terraform/prd && cexec iac terraform apply -input=false /dev/shm/tf.plan | tail -n 3; rm /dev/shm/tf.plan
date -u +%T
ls /work/Ansible/tmp/openbao-backup-secret-id
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
date -u +%T
for n in 1 2 3; do curl -s https://srvvault$n.home:8200/v1/sys/health | jq -c '{initialized, sealed, standby}'; done
```

**Reading.**

- `3 added`. `ls` finds no such file. A file there is an old secret_id: delete it.
- `failed=0`, after about 7 minutes, with `OpenBao initialized on srvvault1.` and `OpenBao backup
  pipeline not configured` in the output. Don't run the `cat` that the first message proposes: it
  prints a root token.
- Three nodes with `"initialized":true,"sealed":false`, and `"standby":false` on one of them. In the
  drill that was `srvvault1`. The role restarts each node, so the lead can move, and B7 takes the
  node that has it.

**B7. The restore**, step 4 of `openbao.md` §3, with the fresh root token kept off the screen:

```sh
cd /work/Ansible; date -u +%T
lead=$(for n in 1 2 3; do curl -s https://srvvault$n.home:8200/v1/sys/health | jq -r "select(.standby == false) | \"srvvault$n\""; done); echo "$lead"
root=$(ssh ansible@srvvault1 'sudo cat /dev/shm/openbao-init.json' | jq -r .root_token)
BAO_ADDR=https://$lead.home:8200 BAO_TOKEN=$root cexec iac bao operator raft snapshot restore /work/scratch/drill/raft.snap </dev/null; echo "exit $?"
unset root; sleep 20; date -u +%T
for n in 1 2 3; do curl -s https://srvvault$n.home:8200/v1/sys/health | jq -c '{initialized, sealed, standby}'; done
```

**Reading.**

- One name, `exit 0`, then three nodes unsealed, one of them not a standby.
- A node that stays sealed: `ssh ansible@srvvault<n> sudo systemctl restart openbao`, and read
  again.
- `could not verify hash file`: the seal key is not the snapshot's. Never add `-force`. Go to
  [If it fails half-way](#if-it-fails-half-way).

Then the two standbys are restarted. Without it each one refuses what is asked of it directly, with
`500` and `internal error`, and its health shows nothing of it:

```sh
for n in 1 2 3; do [ "$(curl -s https://srvvault$n.home:8200/v1/sys/health | jq .standby)" = true ] || continue
  ssh ansible@srvvault$n 'sudo systemctl restart openbao'; sleep 15; done
for n in 1 2 3; do curl -s -o /dev/null -w '%{http_code}\n' https://srvvault$n.home:8200/v1/sys/generate-root/attempt; done
```

**Reading:** three times `405`. It also shows that no node allows `generate-root`. In the drill this
was found only in B8, with `500` from both standbys, and the restart mended it.

Then steps 5 to 7 of §3. Nothing was rotated since B2, so the admin's and srviac's logins still
work. The new nodes hold no `backup` secret_id. So the restored one goes, which no node holds any
more, and a new one is minted:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'true'; echo "srviac exit $?"
for a in $(bao list -format=json auth/approle/role/backup/secret-id </dev/null | jq -r '.[]'); do
  bao write auth/approle/role/backup/secret-id-accessor/destroy secret_id_accessor="$a" </dev/null; done
cd ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml -e openbao_rotate_secret_ids=true -e '{"openbao_rotate_secret_id_roles": ["backup"]}'
shred -u /work/Ansible/tmp/openbao-backup-{secret-id,role-id,token}
for n in 1 2 3; do ssh ansible@srvvault$n 'sudo stat -c "%s bytes" /etc/openbao/backup-secret-id; systemctl list-timers openbao-backup.timer --no-pager | sed -n 2p'; done
```

**Reading.**

- `bao-login` answers with its address, `srviac exit 0`, and `failed=0`. `approle login failed` or
  another exit code: steps 5 and 6 of §3.
- For each node `36 bytes` and one timer with a next run. The converge ends green without them where
  its own login to OpenBao was refused.
- Step 8 has nothing to do before the go-live.

**B8. The proof.** The store, by version, then each consumer:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
cexec iac sh /work/scratch/drill/inventory </dev/null | diff /work/scratch/drill/before.txt - && echo same
bao operator raft list-peers </dev/null
for n in 1 2 3; do ssh ansible@srvvault$n 'sudo systemctl start openbao-backup.service; sudo journalctl -u openbao-backup -n 5 --no-pager -o cat | grep openbao-backup:'; done
k get clustersecretstores.external-secrets.io openbao-prd
t=$(date -u +%FT%TZ)
k annotate externalsecrets.external-secrets.io -A --all force-sync="$(date +%s)" --overwrite >/dev/null; sleep 90
k get externalsecrets.external-secrets.io -A -o json | jq -r --arg t "$t" '[.items[] | select(.spec.refreshInterval != "0") | "\(.status.conditions[] | select(.type == "Ready").reason) \(if .status.refreshTime > $t then "after" else "before" end)"] | group_by(.)[] | "\(.[0]): \(length)"'
jcurl /cancelQuietDown -X POST -o /dev/null
jcurl '/job/AaC/job/Home%20Assistant%20Fleet/build' -X POST -o /dev/null; sleep 120
jcurl '/job/AaC/job/Home%20Assistant%20Fleet/lastBuild/api/json?tree=number,building,result,timestamp'
```

**Reading.**

- `same`. Any difference is a write the restore lost: do it again by hand, and say which.
- Three voters. One node says `backup uploaded (…)`, two `not the Raft leader; nothing to do`.
- The store reads `Valid`. The one line about the Secrets is `SecretSynced after: <n>`, 106 in the
  drill. With another line, wait a minute and read again, then read that ExternalSecret's message.
  Those with the interval `0` are left out: a generator made their value once, in the cluster itself,
  and they never refresh. There were 16.
- The build is new and ends `SUCCESS`: it reads its token from OpenBao. While `"building":true`,
  read again.

**B9. The old disks go.** **Can't be undone, and [asked
already](#1-the-restore-drills-of-openbao):** the disks hold the old cluster's data, which B8 has
shown to be in the new one, and all the nodes' audit logs, which no backup has. Those can go back
further than the 90 files that each node keeps: one file held all that was written before the daily
rotation began in October 2026, so on 2027-01-01 the oldest line was of 2026-05-23. Without B8's
readings the disks stay.

```sh
for x in 'pve 913' 'pve1 914' 'pve2 915'; do set -- $x; ssh root@$1 "lvremove -y pve/keep-$2 && rm /root/keep-$2.conf"; done
ssh ansible@srvvault1 'sudo rm /dev/shm/openbao-init.json'; rm -rf /work/scratch/drill
```

**B10. What is written down:**

- `openbao.md` § Drill log: the date and the times of B5 to B8. What proved wrong in §3 is corrected
  there.
- AnsibleSpecs `decisions.md` § OpenBao backup / DR: the date in the bullet "Recovery drills".
- SOPs [`restore-drills.md`](../../../SOPs/sops/restore-drills.md): "Last drilled", and a row in its
  run log.

### If it fails half-way

Before B5's `qm destroy` nothing has changed: start the nodes that are stopped, `lvremove -y
pve/keep-<id>`, and `jcurl /cancelQuietDown -X POST`.

After it, mend what failed and go on where the cause is plain: a VM that Terraform can't create, or
a converge that stops. The old disks wait. Otherwise the operator decides between another try and
the way back to the old cluster: register a document that says what failed, what you recommend, and
that OpenBao is down and Jenkins stands still until they answer. The working files wait in
`/work/scratch/drill`.

Going back needs the new VMs, whose disks are replaced by the old ones, as Proxmox itself rolls back
a snapshot on this storage. Nobody has tried it here. All three are stopped before the first one
starts, since an old and a new node don't form one cluster:

```sh
for x in 'pve 913' 'pve1 914' 'pve2 915'; do set -- $x; ssh root@$1 "qm stop $2; qm status $2"; done
for x in 'pve 913' 'pve1 914' 'pve2 915'; do set -- $x
  ssh root@$1 "v=\$(qm config $2 | sed -n 's/^scsi0: local-lvm:\([^,]*\),.*/\1/p') && lvremove -y pve/\$v && lvcreate -s -kn -n \$v pve/keep-$2"; done
for x in 'pve 913' 'pve1 914' 'pve2 915'; do set -- $x; ssh root@$1 "qm start $2"; done
```

**Reading:** three times `status: stopped` before the second loop, three volumes made, and a minute
after the start B8's checks read as they should. The old cluster has lost nothing: it is as it was
when it stopped. `/root/keep-<id>.conf` has each old VM's settings, for a VM that Terraform can't
make. The drill has then failed: say where in the Drill log, keep the disks until the old cluster
has made its next backup, and the go-live waits for a drill that passes.

## 2. A token of its own for each secret that shares one

**Done on 2026-12-31: neither pair shares a token, so nothing had to be made.** A rotation ends the
token it replaces for every leaf that holds it, and still reports success. Two pairs of leaves were
thought to hold one hand-made token between them. Compared without showing a value, each reads
`differs`:

| Pair | One leaf | The other |
| --- | --- | --- |
| YouTrack | `eso/prd/youtrack/prd/mcp#youtrack-api-key` | `eso/prd/kubecoder/prd/catalog#youtrack-api-key` |
| Home Assistant | `jenkins/home-automation-fleet#ha_token` | `eso/prd/homeassistant-mcp/prd/homeassistant#token` |

The checks of both kinds in [`secret-rotator-kinds.md`](secret-rotator-kinds.md) read them again
before the kinds go on. Should one of them find a token that two leaves hold, the blocks that make a
leaf its own are in [this section as it stood
before](https://github.com/pvginkel/Ansible/blob/d1def94/docs/runbooks/secret-rotator-pre-go-live.md#2-a-token-of-its-own-for-each-secret-that-shares-one).

## 3. The missing facts in the notes

**Done on 2027-01-01: every key below has its fact.** The operator looked up two kinds of them, the
names of OpenAI's projects and the Mouser account. The vendors' own answers gave the rest on
2026-12-31.

When a `manual` key falls due, its prompt shows the standard steps of its type and the key's note.
These keys lacked a fact that the steps ask for. The list is entry A2 of slice 054's close-out, held
against the seed of 2026-12-31, which added the last three rows. Each token was alive when it was
asked.

| Key | The fact | What told it |
| --- | --- | --- |
| `eso/prd/argocd-hooks/git#token`, `eso/prd/kubecoder/{dev,prd}/github-token#token`, `iac/tf-backend#github_token` | classic, and the scopes | GitHub's header `x-oauth-scopes` |
| `eso/prd/fieldnotes/prd/store-token#token`, `eso/prd/git-sync/prd/github#token` | fine-grained, the repositories, the permissions, and the expiry | a read of each permission's own route, which GitHub answers with 200 or 403; for a write to Contents, `<repo>.git/info/refs?service=git-receive-pack` |
| `eso/prd/kubecoder/{dev,prd}/bot-token#token`, `eso/prd/newsfilter/prd/telegram#bot-token`, `eso/prd/prometheus/prd/telegram#bot_token`, `eso/prd/telegram-mcp/prd/telegram#bot-token`, `rotator/telegram#token`, `eso/prd/notifications/prd/registrations#kerstdiner-telegram-bot-token` | the bot's @username | Telegram's `getMe` |
| `eso/prd/{electronics-inventory,intercom,newsfilter,recipe-import}/prd/openai#api_key`, `eso/prd/kubecoder/prd/catalog#openai-api-key`, `jenkins/openai-ci-cd#api_key` | the project, and the permissions, All | OpenAI's header `openai-project` for the project's id, and the operator for its name, on the project's General page in OpenAI's settings; for the permissions, a read or an empty request of each group of its API |
| `eso/prd/kubecoder/prd/catalog#grafana-api-key` | the service account and its role | Grafana's `/api/user` and its list of service accounts |
| `eso/prd/media/prd/gluetun-wg#config` | the TorGuard server and settings; no port is forwarded | the config, and gluetun's firewall, which lets nothing in from the tunnel |
| `eso/prd/media/prd/mydownloads-tvdb#tvdb-api-key` | the account | TheTVDB's `/v4/user` |
| `eso/prd/electronics-inventory/prd/mouser#search_api_key` | the account | the operator; Mouser's API doesn't name it |
| `eso/prd/recipe-import/prd/trello#api_key` and `#token`, `eso/prd/trello-mcp/prd/trello#api-key` and `#token` | the Power-Up, and the account that allowed the token | Trello's page `/1/authorize` for the key, `/1/members/me` for the token |
| `eso/prd/sonos-controller/prd/plex#token` | the account, and the device that holds the token | Plex's `/api/v2/user` and `/api/v2/devices` |
| `jenkins/grafana-api#token` | the service account | Grafana's `/api/user` |

**Two leaves hold one token, twice,** and their notes say so, because the last step of their type
ends the old token:

- `eso/prd/argocd-hooks/git` and `eso/prd/argocd/prd/git`: the old one goes once both are renewed.
- `jenkins/grafana-api` and KubeCoder's catalog's `grafana-api-key`: Jenkins was meant to have a
  service account of its own, and gets it when its key is renewed.

**Where a fact goes.**

- Each fact goes into the key's row of AnsibleSpecs `secret-rotation/catalog.md`, which is private.
- Scopes, permissions, project names, a Trello key's Power-Up and Grafana's service account go into
  the key's `notes` in SecretRotator's `src/secret_rotator/seed.yaml` too.
- SecretRotator is public. So the account names, the bots' usernames and the TorGuard server stay
  out of the seed, and the note says that AnsibleSpecs `secret-rotation/catalog.md` names them.

The notes reach OpenBao with section 6 of the go-live. Slice 054's V12 is settled there as well,
after section 6.

## 4. The SSH host CA

**Waits on** the day: what is left is step 6 of [`ssh-host-ca-rotation.md`](ssh-host-ca-rotation.md),
the old line's removal, not before 2027-01-06 13:40 CET. Steps 1 to 5 are done:

- **Step 1,** 2026-12-31: the new key and its passphrase, which RoboForm has too.
- **Step 2,** 2027-01-01: `main`, the `iac` image, the operator's machines and every environment that
  ran then have both lines, but for one in the middle of a slice's run.
- **Step 3,** 2027-01-01 13:37 CET, 12:37 UTC: step-ca publishes the new key alone. The five days
  count from here.
- **Steps 4 and 5,** the same day: each of the 13 hosts, srvk8sdev among them, serves a certificate
  that the new key signed, valid to 2027-02-17.

What this moment adds to that runbook:

**Where it runs.** In this environment instead of `wrkdev`: `/work/Ansible` for `~/source/Ansible`,
and `cexec iac poetry run …` for `poetry run …`. There is no Docker here, so the check of the image is

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'grep -c "homelab-ssh-host-ca$" /root/.ssh/known_hosts'
```

The other running environments with an Ansible checkout, of both stages:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for ns in kubecoder-prd kubecoder-dev; do for p in $(k -n $ns get pods -l app.kubernetes.io/managed-by=kubecoder -o name); do
  k -n $ns exec "$p" -c dev -- bash -c '[ -d /work/Ansible ] || exit 0; cd /work/Ansible && git pull -q --ff-only; ./scripts/kubecoder-keys.sh; echo "$HOSTNAME $(grep -c "homelab-ssh-host-ca$" ~/.ssh/known_hosts)"'; done; done
```

**Reading:** each environment that has the checkout ends on `1`. A `git pull` that fails is a checkout
with work in it: leave it, and tell that environment's session.

One that is stopped isn't reached. Its start runs the script, but pulls no checkout that is there,
so it comes back with the lines of its old one. Each of these needs `git pull` and
`./scripts/kubecoder-keys.sh` once it runs again. Name them to the operator, and settle V05 only
when they are done or gone:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for ns in kubecoder-prd kubecoder-dev; do comm -23 \
  <(k -n $ns get svc -l app.kubernetes.io/managed-by=kubecoder -o name | cut -d/ -f2 | sort) \
  <(k -n $ns get pods -l app.kubernetes.io/managed-by=kubecoder -o name | cut -d/ -f2 | sort); done | grep -- -ansible-
```

**The operator's:** the old line by hand out of each machine they connect from, and `git pull` and the
same script on `wrkdev`. They report the count, `1`. All four of their machines had both lines on
2027-01-01.

The last check of step 6, a connection to an environment, is made from here and not from the
workstation:

```sh
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes ubuntu@$KUBECODER_ENVIRONMENT_ID.home true </dev/null
```

**Reading:** `Permission denied (publickey)`. ssh says that only after it has accepted the host key.
`Host key verification failed` is the fault to look for.

**The narrowed pattern.** The old line matches every host name, `*`, so until it is gone whoever has
the old key can pose as any SSH server in the four places. The new line names the homelab's hosts
alone. An environment is then trusted by its full name, `<env-id>.home`, and no longer by its short
one.

**Can't be undone, the operator is asked first:** once the old line is gone, a host or environment
whose certificate the old key signed is refused. An environment that runs gets a new certificate by
itself within those five days. The two old entries in RoboForm are **the operator's**: they delete
them and take `(new)` off the others.

**Settles**, in AnsibleSpecs
`slices/completed/050_secrets_remediation_step_ca_newsfilter_iac_agent/verification.json`:

- V05, after step 6: none of the four places has the old key.

V04, V10 and V06's half about the restart are settled. V06's other half, a missing namespace, waits for
a bring-up of the cluster.

## 5. The counts and lists, and the seed kept still

**Done on 2027-01-01,** from the seed that `prd` carries since that day, SecretRotator `b0c8bcb`: 174
leaves, 40 of them markers. Every passage below has the numbers and the lists of that seed, and section 6
of the go-live has its hash. On that day OpenBao had nothing left of what had to be out of it but the
three age keys. The block of the counts printed 284 keys, the seed's 282 with those three, less one: until
W1, jenkins-mcp's leaf has `authorization` in place of `token` and `user`.

Nothing is left of this section. Section 6 of the go-live ran on that seed on 2027-01-01, so [the
rule](#the-rule) no longer holds and the seed may change. The counts block stays of use after such a
change, for the passages below that still have a number or a list.

**Waits on** section 3, on every other change to the seed that is under way, and on the deletes that
[this check](#what-has-to-be-out-of-openbao-first) shows. The runbooks hold numbers and lists taken
from SecretRotator's seed. They are derived again from the seed that `prd` carries. Everything here
reads names and versions only.

### What has to be out of OpenBao first

Slice 063 took two leaves out of the seed, the ping URL of the alerts' heartbeat and an MQTT login that
nothing uses, and six keys with Telegram chat ids. Alertmanager has the URL in its own settings now,
and each app its chat ids. All of it is deleted from OpenBao once that is live. Counted before, the two
leaves would come back into the seed. The go-live's apply would give a chat id its leaf's default, which
is `random` on the registrations, and a night would then overwrite it.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for l in eso/prd/prometheus/prd/healthchecks jenkins/iot-mqtt; do bao kv metadata get -mount=kv $l </dev/null 2>&1 | head -n 1; done
for l in newsfilter/prd/telegram telegram-mcp/prd/telegram prometheus/prd/telegram notifications/prd/registrations; do
  echo "$l $(bao read -format=json kv/subkeys/eso/prd/$l </dev/null | jq -c '.data.subkeys | keys')"; done
```

**Reading:** `No value found at kv/metadata/<leaf>` twice, then the names of the keys of four leaves,
none with `chat` in it. A leaf or a key that is still there is deleted first. The operator agreed to
that on 2026-12-31, and the steps, with the last look that nothing reads it, are in slice 063's
close-out report.

**Three keys may still be there,** and nothing waits for them: `age_public_key` of `iac/tf-backend`, and
`tf-backend-age-public-key` of `eso/prd/kubecoder/prd/catalog` and `eso/prd/kubecoder/dev/catalog`. They
are no secrets, the seed doesn't have them, and they leave after a promotion of KubeCoder. The counts
below then have them among the `manual` keys. [Section 6 of the
go-live](secret-rotator-go-live.md#6--the-annotations-and-the-first-stamps) expects them.

### The counts

**The seed and the store:**

```sh
(umask 077; mkdir -p /dev/shm/seed); cat > /dev/shm/seed/count.py <<'E'
import json, sys
from collections import defaultdict
from pathlib import Path
from secret_rotator.annotate import automatic, expand, load_seed
at = Path("/dev/shm/seed")
seed = load_seed(at / "seed.yaml")
leaves, markers = seed.leaves, seed.markers
live = {l: set(k) for l, k in json.loads((at / "live.json").read_text()).items()}
named = json.loads((at / "store-keys.json").read_text())
entries = {l: expand(leaf, live.get(l) or named[l]) for l, leaf in sorted(leaves.items())}
rows = defaultdict(list)
for l, keys in entries.items():
    for k, e in keys.items():
        row = f"{l}#{k} {e.get('interval', '-')} {json.dumps(e.get('args', {}))}"
        rows[e["kind"].split(":")[0]].append(row)
        if e.get("interval") == "never":
            rows["never"].append(f"{row} {e['kind']}")
def show(what, found):
    print(f"{what}: {len(found)}", *found, sep="\n  ")
if sys.argv[1:]:
    for kind in sys.argv[1:]:
        show(kind, rows[kind])
    raise SystemExit
print(f"seed: {len(leaves)} leaves, {sum(map(len, entries.values()))} keys")
for tier in sorted({m.split("/")[1] for m in markers}):
    print(f"markers rotator/{tier}/: {sum(m.split('/')[1] == tier for m in markers)}")
print(f"markers in all: {len(markers)}, not in the store yet: {len(markers.keys() - live.keys())}")
print(f"automatic leaves: {sum(map(automatic, entries.values()))}")
for kind, found in sorted(rows.items()):
    print(f"{kind}: {len(found)} key(s) in {len({r.split('#')[0] for r in found})} leaf(s)")
show("absent from the store", sorted(leaves.keys() - live.keys() - markers.keys()))
show("not in the seed", sorted(live.keys() - leaves.keys()))
show("no kind in the seed", [f"{l}#{k}" for l in entries for k in sorted(live.get(l, set()) - entries[l].keys())])
show("named in the seed, not held", [f"{l}#{k}" for l in entries if l in live for k in sorted(leaves[l].keys.keys() - live[l])])
E
cd /work/Ansible && . scripts/rotator-agent.sh
cd /work/SecretRotator && git fetch -q && git diff --stat HEAD origin/prd
git log -1 --format='%h %cI' origin/prd -- src/secret_rotator/seed.yaml
for f in seed.yaml store-keys.json; do git show origin/prd:src/secret_rotator/$f >/dev/shm/seed/$f; done
cexec iac sh -c 'w() { bao kv list -mount=kv -format=json "$1" | jq -r ".[]" | while read -r k; do
  case $k in */) w "$1$k" ;; *) bao read -format=json "kv/subkeys/$1$k" | jq -c --arg l "$1$k" "{(\$l): (.data.subkeys // {} | keys)}" ;; esac; done; }; w ""' \
  </dev/null | jq -s add >/dev/shm/seed/live.json
cexec iac poetry run python /dev/shm/seed/count.py
```

**Reading.**

- No line from `git diff`: the checkout is what `prd` carries. Else `git pull` first.
- The hash and time of the seed's last change.
- The seed's leaves, its markers by tier, the automatic leaves, and the keys and leaves of each
  kind. `never` counts the keys at that interval, whatever their kind. The seed that slice 063 left
  has 282 keys in 174 leaves. For a leaf that is there the block counts the keys OpenBao holds, so the
  three above come on top while they are there.
- `absent from the store`: seed leaves that are not there yet. Section 6 of the go-live patches
  every leaf of the seed but those still absent then. Sections 1 to 5 of the go-live store some of
  them first.
- `not in the seed`: a leaf that somebody added since. It joins the seed now
  ([`openbao.md`](openbao.md#a-new-leaf)), and this block runs again.
- `no kind in the seed`: fix the seed. `named in the seed, not held` has the two keys of
  jenkins-mcp's leaf that W1 of the go-live writes, and no other.

A kind's own keys, with their intervals and args, or the `never` keys:

```sh
cd /work/SecretRotator && cexec iac poetry run python /dev/shm/seed/count.py never external keycloak-client terraform
```

The seed doesn't say what restarts after a `terraform` marker. The cluster does. This lists what
reads each marker's Secret:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k get deploy,statefulset,daemonset,cronjob -A -o json >/dev/shm/seed/workloads.json
cd /work/SecretRotator
for s in $(cexec iac poetry run python /dev/shm/seed/count.py terraform | sed -n 's/.*"secret": "\([^"]*\)".*/\1/p' | sort -u); do
  jq -r --arg ns "${s%/*}" --arg s "${s#*/}" '[.items[] | select(.metadata.namespace == $ns and ([.. | objects | .secretKeyRef?.name, .secretRef?.name, .secretName?] | index($s))) | "\(.kind)/\(.metadata.name)"] | "\($ns)/\($s): \(join(" "))"' /dev/shm/seed/workloads.json; done
```

**Reading:** a line for each Secret. A Deployment in it is a restart. A CronJob takes the new value
at its next run. AnsibleSpecs `secret-rotation/catalog.md` has the same, and is corrected where it
differs.

**The passages that hold a number or a list.** Find them, and hold each against the output above:

```sh
cd /work/Ansible/docs/runbooks
n='([0-9]+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty)(-[a-z]+)?'
grep -nEi "\b$n (of (them|the) |more |live |new |other |absent |hand-made )?(leaf\(s\)|leaves|markers?|marker leaves|keys?|applications?|repos|lines|nights)\b" secret-rotator-{go-live,kinds,post-go-live}.md oidc-client.md
grep -nE '^ *(for [a-z]+ in |for repo, file|tfwatch |\| `)|absent from the store|not in the seed' secret-rotator-{go-live,kinds,post-go-live}.md
```

- [`secret-rotator-go-live.md`](secret-rotator-go-live.md) section 6: the seed's leaves and markers,
  the last line of the dry run, the leaves expected absent, those not in the seed. Its later
  annotations can repeat some of them.
- [`secret-rotator-kinds.md`](secret-rotator-kinds.md): each kind's loop over its leaves, and how
  many keys its first night rotates.
- The same file's [`terraform`](secret-rotator-kinds.md#terraform) section, by name: the table of
  markers and restarts, which its blocks read, the numbers in its readings, and the stagger. A marker
  at `never` gets no stamp and no night in the stagger, so a block that stamps every row of the table
  has to leave it out.
- [`secret-rotator-post-go-live.md`](secret-rotator-post-go-live.md#the-first-round-of-terraform)
  section 1: a `tfwatch` line per marker, in the order of the nights.
- [`oidc-client.md`](oidc-client.md#rotating-the-client-secret): the markers of Pilot's dev stage
  and what each restarts, whether Grafana's client has a marker, and the restarts of the rotation by
  hand.
- AnsibleSpecs `secret-rotation/design.md`: ruling R82 lists the `external` keys by name, R84 the
  `never` keys. SecretRotator's `tests/test_seed.py` has both lists as the seed has them.

**The hash goes in last.** Once every passage is right, section 6 of the go-live gets the hash that
the block above printed.

#### The rule

**Over since 2027-01-01, 18:48 UTC,** when section 6 of the go-live was done. It was: from here until
that section is done, nobody changes the seed, and a leaf that somebody adds to OpenBao meanwhile waits.
It was checked before section 1 of the go-live and again before its section 6, with the hash that
section 6 names:

```sh
git -C /work/SecretRotator fetch -q && git -C /work/SecretRotator log --oneline <hash>..origin/prd -- src/secret_rotator/seed.yaml
```

**Reading:** nothing. A line is a change since: stop, and run this section again.

## 6. Before section 1 of the go-live

The go-live starts once all of this holds:

- Slices 062, 063 and 064 are done, with their folders in AnsibleSpecs `slices/completed/`:

  ```sh
  git -C /work/AnsibleSpecs pull -q --ff-only; ls -d /work/AnsibleSpecs/slices/completed/06[234]_*
  ```

- Sections 1 to 5 above are done. The old line of section 4 may still wait for its five days. The
  go-live doesn't need it gone.
- The check of [the rule](#the-rule) reads nothing.
- The question to the operator is ready for what sections 1 to 7 of the go-live can't undo: section 4
  publishes the Telegram group's chat id in SecretRotator, W1 removes the stored header from
  jenkins-mcp's leaf, and section 6 removes the old annotations and notes from every leaf. The branch
  that W1 merges is there:

  ```sh
  git -C /work/HomelabAppsDeploy ls-remote --heads origin secret-rotator-jenkins
  ```

The operator's emergency ways in, the logins of Argo CD and Jenkins and their own account on every
host, were tried on 2026-12-31 and are not tried again here.

Then the go-live starts, at [§ Before section 1](secret-rotator-go-live.md#before-section-1).
