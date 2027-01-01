# Before SecretRotator's go-live

What is done before section 1 of [the go-live](secret-rotator-go-live.md). The sections run in this
order, one at a time:

1. [The restore drills](#1-the-restore-drills-of-openbao). From the go-live on, most rotated secrets
   exist in OpenBao alone, so its restore is proven first.
2. [A token of its own for each secret that shares
   one](#2-a-token-of-its-own-for-each-secret-that-shares-one). Done: neither pair shares one.
3. [The missing facts in the notes](#3-the-missing-facts-in-the-notes). Done but for two facts. The
   notes are in the seed, so they come before the counts.
4. [The SSH host CA](#4-the-ssh-host-ca).
5. [The counts and lists, and the seed kept still](#5-the-counts-and-lists-and-the-seed-kept-still).
   The last change to the seed until section 6 of the go-live is done.
6. [The gate](#6-before-section-1-of-the-go-live).

An agent runs every step without the mark **The operator's**, by the
[ruling D1](https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D1) of this project. How
it does that, and the helpers `bao`, `k`, `srviac` and `jcurl` below, is in
[§ How an agent runs a step](secret-rotator-go-live.md#how-an-agent-runs-a-step). A block that uses
a helper sources them itself, because an agent's shell keeps nothing between two calls.

## 1. The restore drills of OpenBao

**Drill B waits on** the operator, who starts it ([B0](#drill-b-the-whole-cluster-restored)). The
procedures are [`openbao.md`](openbao.md) §2 and §3. This section gives what a drill adds to them.

Drill A, the loss of one node, goes first. The other two nodes hold the data whatever happens to the
third. It proves each part drill B needs: the VM from Terraform, the converge and the join. Its
times say how long drill B takes OpenBao down.

**The deletes are asked once.** What A2, B5 and B9 delete can't be undone. One question covers the
three: https://pilot.ginbov.nl/projects/secret-rotation/items/103/blocks/D1. Read its answer before
A2. Without a yes there, neither drill starts. With it, no step asks again.

Neither drill runs between 01:30 and 06:00 by the nodes' clock, when the backups and the nodes' own
reboots run. During a drill nobody promotes KubeCoder and nobody restarts this environment: either
one empties `/dev/shm/drill`, which holds the drill's working files.

### Drill A: one node lost

It takes a follower, here `srvvault3` (VM 915 on `pve2`). Where the reading below shows it as the
leader, take `srvvault2` (VM 914 on `pve1`). Clients notice nothing.

**A0. The backup job's time limit.** The job has none, so one that hangs never ends, and no later
backup starts on that node. In `ansible/roles/openbao/templates/openbao-backup.service.j2` add a
line under `[Service]`:

```ini
TimeoutStartSec=10min
```

Commit and push it, and converge at once, since `IaC/Scheduled Drift` is red until then:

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
leader; nothing to do` means the leader is another node: run it there.

**A3. The node comes back**, by [`openbao.md`](openbao.md) §2:

```sh
(umask 077; mkdir -p /dev/shm/drill)
cd /work/Ansible/terraform/prd && cexec iac terraform plan -input=false -out=/dev/shm/drill/tf.plan | tail -n 12
```

**Reading:** `Plan: 1 to add, 0 to change, 0 to destroy.`, the VM of `srvvault3`. Stop at anything
else.

```sh
date -u +%T
cd /work/Ansible/terraform/prd && cexec iac terraform apply -input=false /dev/shm/drill/tf.plan | tail -n 3
date -u +%T
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
date -u +%T
ssh ansible@srvvault3 'sudo journalctl -u openbao --since -30min --no-pager -o cat | grep -i snapshot'
```

**Reading.**

- `Apply complete! Resources: 1 added`. A create that fails:
  [`vm-rebuild.md`](vm-rebuild.md#if-a-rebuild-goes-sideways), "Prd VM".
- The recap reads `failed=0`, with `changed=0` on the two nodes that stayed.
- The journal has a line that a snapshot from the leader was installed. Note its exact words: nobody
  has recorded them yet.

**A4. The node's backup.** The converge prints `OpenBao backup pipeline not configured` for the new
node: it holds no `backup` secret_id, and a converge mints none. Without one, no backup is made once
this node leads. Give it the one the others hold, then converge again:

```sh
ssh ansible@srvvault1 'sudo cat /etc/openbao/backup-secret-id' \
  | ssh ansible@srvvault3 'sudo install -o openbao -g openbao -m 0400 /dev/stdin /etc/openbao/backup-secret-id'
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
ssh ansible@srvvault3 'systemctl list-timers openbao-backup.timer --no-pager'
```

**Reading:** `failed=0`, changes on `srvvault3` alone, and one timer with a next run.

**A5. The proof.**

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao operator raft autopilot state </dev/null | grep -E '^Healthy|Tolerance|Name:|Healthy:|Last Index'
for n in 1 2 3; do echo "srvvault$n $(ssh ansible@srvvault$n 'ip -br addr' | grep -c '10\.1\.0\.39/')"; done
rm -rf /dev/shm/drill
```

**Reading:** `Healthy: true` for the cluster and for each node, a failure tolerance of 1, and a last
index on `srvvault3` within a few of the leader's. The address of `secrets.home` is on one node, the
leader, the same as before A2.

Write the times from A2 and A3 into `openbao.md` § Drill log, under **Single-node loss**: destroyed,
VM up, converged and joined.

### Drill B: the whole cluster restored

All three nodes are destroyed, and an empty cluster gets the newest backup. It was drilled once, on
2026-05-23: the converge took 6m32s, the restore and its check about 5 min. That was before the
store held the homelab's secrets and before §3 had its steps 5 to 8.

- **What goes down:** OpenBao, from B5 to B8. The time is that of 2026-05-23 plus drill A's for the
  VMs.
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
| 2 | B1 to B3: Jenkins quiet, the backup, a node that takes the recovery keys | runs one command and types four keys, then Done |
| 3 | B4 to B10, without a stop | nothing, unless it fails half-way |

Between two turns this environment can stop, and `/dev/shm/drill` goes with it. Nothing is lost by
that before B5: the turn that finds it gone starts again at B1, and asks for the typing anew.

**B0. The operator starts it.** First A1's block reads as it did there. Then register the document.
Nothing is stopped or made quiet before their Done on it. It says:

- **What they bring**, from RoboForm: three of the five recovery keys, and the age private key, the
  one line that starts with `AGE-SECRET-KEY-1`. OpenBao unseals itself, so there are no unseal keys.
- **What they do:** press Done when they can stay near. A second document follows once the builds
  that still run have ended and the backup is made. There they type the keys, in one go. After that
  nothing is asked of them.
- **How long it takes:** Jenkins builds nothing from this Done to the end. OpenBao is down only
  after their second Done, for the minutes that drill A's lines in `openbao.md` § Drill log and that
  of 2026-05-23 add up to. Give that sum.
- **When:** this Done comes between 06:00 and 23:00.
- **Until the drill has reported,** no session writes a secret to OpenBao, and nobody promotes
  KubeCoder.

**B1. Quiet.** Jenkins starts no build from here on. Check that nothing else is running:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl /quietDown -X POST -o /dev/null
jcurl '/api/json?tree=quietingDown'; echo
jcurl '/computer/api/json?tree=busyExecutors'; echo
ssh ansible@srviac 'sudo docker ps --format "{{.Names}} {{.Image}}"'
k -n argocd-hooks get pods --field-selector=status.phase=Running --no-headers
k -n argocd-prd get applications.argoproj.io -o json \
  | jq -r '.items[] | select(.status.operationState.phase == "Running") | .metadata.name'
```

**Reading:** `"quietingDown":true` and `"busyExecutors":0`. On srviac `jenkins-agent` alone. No hook
pod, no Application. Wait for what still runs.

**B2. The backup.** A fresh one, then the list of all that the store holds, by version:

```sh
(umask 077; mkdir -p /dev/shm/drill); cat > /dev/shm/drill/inventory <<'E'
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
cexec iac sh /dev/shm/drill/inventory </dev/null >/dev/shm/drill/before.txt; wc -l /dev/shm/drill/before.txt
d='gdrive-pieter:Homelab Backups/openbao'
f=$(k -n storage-prd exec deploy/backup-server -- rclone lsf "$d/" --include '*_openbao-backup.tgz.age' | sort | tail -n 1)
k -n storage-prd exec deploy/backup-server -- rclone lsl "$d/$f"
k -n storage-prd exec deploy/backup-server -- rclone cat "$d/$f" >/dev/shm/drill/bundle.tgz.age
stat -c %s /dev/shm/drill/bundle.tgz.age
```

**Reading.**

- `Healthy: true`, and `backup uploaded (…)`. The leader is `srvvault1` here; else run the backup on
  the node that leads.
- The list has a line for each leaf and for each of the seven AppRoles.
- The newest object is minutes old, a little larger than the bundle in the journal, and the file
  here has its exact size.

**B3. What the operator types for.** The recovery keys are the only way in when a snapshot is older
than the last rotation of the login `openbao-admin`. OpenBao refuses `bao operator generate-root` by
default since 2.5.3, so one follower allows it until B4. Take the follower from A1's `list-peers`:

```sh
ssh ansible@srvvault3 "sudo sed -i -e '/disable_unauthed_generate_root_endpoints/d' -e '/tls_disable_client_certs/a\  disable_unauthed_generate_root_endpoints = false' /etc/openbao/openbao.hcl && sudo systemctl restart openbao"
sleep 15; curl -s https://srvvault3.home:8200/v1/sys/health | jq -c '{sealed, standby}'
curl -s -o /dev/null -w '%{http_code}\n' https://srvvault3.home:8200/v1/sys/generate-root/attempt
```

**Reading:** `{"sealed":false,"standby":true}`, then `200`. `405` means the line is not in the file,
or the node has not restarted.

The script the operator runs. It asks again for what is refused, and when it is run again, for what
is still missing:

```sh
cat > /dev/shm/drill/type <<'E'
#!/bin/bash
# Drill B, the operator's part. Nothing that is typed here is shown.
set -o pipefail; umask 077; cd /work/Ansible || exit
d=/dev/shm/drill
gen() { BAO_ADDR=https://srvvault3.home:8200 cexec iac bao operator generate-root "$@"; }
until jq -e .complete $d/root.json >/dev/null 2>&1; do
  gen -cancel </dev/null >/dev/null
  gen -init -format=json </dev/null >$d/init.json || exit
  for i in 1 2 3; do
    read -rsp "recovery key $i of 3: " s || exit; echo
    printf %s "$s" | gen -format=json -nonce="$(jq -r .nonce $d/init.json)" - >$d/root.json || break
  done
  jq -e .complete $d/root.json >/dev/null 2>&1 || echo 'Refused. Type all three again, each one once.'
done
until [ -s $d/raft.snap ]; do
  read -rsp 'age private key: ' s || exit; echo
  printf '%s\n' "$s" | cexec iac age -d -i - $d/bundle.tgz.age | tar xz -C $d raft.snap manifest.json \
    || { rm -f $d/raft.snap; echo 'Refused. Type it again.'; }
done
echo 'All four are taken. Press Done in the document.'
E
bash -n /dev/shm/drill/type && echo ready
```

It takes the snapshot out of the bundle alone. The bundle's `kv.json`, all secrets in the clear, is
not written.

**The operator's:** register the second document, and end the turn. Its one action:

- Open a terminal in this environment, which the document names by `$KUBECODER_ENVIRONMENT_ID`, and
  run `bash /dev/shm/drill/type`. Type three recovery keys and the age private key. Nothing of it
  shows on the screen.
- It ends on `All four are taken.` Then press Done. Jenkins stands still until then.
- Where a key stays refused, stop with Ctrl-C and say so in the document. `No such file or
  directory` means that the environment has stopped meanwhile: press Done, and the agent prepares it
  again.

**B4. What they typed opens both.** The agent tries the root token that the recovery keys made, ends
it, and closes the follower again. Then the snapshot:

```sh
cd /work/Ansible; export BAO_ADDR=https://srvvault3.home:8200; ls /dev/shm/drill
root=$(jq -j .encoded_token /dev/shm/drill/root.json \
  | cexec iac bao operator generate-root -decode=- -otp="$(jq -r .otp /dev/shm/drill/init.json)")
BAO_TOKEN=$root cexec iac bao token lookup -format=json </dev/null | jq -c .data.policies
BAO_TOKEN=$root cexec iac bao token revoke -self </dev/null
unset root; rm /dev/shm/drill/init.json /dev/shm/drill/root.json
ssh ansible@srvvault3 "sudo sed -i '/disable_unauthed_generate_root_endpoints/d' /etc/openbao/openbao.hcl && sudo systemctl restart openbao"
sleep 15; curl -s -o /dev/null -w '%{http_code}\n' https://srvvault3.home:8200/v1/sys/generate-root/attempt
cd /dev/shm/drill && jq -c . manifest.json && mkdir -p snap && tar xzf raft.snap -C snap && (cd snap && sha256sum -c SHA256SUMS)
```

**Reading.**

- `["root"]`, then `Success! Revoked token`, then `405`. The one-time password on the command line
  opens nothing without the encoded token, which goes in on stdin.
- `exported_at` is B2's minute, and each file of the snapshot reads `OK`. Anything else: stop. The
  cluster still runs, and the backups are what has to be mended.
- No `/dev/shm/drill`, or one without `root.json` and `raft.snap`: the environment stopped. Start
  again at B1. Each of its steps can be run twice.
- Recovery keys that OpenBao refuses: stop the drill, close the follower, and `jcurl
  /cancelQuietDown -X POST`. A restore from an older snapshot would then have no way in, and the
  operator decides.

**B5. The cluster goes down.** **Can't be undone, and [asked
already](#1-the-restore-drills-of-openbao):** the running cluster goes, and with it each write after
B2. The old disks are the way back until B9. From here the drill runs to B8 in one turn, so start
only where that ends before 01:30. Too late for that: `jcurl /cancelQuietDown -X POST`, and B0 again
for another day. First show that there was no such write:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
cexec iac sh /dev/shm/drill/inventory </dev/null | diff /dev/shm/drill/before.txt - && echo same
```

**Reading:** `same`. A line that differs is a secret written since. Then take B2 again, and the
operator types the age key for the new bundle, by a new document as in B3. This makes the script ask
for that key alone, and of B4 only the last line is run after it:

```sh
rm /dev/shm/drill/raft.snap; echo '{"complete":true}' >/dev/shm/drill/root.json
```

Put a copy of the working files on `pve`, for a turn that ends before the drill does. OpenBao's seal
encrypts the snapshot, and the disks kept beside it hold the same data:

```sh
tar c -C /dev/shm/drill raft.snap before.txt inventory | ssh root@pve 'umask 077; cat >/root/keep-drill.tar; tar tf /root/keep-drill.tar'
```

**Reading:** the three names.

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
cd /work/Ansible/terraform/prd && cexec iac terraform plan -input=false -out=/dev/shm/drill/tf.plan | tail -n 12
```

**Reading:** `Plan: 3 to add, 0 to change, 0 to destroy.`, the three VMs.

```sh
date -u +%T
cd /work/Ansible/terraform/prd && cexec iac terraform apply -input=false /dev/shm/drill/tf.plan | tail -n 3
date -u +%T
ls /work/Ansible/tmp/openbao-backup-secret-id
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
date -u +%T
for n in 1 2 3; do curl -s https://srvvault$n.home:8200/v1/sys/health | jq -c '{initialized, sealed, standby}'; done
```

**Reading.**

- `3 added`. `ls` finds no such file. A file there is an old secret_id: delete it.
- `failed=0`, with `OpenBao initialized on srvvault1.` and `OpenBao backup pipeline not configured`
  in the output. Don't run the `cat` that the first message proposes: it prints a root token.
- Three nodes with `"initialized":true,"sealed":false`, and `"standby":false` on `srvvault1` alone.

**B7. The restore**, step 4 of `openbao.md` §3, with the fresh root token kept off the screen:

```sh
cd /work/Ansible; date -u +%T
root=$(ssh ansible@srvvault1 'sudo cat /dev/shm/openbao-init.json' | jq -r .root_token)
BAO_ADDR=https://srvvault1.home:8200 BAO_TOKEN=$root cexec iac bao operator raft snapshot restore /dev/shm/drill/raft.snap </dev/null; echo "exit $?"
unset root; sleep 20; date -u +%T
for n in 1 2 3; do curl -s https://srvvault$n.home:8200/v1/sys/health | jq -c '{initialized, sealed, standby}'; done
```

**Reading.**

- `exit 0`, then three nodes unsealed, one of them not a standby.
- A node that stays sealed: `ssh ansible@srvvault<n> sudo systemctl restart openbao`, and read
  again.
- `could not verify hash file`: the seal key is not the snapshot's. Never add `-force`. Go to
  [If it fails half-way](#if-it-fails-half-way).

Then steps 5 to 7 of §3. Nothing was rotated since B2, so the admin's and srviac's logins still
work. The new nodes hold no `backup` secret_id. So the restored one goes, which no node holds any
more, and a new one is minted:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'true'; echo "srviac exit $?"
for a in $(bao list -format=json auth/approle/role/backup/secret-id </dev/null | jq -r '.[]'); do
  bao write auth/approle/role/backup/secret-id-accessor/destroy secret_id_accessor="$a" </dev/null; done
cd ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml -e openbao_rotate_secret_ids=true -e '{"openbao_rotate_secret_id_roles": ["backup"]}'
shred -u /work/Ansible/tmp/openbao-backup-secret-id
```

**Reading:** `bao-login` answers with its address, `srviac exit 0`, and `failed=0`. `approle login
failed` or another exit code: steps 5 and 6 of §3, whose root token needs B3's line on a node first.
Step 8 has nothing to do before the go-live.

**B8. The proof.** The store, by version, then each consumer:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
cexec iac sh /dev/shm/drill/inventory </dev/null | diff /dev/shm/drill/before.txt - && echo same
bao operator raft list-peers </dev/null
for n in 1 2 3; do ssh ansible@srvvault$n 'sudo systemctl start openbao-backup.service; sudo journalctl -u openbao-backup -n 5 --no-pager -o cat | grep openbao-backup:'; done
k get clustersecretstores.external-secrets.io openbao-prd
t=$(date -u +%FT%TZ)
k annotate externalsecrets.external-secrets.io -A --all force-sync="$(date +%s)" --overwrite >/dev/null; sleep 90
k get externalsecrets.external-secrets.io -A -o json | jq -r --arg t "$t" '[.items[] | "\(.status.conditions[] | select(.type == "Ready").reason) \(if .status.refreshTime > $t then "after" else "before" end)"] | group_by(.)[] | "\(.[0]): \(length)"'
jcurl /cancelQuietDown -X POST -o /dev/null
jcurl '/job/AaC/job/Home%20Assistant%20Fleet/build' -X POST -o /dev/null; sleep 120
jcurl '/job/AaC/job/Home%20Assistant%20Fleet/lastBuild/api/json?tree=number,building,result,timestamp'
```

**Reading.**

- `same`. Any difference is a write the restore lost: do it again by hand, and say which.
- Three voters. One node says `backup uploaded (…)`, two `not the Raft leader; nothing to do`.
- The store reads `Valid`. The one line about the Secrets is `SecretSynced after: <n>`. With another
  line, wait a minute and read again, then read that ExternalSecret's message.
- The build is new and ends `SUCCESS`: it reads its token from OpenBao. While `"building":true`,
  read again.

**B9. The old disks go.** **Can't be undone, and [asked
already](#1-the-restore-drills-of-openbao):** the disks hold the old cluster's data, which B8 has
shown to be in the new one, and the nodes' audit logs of up to 90 days, which no backup has. Without
B8's readings they stay.

```sh
for x in 'pve 913' 'pve1 914' 'pve2 915'; do set -- $x; ssh root@$1 "lvremove -y pve/keep-$2 && rm /root/keep-$2.conf"; done
ssh root@pve 'rm /root/keep-drill.tar'
ssh ansible@srvvault1 'sudo rm /dev/shm/openbao-init.json'; rm -rf /dev/shm/drill
```

**B10. What is written down:**

- `openbao.md` § Drill log: the date and the times of B5 to B8. §2 gets A4's step. §3 step 5 has
  the way of B3 and B4 already, marked "Not tried yet on this cluster": that mark goes, with what
  they showed to be otherwise. What else proved wrong is corrected there.
- AnsibleSpecs `decisions.md` § OpenBao backup / DR: the bullet "Recovery drill" says that both
  drills were done, and when.
- SOPs [`restore-drills.md`](../../../SOPs/sops/restore-drills.md): "Last drilled" and "Never
  drilled", and a row in its run log for each drill.

### If it fails half-way

Before B5's `qm destroy` nothing has changed: start the nodes that are stopped, `lvremove -y
pve/keep-<id>`, remove `/root/keep-drill.tar` on `pve`, close srvvault3 with B4's `sed`, and `jcurl
/cancelQuietDown -X POST`.

After it, mend what failed and go on where the cause is plain: a VM that Terraform can't create, or
a converge that stops. The old disks wait. Otherwise the operator decides between another try and
the way back to the old cluster: register a document that says what failed, what you recommend, and
that OpenBao is down and Jenkins stands still until they answer. When you go on after it and
`/dev/shm/drill` is gone, get the files back:

```sh
(umask 077; mkdir -p /dev/shm/drill); ssh root@pve 'cat /root/keep-drill.tar' | tar x -C /dev/shm/drill; ls /dev/shm/drill
```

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

**Done on 2026-12-31, but for two facts that only the operator can look up:** the names of four
OpenAI projects, and the Mouser account. The go-live doesn't wait on them: until they are filled in,
the key's note or its catalog row says where the fact is found.

When a `manual` key falls due, its prompt shows the standard steps of its type and the key's note.
These keys lacked a fact that the steps ask for. The list is entry A2 of slice 054's close-out, held
against the seed of 2026-12-31, which added the last three rows. Each token was alive when it was
asked.

| Key | The fact | What told it |
| --- | --- | --- |
| `eso/prd/argocd-hooks/git#token`, `eso/prd/kubecoder/{dev,prd}/github-token#token`, `iac/tf-backend#github_token` | classic, and the scopes | GitHub's header `x-oauth-scopes` |
| `eso/prd/fieldnotes/prd/store-token#token`, `eso/prd/git-sync/prd/github#token` | fine-grained, the repositories, the permissions, and the expiry | a read of each permission's own route, which GitHub answers with 200 or 403; for a write to Contents, `<repo>.git/info/refs?service=git-receive-pack` |
| `eso/prd/kubecoder/{dev,prd}/bot-token#token`, `eso/prd/newsfilter/prd/telegram#bot-token`, `eso/prd/prometheus/prd/telegram#bot_token`, `eso/prd/telegram-mcp/prd/telegram#bot-token`, `rotator/telegram#token`, `eso/prd/notifications/prd/registrations#kerstdiner-telegram-bot-token` | the bot's @username | Telegram's `getMe` |
| `eso/prd/{electronics-inventory,intercom,newsfilter,recipe-import}/prd/openai#api_key`, `eso/prd/kubecoder/prd/catalog#openai-api-key`, `jenkins/openai-ci-cd#api_key` | the project's id, and the permissions, All; **the project's name is open** | OpenAI's header `openai-project`; for the permissions, a read or an empty request of each group of its API |
| `eso/prd/kubecoder/prd/catalog#grafana-api-key` | the service account and its role | Grafana's `/api/user` and its list of service accounts |
| `eso/prd/media/prd/gluetun-wg#config` | the TorGuard server and settings; no port is forwarded | the config, and gluetun's firewall, which lets nothing in from the tunnel |
| `eso/prd/media/prd/mydownloads-tvdb#tvdb-api-key` | the account | TheTVDB's `/v4/user` |
| `eso/prd/electronics-inventory/prd/mouser#search_api_key` | **the account, open** | the operator, on Mouser's site; its API doesn't name it |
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

An entry holds at most 512 bytes. The tests refuse a longer one:

```sh
cd /work/SecretRotator && kc project lint root && kc project test root
```

Commit both repositories, push them, and follow SecretRotator's build:

```sh
cd /work/SecretRotator && track_build.py IaC/SecretRotator --hash "$(git rev-parse HEAD)" --wait-downstream
git ls-remote --heads origin main prd
```

**Reading:** `IaC/SecretRotator` and `IaC/IaC Docker Image` are green, and `main` and `prd` name the
same commit. The notes reach OpenBao with section 6 of the go-live.

Slice 054's V12 is settled there as well, after section 6.

## 4. The SSH host CA

**Waits on** nothing. Agents run [`ssh-host-ca-rotation.md`](ssh-host-ca-rotation.md) from its step
2 on. Its step 1 is done: the new key and its passphrase are on Ansible's branch
`ssh-host-ca-new-key` since 2026-12-31, and RoboForm has both. Read the branch first:

```sh
cd /work/Ansible && git fetch -q && git log -1 --stat --format='%h %cs %s' origin/ssh-host-ca-new-key
```

**Reading:** `step_ca: the next SSH host CA key, not in use yet`, with the three
`ssh_host_ca_*` files and no other.

What this moment adds to that runbook:

**Where it runs.** In this environment instead of `wrkdev`: `/work/Ansible` for `~/source/Ansible`,
`cexec iac poetry run …` for `poetry run …`, and the helper `k` for `kubectl`. Every block of steps
3 to 5 starts in `/work/Ansible/ansible`, which a new shell has to enter again. There is no Docker
here, so the check of the image is

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'grep -c "homelab-ssh-host-ca$" /root/.ssh/known_hosts'
```

The other running environments with an Ansible checkout, of both stages, for steps 2 and 6:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for ns in kubecoder-prd kubecoder-dev; do for p in $(k -n $ns get pods -l app.kubernetes.io/managed-by=kubecoder -o name); do
  k -n $ns exec "$p" -c dev -- bash -c '[ -d /work/Ansible ] || exit 0; cd /work/Ansible && git pull -q --ff-only; ./scripts/kubecoder-keys.sh; echo "$HOSTNAME $(grep -c "homelab-ssh-host-ca$" ~/.ssh/known_hosts)"'; done; done
```

**Reading:** each environment that has the checkout ends on `2` in step 2, and on `1` in step 6. A
`git pull` that fails is a checkout with work in it: leave it, and tell that environment's session.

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

**The operator's,** in step 2 and again in step 6: `git pull` and the same script on their
workstation, and the line by hand on any other machine that has it. They report the count. `wrkdev`
had no such line on 2026-12-31, so there step 2 adds both. Ask for it once step 2 is pushed and the
image is built, and stop there: step 3 waits for the answer.

The last check of step 6, a connection to an environment, is made from here and not from the
workstation:

```sh
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes ubuntu@$KUBECODER_ENVIRONMENT_ID.home true </dev/null
```

**Reading:** `Permission denied (publickey)`. ssh says that only after it has accepted the host key.
`Host key verification failed` is the fault to look for.

**The narrowed pattern.** The trust line matches every host name, `*`. The line lives in
`~/.ssh/known_hosts` of the `iac` image, of KubeCoder's environments and of the workstation too, so
whoever has the CA's key can pose there as any SSH server. The new line names the homelab's hosts
alone. In step 2 this takes the place of the `printf`:

```sh
cd /work/Ansible && git fetch -q
names='pve,pve1,pve2,srv*,wrk*,*.home'
printf '@cert-authority %s %s\n' "$names" "$(git show origin/ssh-host-ca-new-key:ansible/roles/step_ca/files/ssh_host_ca_key.pub)" >> ansible/files/known_hosts.d/homelab
tail -n 1 ansible/files/known_hosts.d/homelab >/dev/shm/kh
for h in $(cd ansible && cexec iac poetry run ansible managed --list-hosts 2>/dev/null | tail -n +2) "$KUBECODER_ENVIRONMENT_ID.home" github.com; do
  echo "$h $(ssh-keygen -F "$h" -f /dev/shm/kh | grep -c CA)"; done
```

**Reading:** `1` for each host and for this environment, `0` for `github.com`. A host with `0` needs
its name in the list, before the push. An environment is trusted by its full name,
`<env-id>.home`, and no longer by its short one.

The same commit corrects what still tells of the `*`, or has the line in Ansible's known_hosts
alone: the comment at the top of `ansible/files/known_hosts.d/homelab`, step 2 of
`ssh-host-ca-rotation.md`, [`step-ca-bootstrap.md`](step-ca-bootstrap.md) § "Commit the SSH host CA
public key to the Ansible repo" and the passage on principals before it, and two passages of
`ansible/roles/ssh_host_cert/README.md`. In AnsibleSpecs `decisions.md` § SSH host keys for managed
VMs, two bullets are wrong today:

- "Trust boundary" says that Ansible alone loads the line. It is in the four places that
  `ssh-host-ca-rotation.md` § Where the trust line lives lists.
- "No principal scoping in the SSH host policy" rests on that. Its reason becomes the narrowed line:
  outside the homelab's names no client asks this CA, and inside them the certificate has to name
  the host that was asked for.

**The old line goes** in step 6 of that runbook, five days after its step 3 and not before. **Can't
be undone, the operator is asked first:** a host whose certificate the old key signed is refused
from then on. srvk8sdev is one while it stays off, and comes back by
`playbooks/reissue-host-cert.yml`. The two old entries in RoboForm are **the operator's**: after
step 5 they delete them and take `(new)` off the others.

**A clone that fails shows no token.** One check is left of slice 050's work on srviac's `iac`. It
runs the installed script and image against a repository that doesn't exist, and looks for the token
in the output:

```sh
ssh ansible@srviac 'sudo bash -s' <<'E'
umask 077; { cat /etc/iac/secrets.yaml; printf '\nrepos: [no-such-repo]\n'; } >/dev/shm/clone.yaml
docker run --rm --pull=always --quiet \
  --mount type=bind,source=/dev/shm/clone.yaml,target=/etc/iac/secrets.yaml,readonly \
  -v /usr/local/bin/iac-impl:/usr/local/bin/iac-impl:ro \
  registry:5000/iac:latest /usr/local/bin/iac-impl -c true >/dev/shm/clone.log 2>&1
echo "exit $?"
python3 - <<'P'
import yaml
class L(yaml.SafeLoader): pass
L.add_constructor("!bao", lambda l, n: None)
env = yaml.load(open("/etc/iac/secrets.yaml"), L)["env"]
(token,) = [e["value"] for e in env if e["name"] == "GIT_API_TOKEN"]
log = open("/dev/shm/clone.log").read()
print("the clone failed:", "CalledProcessError" in log, "- the token in the output:", token in log)
P
rm /dev/shm/clone.log /dev/shm/clone.yaml
E
```

**Reading:** a nonzero exit, then `the clone failed: True - the token in the output: False`.

**Settles**, in AnsibleSpecs
`slices/completed/050_secrets_remediation_step_ca_newsfilter_iac_agent/verification.json`:

- V04, after step 5: step-ca publishes the new key alone, and each host serves a certificate that it
  signed.
- V06, its half about the restart: step 3's run reports `changed` on `Restart step-ca on its changed
  material`. Its other half, a missing namespace, waits for a bring-up of the cluster.
- V05, after step 6: none of the four places has the old key.
- V10: the reading above.

## 5. The counts and lists, and the seed kept still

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

**The rule.** From here until section 6 of the go-live is done, nobody changes the seed. A leaf that
somebody adds to OpenBao meanwhile waits. Check it before section 1 of the go-live and again before
its section 6, with the hash that section 6 names:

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
- The check of [the rule](#5-the-counts-and-lists-and-the-seed-kept-still) reads nothing.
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
