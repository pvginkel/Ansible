# SecretRotator's kinds

One section per kind of secret: what prepares it, what its plan and its check must show before it
goes on, what its first night proves, and how it fails. What holds for every kind is in
[`secret-rotator-go-live.md`](secret-rotator-go-live.md): [how an agent runs a
step](secret-rotator-go-live.md#how-an-agent-runs-a-step), [the
order](secret-rotator-go-live.md#the-order), [the switch
commit](secret-rotator-go-live.md#a-switch-commit), [reading a
night](secret-rotator-go-live.md#reading-a-night) and [an unclean
night](secret-rotator-go-live.md#after-a-night-that-isnt-clean). Read those and one section here.

Agents run these steps in the project secret-rotation, by the operator's ruling
https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D1.

- **Prepare** is done once, in the dry-run week. **Plan and check** is read in that week, and again
  on the day of the kind's commit.
- **Ends** names what stops working at each rotation. The operator's answer to
  https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D4 covers it once it has let the
  kind go on.
- **A plan's steps** are given by type, in order, with the targets that prd held on 2026-12-31. Each
  `eso.sync` names an ExternalSecret that reads the leaf or a copy of it, and each `k8s.rollout` a
  workload that consumes one. Another target is a consumer that came or went since: find it before
  you go on. `cannot be built:` or `blocked:` stops the kind until it is explained. A key whose
  `activate` names a workload that prd doesn't hold is blocked too, with the finding
  `activate: the prd cluster has no <workload>`: change the seed, then run `annotate --apply`
  ([`openbao.md`](openbao.md) §5). A `(silent)` step has a line in the night's console only when it
  fails.
- **A live check that several kinds share** is noted part by part: add the kind's part to its
  `evidence`, and turn the verdict to `pass` with the last part.

The kinds stand in the order in which they go on:

- [Which environments restarted](#which-environments-restarted)
- [`random`](#random)
- [`ssh-key`](#ssh-key)
- [The operator's screen](#the-operators-screen)
- [`manual` and `external`](#manual-and-external)
- [`approle`](#approle)
- [`keycloak-client`](#keycloak-client)
- [`cnpg-role`](#cnpg-role)
- [`jenkins-token`](#jenkins-token)
- [`jenkins-job-token`](#jenkins-job-token)
- [`grafana-admin`](#grafana-admin)
- [`youtrack-token`](#youtrack-token)
- [`github-webhook-secret`](#github-webhook-secret)
- [`home-assistant-token`](#home-assistant-token)
- [`google-sa-key`](#google-sa-key)
- [`elastic-user`](#elastic-user)
- [`kubecoder-client`](#kubecoder-client)
- [`k8s-sa-token`](#k8s-sa-token)
- [`pve-root-password`](#pve-root-password)
- [`samba-user`](#samba-user)
- [`operator-password`](#operator-password)
- [`step-ca-password`](#step-ca-password)
- [`terraform`](#terraform)
- [The Ceph checks](#the-ceph-checks)
- [`rgw-admin`](#rgw-admin)
- [`cephx`](#cephx)

## Which environments restarted

A plan that renews a key of KubeCoder's catalog, or the bearer of its MCP server
(`eso/prd/kubecoder/<stage>/mcp-auth-token`), restarts its stage's controller, which restarts the
running environments that hold a changed value, and no others. The controller logs each one with the
keys that changed, as `<Secret>/<key>`. This block compares that log with what each environment
holds:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
stage=prd; own=eso/prd/kubecoder/$stage; since=$(date -u +%F)T05:30:00Z
renewed=$(night | awk -v own="$own" '
  /^── / { of = $5; keys = $0; sub(/^[^(]*\(/, "", keys); sub(/\).*/, "", keys) }
  index($0, "✓ copy to " own "/catalog#") { sub(/.*#/, ""); print "kubecoder-secret-catalog/" $1 }
  $1 == "rotated" && of == own "/catalog" { gsub(/, /, "\nkubecoder-secret-catalog/", keys); print "kubecoder-secret-catalog/" keys }
  $1 == "rotated" && of == own "/mcp-auth-token" { print "kubecoder-mcp-auth-token/" keys }' | sort -u | paste -sd ' ')
echo "renewed: $renewed"
curl -gfsS -K <(printf 'user = "%s:%s"\n' "$ELASTIC_USER" "$ELASTIC_PASSWORD") -H 'Content-Type: application/json' \
  "$ELASTIC_URL/filebeat-*/_search" -d '{"size":1000,"sort":["@timestamp"],"_source":["message"],"query":{"bool":{
    "filter":[{"term":{"kubernetes.namespace":"kubecoder-'$stage'"}},{"range":{"@timestamp":{"gte":"'$since'"}}}],
    "minimum_should_match":1,"should":[{"match_phrase":{"message":"a changed secret"}},{"match_phrase":{"message":"environment(s) considered"}}]}}}' \
  | jq -r '.hits.hits[]._source.message' > /tmp/rolls.txt
grep -v 'rolling for' /tmp/rolls.txt | sed -E 's/^(.{19}).*upgrade_roll (upgrade roll \(deployment [0-9a-f]*\): )?/\1 /'
k -n "kubecoder-$stage" get pods -l app.kubernetes.io/managed-by=kubecoder -o json \
  | jq -r --arg renewed "$renewed" --rawfile log /tmp/rolls.txt '($renewed | split(" ")) as $new
    | .items[] | .metadata.labels["homelab.local/env-id"] as $env
    | [.metadata.annotations["kubecoder.local/secret-checksums"] // "{}" | fromjson | to_entries[] | "\(.key)/\(.value | keys[])"] as $all
    | [$new[] | select(IN($all[]))] as $holds
    | ([$log | split("\n")[] | select(contains("env \($env): rolling for")) | scan("[^ ,]+/[^ ,]+")] | unique) as $for
    | "\(.status.startTime) \($env) \(if $holds == $for then "ok" else "LOOK" end): holds [\($holds | join(" "))], restarted for [\($for | join(" "))]"' | sort
```

For the dev stage set `stage=dev`. After a plan by hand, set `since` to its start and `renewed` to
what it wrote, since `night` doesn't have it: `kubecoder-secret-catalog/<key>` for each catalog key,
`kubecoder-mcp-auth-token/token` for the bearer, with a space between two.

**Reading.**

- One line per start of the controller: how many environments it restarted `for a changed secret`,
  and how many running ones were `already current` and stayed up. `0 with a job in flight`, and no
  line that says an environment `is still running on the old value of a changed secret`. One that
  is: stop and start that environment.
- One line per running environment, each `ok`: it restarted for exactly the renewed keys it holds,
  and one that holds none of them didn't restart.
- `LOOK` needs its reason. An environment that somebody started or restarted after the renewal holds
  the new value without a line in the log. A key that isn't in `renewed` is an earlier change that
  was still pending. Anything else is a fault of KubeCoder's, for its tracker.
- `401` from Elasticsearch: your environment still holds an old password of `reader`. Restart it.

## `random`

The values the tool makes itself: session keys, and the bearers between two of the homelab's own
apps. Every 14 days, a few once a year, the new value goes into the leaf and its copies, and what
reads it restarts. Slice 045.

**Ends:** the old value, once what checks it has restarted.

### Plan and check

`random` is the one kind that is on in dry run, so every night of the dry-run week prints its plans.
Read the last one before the commit:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── random plan of/} p' > /tmp/random.txt
grep -c '^── ' /tmp/random.txt; grep -E '^    (cannot|skipped|not |error)' /tmp/random.txt | sort | uniq -c
grep -B1 'operator step' /tmp/random.txt | grep '^── '; grep -E 'k8s.rollout' /tmp/random.txt | sed 's/.*roll out //' | sort | uniq -c
```

**Reading.**

- The number of plans. In dry run the cap of 10 doesn't hold, so it is the whole first pass.
- One line `not started: it has an operator step, so the leaf is manual-due`, for
  `eso/prd/argocd/prd/webhook` alone. Its plan asks for a confirmation, so no night runs it: the
  operator works it in `secret-rotator ui`. No `cannot be built:` and no `skipped:`.
- What the first pass restarts, and how often. `kubecoder-prd/deployment/kubecoder-controller` is
  among it many times, `registry-prd/deployment/registry` once.
- The leaves whose rotation restarts Pilot aren't in the list. The seed holds each at `never`, and
  its note says until when.

### First night

It is three nights, with no other kind on.

- **The pass.** Every leaf without a stamp is due at once. A night takes 10 of them, in the order of
  their paths, and the nights after it take the rest.
- **What restarts.** Production's KubeCoder controller restarts several times on each of the three
  nights, dev's on some of them. Some of the renewed values are in every environment, others in a
  few. The registry restarts once: a build that pushes or a pod that pulls an image at that moment
  fails, and works when it is tried again.
- **The first proof on production that only the environments with a renewed value restart.** Read
  [which environments restarted](#which-environments-restarted) after the first night. A value that
  every environment holds is renewed in it too, so all of them have restarted by the morning. The
  proof is in the lines of the single controller starts: one that restarted some environments while
  others were `already current`. If the night has no such start, read the next one.

**Settles,** after the night whose console has no `plan(s) past the cap: the next nights take them`
any more: slice 045's V24, the first pass drained the keys without a stamp under the cap of 10 a
night, one kind at a time, `random` first. After the first of the three nights: slice 046's V01, the
dashboard shows when each key last rotated, which is due and which failed. Its `Leaf statuses` lists
the leaves that rotated.

### When it fails

Every step has its undo. A plan that fails puts the old value back in the leaf and its copies and
restarts the same consumers once more, KubeCoder's controller too. The leaf is due again the next
night.

## `ssh-key`

One leaf, `iac/ansible-ssh-key#private`: the private half of the SSH key Ansible logs in with as
`ansible`. A rotation puts a new key on every host that holds the key and takes the old one off. It
has no operator step, so the nightly run takes it, every 14 days. It restarts the prd KubeCoder
controller, which restarts each running environment that holds the key: Ansible's alone, and with
them the one you work from. Slice 060.

The hosts are the Ansible inventory's group `ansible_key`, read when the plan is built:

- `ansible_key_always_up`, reached over SSH: pve, pve1, pve2, srviac, srvk3stest, srvk8s1–4 and
  srvvault1–3;
- `ansible_key_may_be_off`, reached through their PVE node's guest agent: srvk8sdev, wrkdev, and
  `wrkscratchk8s1` and `wrkscratchk8s2` while they exist. A rotation starts one that is off, and
  shuts it down again. One that runs, as wrkdev does by default, stays running.

It goes on right after `random`, as the second kind, moved forward by the operator's ruling
https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D3. So its preparations are the
first of the dry-run week.

**Nobody rotates this key by hand.** That can lock Ansible out of the hosts, and the operator ruled
on 2026-10-11 that it isn't done (slice 064). The way to rotate it out of turn is `rstart
iac/ansible-ssh-key`, and only once the kind is on: `kinds_enabled` doesn't hold that back.

### Prepare

**Done on 2027-01-01:** the token reads as below, and srviac's copy of the key is there since 19:13 UTC.
The seed of the copy isn't run again.

**The token.** The plan reads `ansible.pub` on `main`, commits the new public half through GitHub's
contents API and reads the file back, with the token in `rotator/ssh-key/credentials`. Nothing else
reads it. It is stored since 2026-12-31:

```sh
cd /work/Ansible && scripts/rotator-token.py --check github-ansible
```

**Reading:** `a token of pvginkel, which ends: 2027-12-30 23:00:00 UTC`, `it can write to Ansible`
and `OK`. `NOT FINISHED` or `REFUSED` says what is wrong with it. Then:

- **The operator's:** they correct its access with Edit on the token's page on GitHub, never
  Regenerate, which ends the value. One that has expired they make again: fine-grained, named
  `secret-rotator-ssh-key`, resource owner `pvginkel`, a year; only the repository
  `pvginkel/Ansible`; only Contents, read and write (GitHub adds Metadata). They store it as a new
  version of key `token` at
  https://secrets.home/ui/vault/secrets/kv/show/rotator/ssh-key/credentials , and report that it is
  in and when it ends.
- Run the check again, and stamp a new one with its end date, as section 6 of
  [the go-live](secret-rotator-go-live.md#6--the-annotations-and-the-first-stamps) does.

#### srviac's copy of the key

srviac keeps the current key outside OpenBao, in
`/var/lib/iac/ansible-ssh-key/id_ed25519_ansible`, root's, mode `0600`. While OpenBao is down, `iac`
starts from the newest backup of srviac's `secrets.yaml`, which has the key too.
[`iac-cold-boot.md`](iac-cold-boot.md) compares the two, and takes srviac's copy where they differ:
the key was then rotated after that backup.

The role `iac_agent` makes the directory, and `/usr/local/bin/iac` mounts it read-write into every
`iac` container. The same converge installs `check-terraform-drift.sh`, with which `IaC/Scheduled
Drift` passes the cloud-init snippets that each rotation re-renders. The converge is done, and the
Jenkins agent runs the new shim:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
on_srviac 'sudo ls -ld /var/lib/iac/ansible-ssh-key; ls /usr/local/bin/check-terraform-drift.sh
  grep -c ANSIBLE_KEY_DIR /usr/local/bin/iac
  sudo docker exec jenkins-agent grep -c ANSIBLE_KEY_DIR /usr/local/bin/iac'
```

**Reading:** `drwx------ 2 root root … /var/lib/iac/ansible-ssh-key`, the script's path, `2` and
`2`, as on 2026-12-31. If not:

- The directory, the script or the first `2` is missing: converge srviac, first with `--check`, and
  read each change before the apply: `cd /work/Ansible/ansible && cexec iac poetry run
  ansible-playbook playbooks/site.yml --limit srviac --check`. The apply reads `changed: [srviac]`
  under the handler `Run IaCAgent install.sh`, and shows no more of it. Then run the block above
  again.
- `0` last: the agent's container bind-mounts the file that the converge replaced, and still runs
  the old shim. A rotation run by a build of it would fail at `ssh.key_copy` and roll back. Restart
  it while no build runs. `jcurl '/computer/IaC%20Agent/api/json?tree=idle,offline'` must have
  `"idle":true` before `on_srviac 'sudo systemctl restart jenkins-agent.service'`, and
  `"offline":false` within a minute after it.

**The seed of the copy**, once, from the key the leaf holds: `iac-impl` writes it into each `iac`
container's `/root/.ssh` at its start. From the first rotation on, the rotation's `ssh.key_copy`
switches the copy, and puts the old key back on a rollback. Nothing else writes it, so a restore of
OpenBao from an older snapshot leaves it as it is.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'install -m 0600 /root/.ssh/id_ed25519_ansible /var/lib/iac/ansible-ssh-key/id_ed25519_ansible &&
  ls -ln /var/lib/iac/ansible-ssh-key &&
  ssh-keygen -y -f /var/lib/iac/ansible-ssh-key/id_ed25519_ansible' \
  | tee /dev/stderr | grep -cF "$(cut -d' ' -f2 ansible/roles/bootstrap/files/ansible.pub)"
```

**Reading:** `-rw------- 1 0 0 … id_ed25519_ansible`, the copy's public half, and `1`: it is the
half that `ansible.pub` holds. `0`: the leaf and the committed file differ. Stop, and find which of
the two the hosts take.

### Plan and check

**Seen on 2027-01-01, 19:13 to 19:17 UTC:** the plan and every check read as below. srvk8sdev was off,
was started for it, and is off again.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan iac/ansible-ssh-key'
```

**Reading:** `ssh-key plan of private · due: never rotated`, the description, then these steps and
no `you` line. The key has no stamp, so the kind's first night rotates it.

| Step | What it reads, and what it does |
| --- | --- |
| `vm.start` | `start srvk8sdev if it is off`, and the same for `wrkdev`, `wrkscratchk8s1` and `wrkscratchk8s2` |
| `ssh_key.reach` | `check that the 12 hosts reached over SSH answer` |
| `ssh.keygen` | silent: a new ed25519 pair |
| `ansible.run` | `authorise the new key for ansible on every host and log in with it`: `playbooks/rotate-ansible-key.yml` adds the new public half, then logs in to each host with the new private half |
| `github.commit` | `commit ansible/roles/bootstrap/files/ansible.pub to pvginkel/Ansible`: on `main`, for the bootstrap role and Terraform's cloud-init |
| `kv.write` | `write iac/ansible-ssh-key`: from here on the rotator logs in with the new key |
| `kv.copy` | `copy to eso/prd/kubecoder/prd/catalog#ssh-key-ansible` |
| `ssh.key_copy` | `switch srviac's copy of the key to the new one` |
| `eso.sync` | `sync ExternalSecret kubecoder-prd/kubecoder-secret-catalog`, the one that reads the leaf or its copy |
| `k8s.rollout` | `roll out kubecoder-prd/deployment/kubecoder-controller` |
| `ansible.run` | `take the old key for ansible off every host`: exactly the old public half, with the new key as its login |
| `kv.stamp` | silent |

- Another `eso.sync` is an ExternalSecret that has started to read the leaf or the catalog: read it.
- `cannot be built:`: stop and read it. `the Ansible inventory … has no group …`: the group is gone
  from `ansible/inventories/prd/hosts.yml` on Ansible's `main`, which each `iac` container clones at
  its start.

The checks below make the calls that the plan's steps make, with the rotator's own clients and the
key the leaf holds. None prints a private key. Two change something: the start of srvk8sdev, and its
shutdown.

**The tools, the hosts and the token.** Before it starts the plan, the nightly run has
`ssh_key.reach` log in to each always-up host and run `true`. The commit step first reads
`ansible.pub` with the token:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
command -v ansible-playbook ssh-keygen
check 'from secret_rotator.inventory import ALWAYS_UP, MAY_BE_OFF, read
from secret_rotator.kinds.ssh_key.steps import Reach
from secret_rotator.sshsteps import Ssh
from secret_rotator.github import GitHub
found = read()
print("always up:", *found.hosts(ALWAYS_UP))
print("may be off:", *found.hosts(MAY_BE_OFF))
print(Reach(Ssh(), found.hosts(ALWAYS_UP)).unanswered(bao))
github = GitHub()
github.authenticate(val("rotator/ssh-key/credentials#token"))
held = github.contents("pvginkel/Ansible", "ansible/roles/bootstrap/files/ansible.pub", "main")
print("not found" if held is None else held[0].strip())'
EOF
```

**Reading.**

- Two paths. Without `ansible-playbook`, every `ansible.run` fails with `ansible-playbook is not on
  the PATH` before it changes anything: stop.
- `always up: pve pve1 pve2 srviac srvk3stest srvk8s1 srvk8s2 srvk8s3 srvk8s4 srvvault1 srvvault2
  srvvault3`, `may be off: srvk8sdev wrkdev wrkscratchk8s1 wrkscratchk8s2`, then `None`. In place of
  the `None`, `<host> does not answer: …` names a host that is down: on such a night the run skips
  the plan, with that line on the card. A host that refuses the login counts as an answer here, and
  fails the playbook's check below.
- The public half that `ansible.pub` holds, `ssh-ed25519 … ansible`. `HTTP 401`: GitHub refuses the
  token. The repository is public, so this read shows only that GitHub takes the token. That it can
  write is what `rotator-token.py --check` tried.

**The start of srvk8sdev**, as `vm.start` makes it, `sudo -n qm start 919` on its node, and the wait
for its guest agent. The operator's renewal of their Linux password starts and stops the same two VMs.
So the block of [the operator's screen](#the-operators-screen) has to read no session `secret-rotator`
first, and again before the shutdown:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'import time
from secret_rotator.vmsteps import Pve
pve = Pve()
for name in ("wrkdev", "wrkscratchk8s1", "wrkscratchk8s2"):
    print(name, pve.find(name), flush=True)
guest = pve.live(pve.find("srvk8sdev"))
print("srvk8sdev", guest, flush=True)
if guest.status != "running":
    pve.start(guest)
for _ in range(90):
    why = pve.agent(guest)
    if why is None:
        break
    time.sleep(10)
print("agent:", why)'
```

**Reading.**

- `wrkdev Guest(name='wrkdev', node='pve', vmid=112, status='running', uptime=…)`, then
  `wrkscratchk8s1 None` and `wrkscratchk8s2 None` while no scratch VM exists. The plan leaves a VM
  that doesn't exist alone, and starts one that is stopped, wrkdev among them. The playbook's check
  below starts none: with `status='stopped'` for wrkdev, start it first, `ssh root@pve 'qm start
  112'`, and shut it down after the check.
- `srvk8sdev Guest(name='srvk8sdev', node='pve', vmid=919, status='stopped', uptime=0)`, as its own
  node has it now. The cluster's list, which the lines above come from, can be ten seconds behind.
  `status='running'`: somebody uses srvk8sdev, so leave out the shutdown below.
- `agent: None`. After 15 minutes without an answer it says why: the nightly run would skip the plan
  after the same wait. Read why before you go on.
- A traceback from `qm start 919 on pve`: PVE refuses the start, and every plan would fail at its
  `vm.start`. Stop.

**The playbook**, as the add run runs it, with the key the leaf holds, which every host has already.
The snippet writes the extra vars that the plan stages into a `0600` file on tmpfs, with where each
VM that may be off runs. `--check` reaches the guest agents of srvk8sdev and wrkdev for real, in
check mode, and skips the proof. The two parts share the file, so they share a container:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
check 'import json
from pathlib import Path
from secret_rotator.inventory import MAY_BE_OFF, read
from secret_rotator.sshsteps import public_line
from secret_rotator.vmsteps import Pve
pve, private = Pve(), val("iac/ansible-ssh-key#private")
found = {vm: pve.find(vm) for vm in read().hosts(MAY_BE_OFF)}
where = {f"key_rotation_vm_{vm}": "absent" if g is None else f"{g.node}/{g.vmid}" for vm, g in found.items()}
os.umask(0o077)
Path("/dev/shm/rotate-check.json").write_text(json.dumps({"key_rotation_state": "present",
    "key_rotation_public": public_line(private, "ansible"), "key_rotation_private": private} | where))
print(where)'
cd /work/Ansible/ansible && ansible-playbook playbooks/rotate-ansible-key.yml --check \
  --extra-vars @/dev/shm/rotate-check.json
rm -f /dev/shm/rotate-check.json
EOF
```

**Reading.**

- `{'key_rotation_vm_srvk8sdev': 'pve/919', 'key_rotation_vm_wrkdev': 'pve/112',
  'key_rotation_vm_wrkscratchk8s1': 'absent', 'key_rotation_vm_wrkscratchk8s2': 'absent'}` while no
  scratch VM exists.
- The `PLAY RECAP`: `localhost`, the 12 always-up hosts, srvk8sdev and wrkdev, each `changed=0
  unreachable=0 failed=0`. Every host holds the key, and the check changes nothing.
- `changed=1` on a host: its `authorized_keys` lacks the key the leaf holds, though Ansible logs in
  there. Read which key it takes before you go on.
- `unreachable=1`: the container's SSH to that host fails at its key, the host CA or the login. The
  playbook never connects to srvk8sdev or wrkdev itself: their tasks run on their PVE node.
- `failed=1` on srvk8sdev or wrkdev, at `Set the key in the authorized_keys file through the guest
  agent`: the guest exec failed, and its output names what refused: sudo, qm or the guest agent.
  Stop.

**The shutdown**, as the run makes it after a plan that started srvk8sdev, `sudo -n qm shutdown 919
--timeout 300 --forceStop 1`:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'from secret_rotator.vmsteps import Pve
pve = Pve()
guest = pve.find("srvk8sdev")
pve.shutdown(guest)
print(pve.live(guest))'
```

**Reading:** within 5 minutes, `Guest(name='srvk8sdev', node='pve', vmid=919, status='stopped',
uptime=0)`. A traceback from `qm shutdown 919 on pve`: a night would leave srvk8sdev running, with
the console line `srvk8sdev is not shut down: …`. The standing card would list it under *VMs left
up*, and every nightly run would try again ([`openbao.md`](openbao.md) §5). Read the traceback, then
shut srvk8sdev down by hand.

### Before the commit

**Can't be undone, the operator is asked first:** each rotation takes the old key off every host. A
rollback puts it back only until the plan is done.

Read the plan again, as above. Then **the way in that doesn't need this key**: from here on a
person's way in without OpenBao is the account `pvginkel`, its key
`ansible/roles/bootstrap/files/pvginkel.pub`. Every machine needs it, with the key and a working
sudo. It was tried on every host on 2026-12-31, but for srvk3stest, which came after. There the
account has no password, on purpose, since a build is root on that VM; one that Ansible is locked out
of is rebuilt ([`test-vm.md`](test-vm.md#rebuild)). The last value of each host is how many keys
`ansible` has there:

```sh
cd /work/Ansible/ansible && cexec iac poetry run ansible ansible_key_always_up -b -m shell \
  -a "id -nG pvginkel; passwd -S pvginkel | cut -d' ' -f2; grep -cF '$(cut -d' ' -f2 roles/bootstrap/files/pvginkel.pub)' ~pvginkel/.ssh/authorized_keys; grep -c . ~ansible/.ssh/authorized_keys"
```

**Reading:** for each of the 12 hosts `CHANGED | rc=0` and four lines:

- groups with `sudo` among them;
- `P`: a password is set, which `sudo` asks for. On srvk3stest `L`, no password;
- `1`: the key is there;
- the number of `ansible`'s keys, `1` on each of the other 11 on 2026-12-31. Note them in your
  report: the morning after the rotation, each host must have the same number.

**Seen on 2027-01-01, 20:00 UTC:** all read as above, with `1` key of `ansible`'s on each of the 12
hosts. srvvault1, srvvault2 and srvvault3 had read `L` earlier that day: a drill rebuilt the three, and
the role `bootstrap` makes the account without a password. The operator's
[renewal](#the-renewal-by-hand) gave it one there again, and they read `P` since.

`no such user`, an `L` on any other host, `NP` or a `0` in the third line: that way in is broken
there. Stop. An `L` is a host that was rebuilt since the password was set. The check doesn't reach the
hosts that may be off: srvk8sdev, wrkdev and the scratch VMs.

**The drift job is green.** Otherwise the build after the night can't show that the rotation alone
changed something:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl "/job/IaC/job/Scheduled%20Drift/lastBuild/api/json?tree=number,result,timestamp,description" \
  | jq -r '"\(.number) \(.result) \(.timestamp / 1000 | todate)", .description // "no description"'
```

**Reading:** the last 11:24 UTC, and `SUCCESS`, or `UNSTABLE` with `no description`: every prd check
passed, and srvk8sdev's were left out because it is off. Anything else names what drifted. Mend
that, and commit only after a green build.

Then commit `ssh-key` into `kinds_enabled`, alone.

**The operator's:** once the commit is in, they delete the `ansible` user's private key from
RoboForm's entry "Homelab SSH key", and report that it is gone. From then on the key is in OpenBao,
in its catalog copy, in srviac's copy and in each backup of srviac's `secrets.yaml`, and the runbooks
take it from there: `iac-cold-boot.md` from the newest backup, or from srviac's copy where that is
newer, while OpenBao is down, and
[`operator-workstation.md`](operator-workstation.md#ansible-service-key--used-by-ansible-to-reach-managed-vms-as-ansible)
on a workstation. A `~/.ssh/id_ed25519_ansible` from an old copy stops working at the first
rotation.

### First night

What a night of this kind does:

- Every always-up host must answer. One that doesn't, as srvk3stest while it is switched off for
  wrkmariska ([`test-vm.md`](test-vm.md#while-it-is-switched-off)), skips the plan the quiet way: no
  rotation, no rollback, no Telegram. The card lists it, `` `iac/ansible-ssh-key`: its ssh-key plan
  of private: <host> does not answer: ssh: connect to host <host> port 22: … ``, and the key is due
  again the next night. A host that answers and refuses the key fails the plan.
- srvk8sdev, off by default, is started through its node, and its guest agent gets up to 15 minutes.
  Once the plan ends, whatever its outcome, the run shuts it down again. Past the 15 minutes the
  plan is skipped the same quiet way, and srvk8sdev is shut down again. wrkdev goes the same way
  when it is off, and so does a scratch VM that exists. One that doesn't exist needs nothing, since
  Terraform builds it with the committed key.
- The commit, `rotate the ansible user's SSH key (secret-rotator)`, lands on Ansible's `main` and
  starts `IaC/Build-Main`. From then until the next apply of `terraform/prd`, every prd plan
  replaces the cloud-init snippets of the ten VMs that Terraform built from scratch. `IaC/Scheduled
  Drift` passes that, and fails on any other change. The apply re-renders them and changes no VM.
- Each running environment that holds the key restarts, Ansible's alone, and writes the new key to
  `~/.ssh/id_ed25519_ansible` at its start. srviac's `iac` containers take it from the leaf at their
  next start.
- From the plan's `kv.write` on, every later step of that night that logs in as `ansible` uses the
  new key, this plan's and those of the plans after it.

**The console**, the morning after:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | sed -n '/ssh-key plan of/,/^\(── \|card: \)/p'
```

**Reading:** `ssh-key plan of iac/ansible-ssh-key (private)`, these `✓` lines, then `srvk8sdev shut
down on pve` and `rotated`:

- `start srvk8sdev if it is off · srvk8sdev started on pve: it is shut down again after the plan`,
  `start wrkdev if it is off · wrkdev runs on pve: left running`, and `start wrkscratchk8s1 if it is
  off · wrkscratchk8s1 does not exist: nothing to start`, the same for `wrkscratchk8s2`;
- `check that the 12 hosts reached over SSH answer · 12 hosts answer`;
- `authorise the new key for ansible on every host and log in with it · <n> hosts ok, 14 changed`:
  the recap's hosts, `localhost` among them, with the 12 always-up hosts, srvk8sdev and wrkdev
  changed;
- `commit ansible/roles/bootstrap/files/ansible.pub to pvginkel/Ansible · <sha7>:
  ansible/roles/bootstrap/files/ansible.pub committed to main`;
- `write iac/ansible-ssh-key` and `copy to eso/prd/kubecoder/prd/catalog#ssh-key-ansible`;
- `switch srviac's copy of the key to the new one · /var/lib/iac/ansible-ssh-key/id_ed25519_ansible
  holds the new key, SHA256:<fingerprint>`;
- the sync of `kubecoder-prd/kubecoder-secret-catalog` and the rollout of the controller;
- `take the old key for ansible off every host · <n> hosts ok, 14 changed`.

**The new key in its places**, from the pod, which has restarted since:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
git fetch -q; pub=ansible/roles/bootstrap/files/ansible.pub
last=$(git log -1 --format=%H origin/main -- "$pub")
new=$(git show "$last:$pub" | cut -d' ' -f2); old=$(git show "$last^:$pub" | cut -d' ' -f2)
git log -1 --format='%h %cI %s' "$last"
jcurl "/job/IaC/job/Build-Main/api/json?tree=builds[number,result,actions[remoteUrls,lastBuiltRevision[SHA1]]]{0,5}" \
  | jq -r '.builds[] | "\(.number) \(.result) \([.actions[]? | select(.remoteUrls[0]? // "" | endswith("/Ansible.git")) | .lastBuiltRevision.SHA1[:7]][0])"'
ssh-keygen -y -f ~/.ssh/id_ed25519_ansible | grep -cF "$new"
srviac 'ssh-keygen -y -f /var/lib/iac/ansible-ssh-key/id_ed25519_ansible' | grep -cF "$new"
ssh -i ~/.ssh/id_ed25519_ansible -o IdentitiesOnly=yes ansible@pve 'sudo qm status 919'
f='~ansible/.ssh/authorized_keys'
cd ansible && cexec iac poetry run ansible ansible_key_always_up -m shell \
  -a "grep -cF '$old' $f; grep -cF '$new' $f; grep -c . $f"
```

**Reading.**

- The newest commit to `ansible.pub`: the console's `<sha7>`, its time, then `rotate the ansible
  user's SSH key (secret-rotator)`. Another commit names another writer of the file: read it.
- A `SUCCESS` build of Build-Main at that `<sha7>` or a later one. A failed one: read its console.
- `1`: the pod's key is the new one. `0`: the environment has not restarted since the rotation.
- `1`: srviac's copy holds the new key.
- `status: stopped`: the run shut srvk8sdev down again, read with the pod's key alone. The standing
  card, as [§ Reading a night](secret-rotator-go-live.md#reading-a-night) finds it, has no section
  *VMs left up*.
- Each of the 12 hosts `CHANGED | rc=0` with `0`, `1`, and the number it had before the commit. The
  old half is gone, the new one is there, and no other key of `ansible` went with it. Ansible is
  root on the hosts, so the path has to name `~ansible`: a bare `~` is root's file, which never held
  the key.

### The old key is refused everywhere

A line in `authorized_keys` shows what a host should take. This block shows what it does take,
srvk8sdev included: it logs in to every host with the old key, which the leaf's previous version
still holds, and with the new one. The old key goes into a file on tmpfs, which the block removes at
its end. It starts srvk8sdev, and shuts it down again if it was off. It can take 20 minutes, so run
it in the background:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
git fetch -q; pub=ansible/roles/bootstrap/files/ansible.pub
last=$(git log -1 --format=%H origin/main -- "$pub")
new=$(git show "$last:$pub" | cut -d' ' -f2); old=$(git show "$last^:$pub" | cut -d' ' -f2)
f=/dev/shm/ansible-old hosts=/dev/shm/srvk8sdev-host
v=$(bao kv metadata get -mount=kv -format=json iac/ansible-ssh-key </dev/null | jq '.data.current_version - 1')
(umask 077; bao kv get -mount=kv -version="$v" -field=private iac/ansible-ssh-key </dev/null | sed '$a\' >"$f")
echo "version $v is the old key: $(ssh-keygen -y -f "$f" | grep -cF "$old")"
login() {  # login <key file> <known_hosts> <host key algorithms> <host>
  ssh -F none -i "$1" -o IdentitiesOnly=yes -o IdentityAgent=none -o BatchMode=yes \
    -o ConnectTimeout=10 -o ConnectionAttempts=20 -o UserKnownHostsFile="$2" \
    -o GlobalKnownHostsFile=/dev/null -o HostKeyAlgorithms="$3" "ansible@$4" echo LET IN </dev/null 2>&1 | tail -n 1; }
ca=ansible/files/known_hosts.d/homelab algs=ssh-ed25519-cert-v01@openssh.com,ssh-ed25519
for h in pve pve1 pve2 srviac srvk3stest srvk8s{1..4} srvvault{1..3} wrkdev; do
  echo "$h: old: $(login "$f" $ca $algs $h) new: $(login ~/.ssh/id_ed25519_ansible $ca $algs $h)"; done
read -r node vmid < <(ssh -o BatchMode=yes ansible@pve 'sudo pvesh get /cluster/resources --type vm --output-format json' </dev/null \
  | jq -r '.[] | select(.name == "srvk8sdev") | "\(.node) \(.vmid)"')
onnode() { ssh -o BatchMode=yes "ansible@$node" "$@" </dev/null; }
state=$(onnode "sudo qm status $vmid"); state=${state#status: }
echo "srvk8sdev: $node $vmid $state"
guest() { onnode "sudo qm guest exec $vmid -- $*" | jq -r '."out-data" // ."err-data" // "no output"'; }
[ "$state" = running ] || onnode "sudo qm start $vmid"
for i in {1..90}; do onnode "sudo qm guest cmd $vmid ping" 2>/dev/null && break; sleep 10; done
keys=/home/ansible/.ssh/authorized_keys
echo "in its file: old $(guest grep -cF "$old" $keys) new $(guest grep -cF "$new" $keys) all $(guest grep -c . $keys)"
echo "srvk8sdev $(guest cat /etc/ssh/ssh_host_ed25519_key.pub)" >"$hosts"
echo "srvk8sdev: old: $(login "$f" $hosts ssh-ed25519 srvk8sdev) new: $(login ~/.ssh/id_ed25519_ansible $hosts ssh-ed25519 srvk8sdev)"
[ "$state" = running ] || onnode "sudo qm shutdown $vmid --timeout 300 --forceStop 1"
onnode "sudo qm status $vmid"
rm -f /dev/shm/ansible-old /dev/shm/srvk8sdev-host
```

srvk8sdev's host key is read through its guest agent, since its SSH host certificate lapses while it
is off.

**Reading.**

- `version <n> is the old key: 1`. `0`: the previous version isn't the key of before this rotation,
  so the rest proves nothing about it. Set `v` to the version that was current before the night.
- 13 lines `<host>: old: ansible@<host>: Permission denied (publickey…). new: LET IN`. `old: LET
  IN`: the host still takes the old key. Read its `authorized_keys` and the removal run's output in
  the night's console.
- `srvk8sdev: pve 919 stopped`, then `in its file: old 0 new 1 all <n>`, then its own line, like the
  thirteen above. A `Connection refused` or a timeout instead of `Permission denied` is no refusal:
  run the block again. On wrkdev it means that wrkdev is off: start it first, and shut it down
  after.
- `status: stopped`.

**Settles:** slice 060's V09 (the add run logged in to every host with the new key before OpenBao
was written, exactly the old half is gone, each host's number of keys is unchanged) and V11 (the
guest-agent path to srvk8sdev: `14 changed` twice, and its own lines here). On a host where
`ansible` had one key, the unchanged number shows only that nothing else was added or removed. That
another key stays is what the playbook's own test holds.

**The next `IaC/Scheduled Drift`**, which starts at about 11:24 UTC:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
drift=/job/IaC/job/Scheduled%20Drift/lastBuild
jcurl "$drift/api/json?tree=number,result,timestamp,description" \
  | jq -r '"\(.number) \(.result) \(.timestamp / 1000 | todate)", .description // "no description"'
jcurl "$drift/consoleText" | sed 's/^\[[0-9]\{4\}-[0-9T:.Z-]*\] //' \
  | grep -E -A 10 'check-terraform-drift(\.sh)?:|^No changes\.|^ERROR: Check Terraform drift'
```

**Reading:** a time after the rotation, and `check-terraform-drift: not drift — the plan only
re-renders cloud-init snippets, which no running VM reads:` with the ten snippets' addresses, or
`No changes.` once `terraform/prd` was applied since.

- **Don't go by the result alone.** While srvk8sdev is off the build is `UNSTABLE` at best, and
  drift in any other check makes it `FAILURE`. `UNSTABLE` with `no description` means that every prd
  check passed. With a description, the rotation is fine if it doesn't name `Check Terraform drift
  (prd)`, and if what it names was red before the rotation too: compare with the build before it.
- `check-terraform-drift: plan changes …`: the plan has another change than the snippets. Read it.
- `check-terraform-drift.sh: not found`: the agent still runs the old shim. Restart it, as Prepare
  says.

**Settles:** slice 060's V16: every host takes the new key and refuses the old one, srvk8sdev was
started and shut down, srviac's copy has the new key, the commit is on `main` with Build-Main green,
the drift job passes the snippets, and the pod logs in with the new key.

**The kind is done only now.** The next one goes on once V16 reads `pass`. A host that still takes
the old key stops the order.

### When it fails

- **Before its `kv.write`**, at the add run or the commit: the Telegram line ends `The run rolls it
  back; the leaf is due again.` The rollback takes the new public half off every host again, with
  the old key as its login. Nothing else changed. A host that doesn't answer doesn't stop it: the
  line of that undo ends `; skipped <host> (<why>)`, and the new public half may stay on that host.
  It opens nothing there, since its private half goes with the plan. A commit that GitHub refuses
  with `HTTP 403` is a token without Contents' write.
- **After it**, at srviac's copy, the sync, the rollout or the removal, the rollback goes in this
  order:
  - it puts the old public half back where a removal took it off;
  - it puts back srviac's copy, the catalog copy and the leaf, and from the leaf on logs in with the
    old key again;
  - it commits the old `ansible.pub` back, `revert "rotate the ansible user's SSH key"
    (secret-rotator)`, which starts Build-Main a second time;
  - it takes the new public half off every host;
  - last it runs again those of the sync and the rollout that ran. A second rollout restarts the
    same environments again.
- `/var/lib/iac/ansible-ssh-key/id_ed25519_ansible cannot be written`: a build whose `iac` container
  lacks srviac's directory, so the agent still runs the old shim.
- **From the `kv.write` on, a host that doesn't answer** stops the rollback part-way, with a
  Telegram message: a version of the leaf keeps the new private half, so its public half has to come
  off that host too. Once the host is back, take the plan up by hand. It restarts the controller,
  and with it your environment: call `queue_resume_nudge` first, and `rwait` again after the resume.

  ```sh
  cd /work/Ansible && . scripts/rotator-agent.sh
  rstart iac/ansible-ssh-key; rwait; rsee
  ```

  At `[r]etry, [d]etails or e[x]it?` answer `rsend r`, then `rwait` until `ENDED`, `rsee` and
  `rend`.
- `srvk8sdev is not shut down: …`: it stays up after the night, and the rotation itself stands. The
  card has it under *VMs left up*, and every nightly run tries again. [`openbao.md`](openbao.md) §5
  says how to take it down sooner, or to keep it.

## The operator's screen

`secret-rotator-ui` runs SecretRotator's UI on srviac, in the tmux session `secret-rotator`. A plan
with an operator step never runs at night. It runs there, or in a terminal with
`secret-rotator-run <leaf>`, which has a tmux session of its own ([`openbao.md`](openbao.md) §5), or
as `rstart` by an agent who leaves the operator's own part to them. These kinds have such plans:
`random`, for Argo CD's webhook secret, `eso/prd/argocd/prd/webhook`; `manual` and `external`, all of
them; `approle`, for `iac-agent` and `openbao-admin`; `pve-root-password`, `operator-password` and
`step-ca-password`; and `samba-user`, for the personal account. Slice 052.

`kinds_enabled` never holds such a plan back: the UI and `secret-rotator run` build and run it from
the store's entries. Start none before its `plan` reads as below.

The UI runs in tmux because an SSH session can end under it, and a KubeCoder environment too: the
plan of the PVE password restarts Ansible's environments. A UI started without tmux goes with its
session. The plan then stops mid-step until a Resume, or runs on alone and holds the rotator's lock.
srviac has tmux and a script for each of the two sessions:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
on_srviac 'command -v tmux secret-rotator-ui secret-rotator-run
for u in ansible pvginkel; do echo "$u:"; sudo -u $u tmux list-sessions; done' 2>&1
```

**Reading:** `/usr/bin/tmux`, `/usr/local/bin/secret-rotator-ui` and
`/usr/local/bin/secret-rotator-run`. Then, for each of the two accounts that the operator may come in
as, the sessions they have open, or `error connecting to …` or `no server running on …`. A path that
is missing is a converge of srviac: `site.yml --limit srviac`, as in [`ssh-key`](#ssh-key).

**Each account has a tmux of its own.** The same command as `ansible` and as `pvginkel` opens two UIs,
and neither account's `tmux list-sessions` shows the other's. On 2027-01-01 two logins as `ansible`
from the operator's own machine weren't accepted. The operator came in as `pvginkel`, where the UI's
`sudo` asks for their Linux password.

**The operator's** way in: `ssh -t ansible@srviac secret-rotator-ui`, or the VS Code task
**secret-rotator ui (srviac)**, which runs the same. From a machine without `ansible`'s key it is
`ssh -t pvginkel@srviac secret-rotator-ui`. While the UI is open, or its terminal was closed without
quitting it, the block above reads one line for the account, with the session `secret-rotator`. After
they quit with `q`, and the backup has ended, it reads no session.

**It comes back after a lost session,** slice 052's V19, settled on 2027-01-01 by srviac's log of the
operator's renewal. Twice their SSH session ended while the UI ran. The next one started no second UI,
and it ended in the same second as the one that was there.

**Settles:** the first session through the VS Code task, slice 051's V05: see [after the
go-live](secret-rotator-post-go-live.md#5--the-first-session-in-the-rotators-screen-and-the-mock-repository).
The sessions of 2027-01-01 came in another way, so it is still owed.

**The rule for the operator:** always start it with one of these, and run the same one again, as the
same account, after a lost session. `Ctrl-b d` leaves the UI running without you, and quitting the UI
ends the session. A UI that exits with an error holds its output until Enter. The UI reads its list of
plans and the day at its start alone: one that was left open for days is closed and opened again.

**The backup after a plan.** Every plan that has ended in the UI, done, rolled back or cancelled, is
followed by a backup. Its box shows the outcome at once, with `the backup runs` beside it. Until the
backup has ended no other plan starts or goes on, no `external` key takes its **Done**, and `q`
closes the UI only then. A backup that failed opens the dialog `The backup failed`. The rotation
stands all the same, and they report what the dialog says.

An agent's `rstart` runs on a tmux server of its own, so the two don't meet there. One plan runs at
a time all the same: with the other's plan under way, a run says `Another plan runs: …` and asks
whether to break its lock. The answer is `n`.

## `manual` and `external`

They go on together, in one commit, and execute nothing: each of their plans has a step of the
operator's, and such a plan never runs at night. What goes on is the announcement of the rotations
that are due. Slice 045.

### Before the commit

- The notes of the keys that are renewed by hand are complete: [the pre-go-live
  runbook](secret-rotator-pre-go-live.md#3-the-missing-facts-in-the-notes). The prompt of a key
  shows its note.
- Tell the operator what is coming: the next morning's message names every such key that has no
  stamp and isn't at `never`. That is 60 of the 76, 41 `manual` and 19 `external`, with the stamps
  that the go-live gives. Three of the 41 are the Terraform states' public key, which go
  once it is out of OpenBao. Each key renewed by hand and stamped since is one fewer.

### First night

It restarts nothing.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── (manual|external) plan of/} p' > /tmp/manual.txt
grep -c '^── ' /tmp/manual.txt; grep '^    ' /tmp/manual.txt | sort | uniq -c
```

**Reading.**

- One plan per key, and under each the one line `not started: it has an operator step, so the leaf
  is manual-due`.
- The standing card has the section `Manual rotations due`, a line per leaf:
  ``Manual rotation of <keys> at `<leaf>` is due``.
- The night's Telegram message holds the same lines. A key stays in it every night until it is
  worked. Later, a key that is not due yet gets its line 28, 21 and 14 days before the day, and then
  every night from 13 days before it.
- The first digest is long. That is expected, and the night is clean with it.

**The operator's:** they work the keys in `secret-rotator ui`, with the VS Code task
**secret-rotator ui (srviac)**, one at a time and when it suits them. A `manual` key takes a new
credential from its vendor's page, an `external` one the procedure in its note and then **Done**
([`external-key-due.md`](external-key-due.md)). They report nothing for it: the box reads `done`,
and the key is gone from the next night's list. An agent works none of these keys by itself. Nobody
works `age_public_key` of `iac/tf-backend` and `tf-backend-age-public-key` of the two KubeCoder
catalogs, where they are still listed: section 6 of [the
go-live](secret-rotator-go-live.md#6--the-annotations-and-the-first-stamps) says why. The first
session is read in [the post-go-live
runbook](secret-rotator-post-go-live.md#5--the-first-session-in-the-rotators-screen-and-the-mock-repository).

## `approle`

The secret_ids of OpenBao's AppRoles: the rotator's own in `iac/rotator-approle`, the others behind
the marker leaves `rotator/approle/<role>`. A rotation mints a secret_id that expires after four
times the interval and never sooner than 90 days, logs in with it, delivers it, and destroys the one
the consumer held. Every 14 days for `rotator`, `backup`, `eso`, `eso-dev` and `jenkins`, every 90
for `iac-agent` and `openbao-admin`. The Secret of `eso-dev` is on the dev cluster, so its plan
starts srvk8sdev when it is off, and the run shuts it down again. Slice 045, and 063 for `eso-dev`.

**Ends:** the secret_id the consumer held.

### Plan and check

**Seen on 2027-01-01:** the counts and all seven plans read as below, and so does the check on dev, at
20:49 UTC with all five lines. The kind waits for nothing on dev: `eso-dev`'s plan waits out [the second
restart of dev's apiserver](#the-second-restart-of-devs-apiserver) by itself.

The rotator can't read which secret_id `jenkins`, `backup`, `iac-agent` and `openbao-admin` hold. So
its mint for a role that has more than one fails before it mints. For `eso` and `eso-dev` it reads
the Secret, so they may have more:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for r in jenkins backup iac-agent openbao-admin; do printf '%s ' "$r"; bao list -format=json "auth/approle/role/$r/secret-id" </dev/null | jq length; done
iacsh <<'EOF'
for l in iac/rotator-approle rotator/approle/{backup,eso,eso-dev,jenkins,iac-agent,openbao-admin}; do
  secret-rotator plan $l | awk '/^[^ ]/ {print} /^  [^ ]/ {p = /approle plan of|: blocked: |in flight: |cannot be read/} p && !/^      [A-Z]/'; done
EOF
```

**Reading.**

- Each role reads `1`, as on 2026-12-31, and on 2027-01-01 after that day's restore drills, which left
  none extra. A role with more:
  `scripts/rotation/accessor_cleanup.py --role <role>` lists the ones no consumer holds. **Can't be
  undone, the operator is asked first:** the same with `--apply` destroys them, and a destroyed
  secret_id can't be restored.
- Each plan mints, logs in (silent), delivers, writes the leaf, and ends with
  `approle.destroy_old_accessor` and `kv.stamp`. A marker leaf's plan starts with the silent
  `approle.marker`. The deliveries:
  - `iac/rotator-approle`: its own `kv.write`.
  - `backup`: `ansible.run`, `deliver the backup secret_id to the srvvaults`.
  - `eso`: `approle.k8s_secret` into `external-secrets-prd/openbao-eso-approle`, and after the
    `kv.write` the `k8s.rollout` of `external-secrets-prd/deployment/external-secrets-prd`.
  - `eso-dev`: `vm.start` (`start srvk8sdev if it is off`) first, then the same two on dev, and
    after the rollout the `eso.sync` of `ceph-csi-rbd-prd/csi-rbd-secret` on dev. That sync proves
    the new login before the old secret_id is destroyed.
  - `jenkins`: `jenkins.credential` of `724520d1-a0c1-4fa3-8a9e-a027de7f469a`.
  - `iac-agent` and `openbao-admin`: a line with `you`, `operator.show`.
- The mint's line reads `that expires in 90 days`, for the last two `in 360 days`.

**What `eso-dev`'s plan finds on dev.** It reads and writes the Secret with the dev write token of
the KubeCoder catalog, and it goes by the names of a Deployment and an ExternalSecret that no read
of dev checks while dev is off. This starts srvk8sdev when it is off, waits up to 15 minutes until
dev's external-secrets runs, and asks for each write the plan makes, as a dry run that changes
nothing. Run it in the background:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'import time
from secret_rotator.cluster import Cluster, SecretRef
from secret_rotator.devcluster import Dev, connect
from secret_rotator.kinds.approle import DEV_ESO, DEV_SYNCED
from secret_rotator.kube import KubeError
from secret_rotator.vmsteps import Pve
pve, dev = Pve(), Dev(connect)
guest = pve.live(pve.find(dev.vm))
print(guest, flush=True)
if guest.status != "running":
    pve.start(guest)
secret = SecretRef("external-secrets-prd", "openbao-eso-approle")
cluster = Cluster(dev.kube(bao))
def refused(ask):
    try:
        return ask()
    except KubeError as e:
        return str(e)
def held():
    found = cluster.kube.get(secret.path) or {}
    return None if "secret_id" in (found.get("data") or {}) else "it holds no secret_id"
def write(path):
    note = {"metadata": {"annotations": {"secret-rotator/check": "dry run"}}}
    cluster.kube.merge_patch(path + "?dryRun=All", note)
asks = {f"read {secret}": held, f"health of {DEV_ESO}": lambda: cluster.health(DEV_ESO)}
asks |= {f"write {o}": lambda o=o: write(o.path) for o in (secret, DEV_ESO, DEV_SYNCED)}
for _ in range(90):
    left = {what: why for what, ask in asks.items() if (why := refused(ask))}
    if not left:
        break
    time.sleep(10)
print("all hold:" if not left else "NOT:", *(left.items() if left else asks), sep="\n")'
```

**Reading.**

- `Guest(name='srvk8sdev', node='pve', vmid=919, status='stopped', uptime=0)`. `status='running'`:
  somebody uses it, so leave it running at the end.
- `all hold:` and five lines: the read of the Secret `external-secrets-prd/openbao-eso-approle`, the
  health of `external-secrets-prd/deployment/external-secrets-prd`, and the write of the two and of
  the ExternalSecret `ceph-csi-rbd-prd/csi-rbd-secret`.
- `NOT:`, then a line for each that doesn't hold, with why. Don't enable the kind: `eso-dev`'s plan
  would fail there and roll back each night.
  - `CERTIFICATE_VERIFY_FAILED`, on every line: SecretRotator refuses dev's certificate. The check
    prints it only after its 15 minutes. [`k8s-sa-token`](#k8s-sa-token)'s check of the dev apiserver
    shows the same at once, and says what the words after it mean, so run that one first.
  - `HTTP 403`: dev's `edit` doesn't let the token do it.
  - `HTTP 404: no such object` or `does not exist`: dev has it under another name than the kind
    (`DEV_ESO` and `DEV_SYNCED` in SecretRotator's `kinds/approle/__init__.py`).
  - `its Argo Application … does not exist`: the Deployment on dev carries Argo CD's tracking
    annotation, and dev has no Argo CD, so its restart never counts as done.
  - `HTTP 500` on the ExternalSecret: external-secrets' webhook doesn't answer.

Then shut srvk8sdev down with the block **The shutdown** of [`ssh-key`](#ssh-key), unless it ran
before. [`k8s-sa-token`](#k8s-sa-token) and [the Ceph kinds](#the-ceph-checks-on-dev) have a check
on dev too: all of them can go in one start.

### First night

It rotates `backup`, `eso`, `eso-dev` and `jenkins`, which have no stamp, and `iac/rotator-approle`
once it is 14 days old. `eso`'s plan restarts the external-secrets operator, and until it is back no
ExternalSecret syncs. `eso-dev`'s does the same on dev, with srvk8sdev started for it. Nothing else
restarts.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── approle plan of/} p'
for r in jenkins backup eso eso-dev; do printf '%s ' "$r"; bao list -format=json "auth/approle/role/$r/secret-id" </dev/null | jq length; done
k get clustersecretstores.external-secrets.io -o custom-columns='N:.metadata.name,R:.status.conditions[0].reason'
srviac 'secret-rotator plan iac/rotator-approle' | grep 'plan of'
```

**Reading.**

- Each plan ends in `rotated`, its mint's line in `expires <date>`. `iac-agent`'s and
  `openbao-admin`'s read `not started: it has an operator step, so the leaf is manual-due`.
- `1` for each role: the old secret_id is destroyed. `eso` or `eso-dev` with more than one before the
  night has as many as before.
- `openbao-prd Valid`: external-secrets logs in with the new one.
- Under `eso-dev`'s plan the sync on dev has its `✓`, which is the same proof there, and
  `srvk8sdev shut down on pve`. `skipped: srvk8sdev did not answer within 15 min: …`: nothing
  rotated, and the plan is due again the next night.
- The rotator's own plan prints, so it logs in with the secret_id its leaf holds now.
- `jenkins` is proved by the next build that reads a secret from OpenBao, any that ends green.

`backup` is proved by the backup that the night ends with: the leading node logs in to OpenBao with
the new secret_id.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | grep '^backup: the OpenBao snapshot'
```

**Reading:** `backup: the OpenBao snapshot is uploaded by <node> (…)`. `is not uploaded: …` names what
each node said: [`openbao.md`](openbao.md#what-can-go-wrong) has the fixes.

### What stays the operator's

`iac-agent` and `openbao-admin` are due from the first night on, and no night runs them. Their old
secret_ids never expire, so nothing presses.

**The operator's:** the two boxes in `secret-rotator ui`. Each shows the new secret_id on Reveal,
which an agent never presses, and they put it in place:

- `rotator/approle/iac-agent`: over the `OPENBAO_SECRET_ID` literal in srviac's
  `/etc/iac/secrets.yaml` ([`iac-agent.md`](iac-agent.md#secret-rotation)). Then, in a second
  terminal, `ssh ansible@srviac 'sudo iac -c true'` exits 0.
- `rotator/approle/openbao-admin`: at the prompt of `cd /work/Ansible/ansible && cexec iac poetry
  run ansible-vault encrypt_string --stdin-name openbao_admin_secret_id`. The block it prints
  replaces the one in `ansible/inventories/prd/group_vars/openbao.yml`. Then
  `. scripts/bao-login.sh` in a new shell logs in, and they commit and push. Every other checkout of
  Ansible logs in to OpenBao again only after a `git pull`.

They press **Done** only after the test, because Done ends the secret_id that was there before. They
report: both boxes read `done`, both tests passed, and the commit.

An agent then runs `srviac true` and `. scripts/bao-login.sh` after a `git pull`. A failure now
means that the file still holds the old secret_id. For `iac-agent`, mint a new one with the
playbook, as [`openbao.md` §5](openbao.md#5--rotation) gives it for one role. The playbook logs in
as `openbao-admin` itself, so for that one it takes the operator's recovery keys, as step 5 of
[`openbao.md` §3](openbao.md#3--whole-cluster-loss) does.

### When it fails

- `AppRole <role> has <n> secret_ids, and which one … holds cannot be read`: nothing was minted.
  Clean up as above.
- Before the delivery, the undo destroys the new secret_id. The delivery of `eso` and of `eso-dev` is
  undone too: the Secret holds the old one again. If dev is gone by then, `eso-dev`'s rollback stops
  there with both secret_ids alive, and a Retry goes on once dev is back.
- After the delivery of `backup` or `jenkins` the plan isn't rolled back, since the rotator doesn't
  know the secret_id that was there. It stays stopped for
  `secret-rotator run rotator/approle/<role>`, and both secret_ids work until the last step. Mend
  the cause and retry.

## `keycloak-client`

The secrets of the Keycloak clients that no app's Terraform owns: Argo CD, KerstDiner, the Argo CD
hook, the Jenkins pipelines that log in to an app, IoTSupport's admin client, ElectronicsInventory's
client on dev, OpenBao's own OIDC client, and the two clients the kind itself logs in with. Every 14
days, those two yearly. Keycloak makes a new secret, and the tool writes it and restarts what reads
it. Slice 047.

**Ends:** the client's old secret, at the moment Keycloak makes the new one. The consumer fails its
Keycloak calls from then until its restart, and that step has no undo.

### Prepare

**Done on 2027-01-01.** Both logins hold. `rotator/oidc-auth-client` is at version 1, and the converge of
19:17 UTC wrote OpenBao's OIDC config from it: the config's readable fields are what they were, and its
status is `valid`. Step 2 isn't run again. Step 1's block may be, at any time.

**1. The kind's two logins** (W3). The client `secret-rotator` exists in the realms `homelab` and
`homelab-dev` since 2026-12-31, each with its secret in `rotator/keycloak-client/<realm>`. Check
each the way the kind uses it: a login with the client's own secret, then a lookup in the admin API.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
kcapi() { local base=https://auth.ginbov.nl; [ "$1" = homelab-dev ] && base=http://keycloak-dev.home
  bao kv get -mount=kv -format=json "rotator/keycloak-client/$1" </dev/null \
    | jq -r '.data.data | "grant_type=client_credentials&client_id=\(.client_id | @uri)&client_secret=\(.client_secret | @uri)"' \
    | curl -fsS --data @- "$base/realms/$1/protocol/openid-connect/token" | jq -r .access_token \
    | sed 's/^/Authorization: Bearer /' | curl -fsS -H @- "$base/admin/realms/$1/$2"; }
kcapi homelab 'clients?clientId=openbao' | jq -r '.[].clientId'
kcapi homelab-dev 'clients?clientId=iotsupport-admin' | jq -r '.[].clientId'
```

**Reading:** `openbao`, then `iotsupport-admin`. `401` first means that Keycloak refuses the login:
the stored secret isn't the client's. `403` means that the client lacks the role `manage-clients` of
`realm-management`.

**2. OpenBao's OIDC client secret** (W4). The `openbao` role takes the secret of OpenBao's OIDC
login from `rotator/oidc-auth-client#client_secret`. While the leaf doesn't hold it,
`site-openbao.yml` skips OIDC and leaves OpenBao's config as it is. Copy the secret Keycloak holds
for the client `openbao` into the leaf, with `kcapi` as step 1 defines it, in the same block:

```sh
id=$(kcapi homelab 'clients?clientId=openbao' | jq -r '.[0].id // empty'); echo "client ${id:-not found}"
v=$(kcapi homelab "clients/$id/client-secret" | jq -r '.value // empty')
[ -n "$v" ] && printf %s "$v" | bao kv put -mount=kv rotator/oidc-auth-client client_secret=-; unset v
```

**Reading:** the client's id, then `version 1`. No version: nothing was written, so read the error
above it.

The converge then writes OpenBao's OIDC config from the leaf. The check first, then the run, each in
the background:

```sh
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml --check
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
```

**Reading.**

- `failed=0` in both, and neither prints `holds no client_secret`.
- No change is reported but `Refresh apt cache`, on each node whose cache is over an hour old. It
  installs nothing. A change of the `rotator` policy too is right when section 1's converge
  ran before the policy had its grant on `auth/oidc/config`. The check names it under `Report the
  policy writes a real run would perform (check mode)`, the run under
  `Write consumer policies (only when text differs)`. A change of anything else: stop.
- The run's `Write the OIDC config (Keycloak realm)` reads `ok`. A write that changes only the
  secret reports no change.

**Settles:** slice 047's V05, the converge wrote OpenBao's OIDC config from the leaf.

The leaf isn't stamped: it carries an existing secret over, and its first rotation replaces it. Its
entry comes with [the annotations of the new
leaves](secret-rotator-go-live.md#the-annotations-of-the-new-leaves).

### Plan and check

**Seen on 2027-01-01:** all eleven plans read as below.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/{argocd,kerstdiner}/prd/oidc eso/dev/electronics-inventory/dev/oidc eso/prd/argocd-hooks/keycloak/homelab \
    jenkins/{iotsupport,intercom,recipe-import}-pipeline-oidc jenkins/keycloak-iotsupport-admin \
    rotator/keycloak-client/{homelab,homelab-dev} rotator/oidc-auth-client; do
  secret-rotator plan $l | awk '/^[^ ]/ {print} /^  [^ ]/ {p = /keycloak-client plan of|: blocked: |in flight: |cannot be read/} p && !/^      [A-Z]/'; done
EOF
```

**Reading:** each plan is `keycloak.regenerate`, `kv.write`, what follows here, and `kv.stamp`.

- `argocd/prd/oidc`: `argocd-prd/argocd-oidc`, then `argocd-prd/deployment/argocd-prd-server`.
- `kerstdiner/prd/oidc`: `kerstdiner-prd/kerstdiner-oidc`, then
  `kerstdiner-prd/deployment/kerstdiner`.
- `argocd-hooks/keycloak/homelab`: `argocd-hooks/argocd-hook-credentials`, and no rollout.
- `jenkins/keycloak-iotsupport-admin`: a `kv.copy` to `iotsupport-keycloak-admin-client-secret` in
  the dev and in the prd catalog, the `eso.sync` of `kubecoder-secret-catalog` in both namespaces,
  then the `k8s.rollout` of both stages' `kubecoder-controller`.
- `rotator/oidc-auth-client`: `keycloak.openbao_oidc_config`,
  `put the new client secret into OpenBao's auth/oidc/config`. Until [the annotations of the new
  leaves](secret-rotator-go-live.md#the-annotations-of-the-new-leaves) it has no plan and reads
  `client_secret: blocked: rotation_client_secret: missing`.
- The others: nothing. A pipeline reads its secret at build time. `electronics-inventory/dev` is a
  KV write, which the dev cluster takes when it next boots. Its Keycloak, `keycloak-dev`, runs on
  prd.

**Settles:** this kind's part of slice 047's V18, each wave-1 leaf's plan read against the live
store. It closes with the last of `keycloak-client`, `cnpg-role`, `jenkins-token`,
`jenkins-job-token` and `grafana-admin`.

### Before the commit

Two premises of the kind were only ever tested against a fake Keycloak and a fake OpenBao. If one is
wrong, the first rotation of `rotator/oidc-auth-client` fails after the regenerate, and OpenBao's
OIDC login is down until somebody mends it. So both are tried first, on the day of the commit.

**1. OpenBao's config has only fields that its write takes back.** The step reads the whole config,
adds the new secret, and writes it. Compare the live config with the one the kind's tests assume.
Neither side holds a secret: OpenBao 2.5.4 never gives `oidc_client_secret` back, checked in its
source and on the live answer.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao read -format=json auth/oidc/config </dev/null | jq .data | python3 -c '
import ast, json, sys
tree = ast.parse(open("/work/SecretRotator/tests/fake_openbao.py").read())
known = next(ast.literal_eval(n.value) for n in tree.body
             if isinstance(n, ast.Assign) and n.targets[0].id == "OIDC_DEFAULTS")
live = json.load(sys.stdin)
print("only live:", *sorted(live.keys() - known.keys()))
print("only in the tests:", *sorted(known.keys() - live.keys()))
print("not at its default:", *sorted(k for k in live.keys() & known.keys() if live[k] != known[k]))'
```

**Reading,** as on 2026-12-31:

- `only live: override_allowed_server_names status`. By OpenBao 2.5.4's source, its write takes the
  first like any other field, and passes over the second, which it computes at each read. Another
  name here, or another OpenBao version: read `builtin/credential/jwt/path_config.go` of that
  version before you go on.
- `only in the tests:` with nothing after it.
- `not at its default: default_role oidc_client_id oidc_discovery_url`, the three that the role
  writes.

**2. One rotation by hand, where little hangs on it.** `rotator/keycloak-client/homelab-dev` is read
by nothing but the rotator. Its plan shows that such a client may look up, regenerate and read back
a secret, and that its login outlives the regenerate of its own secret.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart rotator/keycloak-client/homelab-dev; rwait 120; rsee
```

Answer `y` to `Start it?` with `rsend`, then `rwait`.

**Reading:** `✓ regenerate the secret of the leaf's client in Keycloak realm homelab-dev · client
secret-rotator: regenerated; the re-read holds the new secret`, then `Done: client_secret of
rotator/keycloak-client/homelab-dev rotated.` `rend` closes the session. Run step 1 of Prepare once
more: the new secret logs in. Anything else: the kind doesn't go on. The regenerate has no undo, so
the plan stays stopped until a Retry works, and until then the kind can't reach `homelab-dev`. No
app notices.

### First night

- Every key at 14 days is due at once. They are nine, and the cap is 10, so the first pass takes one
  night. One other plan that is due that night still fits, and the rest wait for the next. The kind's
  own two logins are stamped, so they aren't among the nine.
- Argo CD's server and KerstDiner restart, and nobody can sign in to them from the regenerate until
  then. OpenBao's OIDC login fails until `keycloak.openbao_oidc_config`.
- A hook of Argo CD that runs between the regenerate and the sync of `argocd-hook-credentials` fails
  its Keycloak login, and Argo CD tries it again.
- A pipeline that has read its old secret and not used it yet fails its login. Run it again.
- `jenkins/keycloak-iotsupport-admin` restarts the KubeCoder controllers of both stages. Of the
  environments, only those that hold this client's secret restart, on 2026-12-31 no running one.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── keycloak-client plan of/} p'
bao read -format=json auth/oidc/config </dev/null | jq -r '.data | .status, .oidc_client_id, .default_role'
```

**Reading:** each plan ends in `rotated`. `rotator/oidc-auth-client`'s has the line `✓ put the new
client secret into OpenBao's auth/oidc/config · oidc_client_secret written; its 15 other fields
kept`, the number being all fields of the live config above. Then `valid`, `openbao` and
`openbao-admin`.

**The operator's:** one OIDC login on https://secrets/ui/, since only a person in Keycloak's admin
group can make it. They report that it worked. It is the only proof that OpenBao holds the new
secret.

**Settles:** this kind's part of slice 047's V19, its first rotation succeeded and its consumers
came back. It closes with the first night of the last of the same five kinds. Its second sentence,
on the revoking of the old Jenkins tokens, isn't waited on: the slice's close-out, D1, made that a
step by hand.

### When it fails

- Before the regenerate, or when Keycloak refuses it: nothing changed, and the leaf is due again.
- After it: no rollback. The new secret is staged, and once `kv.write` has run it is in the leaf.
  Mend the cause, then take the plan up with `rstart <leaf>` and `r`. It regenerates nothing a
  second time.
- At `keycloak.openbao_oidc_config`: OpenBao's OIDC login stays down, and the AppRole login that
  `scripts/bao-login.sh` uses isn't touched. If a Retry doesn't mend it, `site-openbao.yml` writes
  the config from the leaf, which holds the new secret by then. A Retry after it finishes the plan.

## `cnpg-role`

The passwords of the two Postgres roles that CloudNativePG manages, `pgadmin_admin` and
`terraform_admin`, one leaf each on prd and on dev. Every 14 days the tool writes a new password,
has CNPG apply it, logs in with it, and restarts pgAdmin. Slice 047.

**Ends:** the role's old password, once CNPG has applied the new one.

**Both roles stay under `pending-reconciliation`, on purpose:** the operator ruled on 2027-01-01 to
leave them (slice 064). The chart declares no memberships for them, so CNPG wants to revoke all they
have, and those are in use:

- `terraform_admin` is a member of each app's role. PostgreSQL makes it one when Terraform creates
  the role, and Terraform changes the role's password through it.
- `pgadmin_admin` is a member of each database's role, by a grant of the app's Terraform. pgAdmin and
  the nightly dump reach every database through it.

PostgreSQL refuses the first revoke for `terraform_admin`, which ends the whole transaction, and only
warns at those for `pgadmin_admin`, whose grants aren't CNPG's. So nothing changes, and CNPG tries
again from time to time. Each try leaves these lines in the log of the primary's pod, the last one
once per database. None of them asks for anything:

```
"sqlQuery":"REVOKE \"<role>\" FROM \"terraform_admin\"", … "error":"ERROR: dependent privileges exist (SQLSTATE 2BP01)"
"error_severity":"ERROR", … "message":"dependent privileges exist"
"error_severity":"WARNING", … "message":"role \"pgadmin_admin\" has not been granted membership in role \"<role>\" by role \"postgres\""
```

No password waits for it, by CNPG's source: a role gets one action at a time, and a password that
needs updating comes before the memberships (v1.30.1,
`internal/management/controller/roles/roles.go`, `evaluateNextRoleActions`). That is read and not yet
seen: this kind's first night shows it.

### Plan and check

**Seen on 2027-01-01:** the status of the two roles and all four plans read as below.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n postgres-pas-prd get cluster postgres -o json | jq '.status.managedRolesStatus | {byStatus: (.byStatus | del(."not-managed")), cannotReconcile}'
iacsh <<'EOF'
for l in eso/{prd,dev}/postgres-pas/{pgadmin-admin,terraform-admin}; do
  secret-rotator plan $l | awk '/^[^ ]/ {print} /^  [^ ]/ {p = /cnpg-role plan of|: blocked: |in flight: |cannot be read/} p && !/^      [A-Z]/'; done
EOF
```

**Reading.**

- Both roles under `pending-reconciliation`, as they stay, and in `cannotReconcile` only
  `terraform_admin`, with `could not perform UPDATE_MEMBERSHIPS on role terraform_admin: `. Another
  error there, or one for `pgadmin_admin`: stop and read it.
- On prd: silent `random.generate`, `kv.write`, two syncs, `cnpg.reconcile`, `cnpg.login`, and
  `kv.stamp`.
  - `pgadmin-admin`: `pgadmin-prd/postgres-pgadmin-admin`,
    `postgres-pas-prd/postgres-pgadmin-admin`, and after the login the `k8s.rollout` of
    `pgadmin-prd/deployment/pgadmin`.
  - `terraform-admin`: `argocd-hooks/argocd-hook-credentials`,
    `postgres-pas-prd/postgres-terraform-admin`, and no rollout.
- On dev: silent `random.generate`, `kv.write` and `kv.stamp` alone. The dev cluster takes the
  passwords when it next boots.

**Settles:** this kind's part of slice 047's V18.

### First night

It rotates all four leaves and restarts pgAdmin. KubeCoder's controller isn't touched.

CNPG applies a role's password only when its Cluster object changes, which `cnpg.reconcile` brings
about with an annotation. That the memberships don't hold a password back is so far only read in its
source, so this night is the proof:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── cnpg-role plan of/} p'
```

**Reading:** on each prd plan `✓ have CNPG apply the password of role <role> · CNPG Cluster
postgres-pas-prd/postgres applied it`, then `✓ log in to Postgres as <role> with the new password`,
and `rotated`.

The plan doesn't try the old password. This does, from the version of the leaf before the night's:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'from secret_rotator.kinds.cnpg_role import HOST, PORT
from secret_rotator.kinds.cnpg_role.postgres import PostgresError, login
for role, leaf in (("pgadmin_admin", "pgadmin-admin"), ("terraform_admin", "terraform-admin")):
    new = bao.read(f"eso/prd/postgres-pas/{leaf}")
    old = bao.read(f"eso/prd/postgres-pas/{leaf}", version=new.number - 1)
    for which, held in (("new", new), ("old", old)):
        try:
            login(HOST, PORT, role, held.data["password"])
            print(role, which, "logs in")
        except PostgresError as e:
            print(role, which, "refused:", e)'
```

**Reading:** for each role `new logs in`, then `old refused: …`, which ends in `password
authentication failed for user "<role>"`. `old logs in`: stop, and put it to the operator.

**Settles:** this kind's part of slice 047's V19.

### When it fails

`cnpg.reconcile` waits at most 5 minutes. A wait that fails names the version of the Secret that is
applied, and what CNPG reports: the role's `byStatus` and its `cannotReconcile`. Both roles always
stand under `pending-reconciliation`, and `terraform_admin` under `cannotReconcile` for its
memberships, so neither shows that the memberships are the cause: read the log of the primary's pod
for the role first. The rollback puts the old password back in the leaf and has CNPG apply that one.
If the memberships do hold passwords back, that fails too, and changes nothing: Postgres never took
the new one. CNPG then doesn't do what its source was read to do. The kind comes out of
`kinds_enabled` by [a switch commit](secret-rotator-go-live.md#a-switch-commit), and it goes to the
operator: leaving the memberships is their ruling.

## `jenkins-token`

The API tokens of Jenkins' admin account, one per consumer: infra-statistics, jenkins-mcp,
jenkins-notifications-bridge, KubeCoder's catalog and VersionPoller every 14 days, the rotator's own
`rotator/jenkins` yearly. A rotation mints a token named `<leaf>#<key>`, writes it, restarts its
reader, logs in with it, and revokes the older tokens of that name. Slice 047.

**Ends:** the token a rotation before it minted. The first rotation ends none: a token made by hand
has another name, and stays until [the post-go-live
runbook](secret-rotator-post-go-live.md#3--the-hand-made-jenkins-tokens) revokes it, which also
deletes `shared/jenkins/admin-password`.

### Prepare

jenkins-mcp's part is [W1 of the
go-live](secret-rotator-go-live.md#w1--jenkins-mcps-header-becomes-a-template). Before its merge,
jenkins-mcp would go on sending its old token after the first rotation.

**infra-statistics' own token leaf** (W2). **Done on 2027-01-01:** the leaf is at version 1, the merge is
HomelabAppsDeploy `df0ddaf`, and its branch is gone from GitHub. infra-statistics reads the leaf, and
Jenkins takes the token as `admin`. None of the blocks below is run again.

infra-statistics called Jenkins with `shared/jenkins/admin-password#password`, which is no password but
the API token "OpenBao". Slice 047's change, on HomelabAppsDeploy's branch
`secret-rotator-infra-statistics`, has it read `eso/prd/infra-statistics/prd/jenkins#token` instead. The
rotator creates no leaf outside `rotator/`, so create it, with the same token:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
v=$(bao kv get -mount=kv -field=password shared/jenkins/admin-password </dev/null)
[ -n "$v" ] && printf %s "$v" | bao kv put -mount=kv eso/prd/infra-statistics/prd/jenkins token=-; unset v
```

**Reading:** `version 1`. No version: the source could not be read, and nothing was written.

The merge waits for the leaf: on `main` before it, the change breaks infra-statistics. Merge the
branch, don't pick its commits, and don't push yet:

```sh
cd /work/HomelabAppsDeploy && git fetch -q && git switch -q main && git pull -q --ff-only \
  && git merge --no-ff origin/secret-rotator-infra-statistics -m "Merge secret-rotator-infra-statistics: infra-statistics reads a Jenkins token leaf of its own" \
  && kc project test infra-statistics && git diff --stat HEAD^1 HEAD
```

**What the merge changes.** The branch was 278 commits behind `main`. So render infra-statistics as Argo
CD does, from `main` and from the merge, and compare the two. `HEAD` is still the merge here:

```sh
cd /work/HomelabAppsDeploy && d=$(mktemp -d /work/scratch/render.XXXXXX)
render() ( # <commit> <name>
  mkdir "$d/$2" && git archive "$1" infra-statistics | tar -x -C "$d/$2" && cd "$d/$2/infra-statistics" \
    && cexec aac-tools chart-deps >/dev/null \
    && cexec iac helm template infra-statistics-prd chart --namespace infra-statistics-prd --values config/prd/values.yaml \
      --set hook.repo=https://github.com/pvginkel/HomelabAppsDeploy.git,hook.revision=0123456789abcdef0123456789abcdef01234567,hook.stage=prd,hook.namespace=infra-statistics-prd,hook.path=infra-statistics \
      > "$d/$2.yaml"
)
if render HEAD^1 main && render HEAD merge; then
  (cd "$d" && grep -c '^kind:' main.yaml merge.yaml; diff -U4 --label main --label merge main.yaml merge.yaml)
else echo 'FAILED: nothing compared'; fi
rm -rf "$d"
```

**Reading:**

- The merge changes four files: `.kubecoder/project.yaml`, and of `infra-statistics/` its Deployment's
  template, `config/prd/values.yaml` and the new `tests/render-chart.py`.
- As many objects in both renders, 11. Two differences: the ExternalSecret `infra-statistics-secrets` has
  `jenkins-token`, from `eso/prd/infra-statistics/prd/jenkins#token`, in place of
  `jenkins-admin-password`, and the Deployment's `JENKINS_TOKEN` reads that key.
- Any other difference is something that `main` gained and the merge takes back. Don't push until it is
  explained.

HomelabAppsDeploy's `README.md` names the branch as one that waits: take that paragraph out, in a commit
of its own. Then `git push origin main`. Wait for `infra-statistics-prd` as [§ How an agent runs a
step](secret-rotator-go-live.md#how-an-agent-runs-a-step) has it for an old branch, and follow
`AaC/HomelabAppsDeploy`, which the push starts, with `track_build.py --hash`. Once the merge is live,
delete the branch on GitHub. The new pod starts once external-secrets has written the token. Then:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n argocd-prd get application infra-statistics-prd -o jsonpath='{.status.sync.revision} {.status.sync.status} {.status.health.status}{"\n"}'
k -n infra-statistics-prd rollout status deployment/infra-statistics --timeout=5m
k -n infra-statistics-prd get externalsecret infra-statistics-secrets -o jsonpath='{.spec.data[*].remoteRef.key} {.status.conditions[?(@.type=="Ready")].reason}{"\n"}'
k -n infra-statistics-prd get secret infra-statistics-secrets -o json | jq -r '.data["jenkins-token"] | @base64d | "user = \"admin:\(.)\""' \
  | curl -sS -K - https://jenkins.webathome.org/whoAmI/api/json | jq -r '.name, .authenticated'
```

**Reading.**

- The pushed commit or a later one, and `Synced Healthy`. Then `successfully rolled out`.
- `eso/prd/infra-statistics/prd/jenkins SecretSynced`.
- `admin` and `true`: Jenkins takes the token the pod reads. `anonymous`: revert the merge, so that
  infra-statistics reads the old leaf again, and read why.

**Settles:** slice 047's V09, infra-statistics reads a Jenkins token leaf of its own. Its last
sentence says that the first rotation revokes the old token. The slice's close-out, D1, made that a
step by hand, which V09 doesn't wait for. Say so in the rationale.

The leaf isn't stamped: it carries "OpenBao" over, and its first rotation replaces it. Its entry
comes with [the annotations of the new
leaves](secret-rotator-go-live.md#the-annotations-of-the-new-leaves).

### Plan and check

**Seen on 2027-01-01:** all six plans read as below.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/{infra-statistics/prd/jenkins,jenkins-mcp/prd/config,jenkins-notifications-bridge/prd/config,kubecoder/prd/catalog,version-poller/prd/jenkins} \
    rotator/jenkins; do
  secret-rotator plan $l | awk '/^[^ ]/ {print} /^  [^ ]/ {p = /jenkins-token plan of|: blocked: |in flight: |cannot be read/} p && !/^      [A-Z]/'; done
EOF
```

**Reading:** each plan is `jenkins_token.mint` of a token named `<leaf>#<key>`, `kv.write`, the
syncs and rollouts below, the silent `jenkins_token.login`, `jenkins_token.revoke` and `kv.stamp`.

- The revoke reads `revoke any other token named <leaf>#<key>`, and names no other token.
- infra-statistics: `infra-statistics-prd/infra-statistics-secrets`, then
  `infra-statistics-prd/deployment/infra-statistics`.
- jenkins-mcp: `intercom-prd/intercom-mcp-tokens` and `jenkins-prd/jenkins-mcp-secrets`, then
  `intercom-prd/deployment/intercom` and `jenkins-prd/deployment/jenkins-mcp`.
- jenkins-notifications-bridge: `jenkins-prd/jenkins-notifications-bridge-secrets`, then
  `jenkins-prd/deployment/jenkins-notifications-bridge`.
- The catalog's `jenkins-token`: `kubecoder-prd/kubecoder-secret-catalog`, then
  `kubecoder-prd/deployment/kubecoder-controller`.
- VersionPoller: `version-poller-prd/version-poller-jenkins`, and no rollout: its CronJob reads the
  token when it runs.
- `rotator/jenkins`: neither, `due <date>`, a year after its stamp. The others read
  `due: never rotated`.
- `token: blocked: (consumers): an orphan: …` on infra-statistics' leaf: the merge above isn't
  synced. `token: blocked: rotation_token: missing`: its entry comes with [the annotations of the new
  leaves](secret-rotator-go-live.md#the-annotations-of-the-new-leaves), so read this after them.

**Settles:** this kind's part of slice 047's V18.

### First night

It rotates the five leaves without a stamp. infra-statistics, intercom, jenkins-mcp and the
notifications bridge restart. So does production's KubeCoder controller, and with it every running
production environment, since each holds the catalog's Jenkins token.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── jenkins-token plan of/} p'
jcurl /whoAmI/api/json | jq -r '.name, .authenticated'
```

**Reading.**

- Five plans that end in `rotated`. Each revoke reads
  `nothing to revoke: no other token is named <leaf>#<key>`.
- `admin` and `true`: your environment's own token works.
- [Which environments restarted](#which-environments-restarted): all of them, for `jenkins-token`.

**Settles:** this kind's part of slice 047's V19.

### When it fails

Until the revoke every step has its undo: the old token is back in the leaf, and the new one is
revoked. A mint whose answer is lost leaves a token on the admin account's security page that nobody
holds. The next rotation of that leaf revokes it with the old ones.

## `jenkins-job-token`

One leaf, `eso/prd/iot/prd/architecture-pipeline`: the URL with which IoTSupport starts the Jenkins
job `AaC/IoTSupport`. Once a year the tool puts a new token in the URL, restarts IoTSupport, and
sets the same token on the job. Slice 047.

**Ends:** the job's old trigger token.

Jenkins gives the job's token encrypted, so the plan never reads it. It asks Jenkins with the token
itself, at the job's `/buildWithParameters`: `403` to a token that isn't the job's, `400`, not
parameterized, to the one that is. No build starts either way, as long as the job has no parameters.

### Plan and check

**Seen on 2027-01-01:** the plan and every answer read as below, and no build started. The kind still
doesn't go on: it waits for IoTSupport, as "Before the commit" below says.

It asks as the plan does, with the token of the leaf and with a wrong one, each in the request's
body. Nothing is created and no build starts:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
job=/job/AaC/job/IoTSupport
jcurl $job/config.xml | grep -oE '<authToken>.|ParametersDefinitionProperty' | sort -u
ask() { curl -gsS -K <(printf 'user = "%s:%s"\n' "$JENKINS_USER" "$JENKINS_TOKEN") --data-urlencode token@- \
  -o /dev/null -w "$1: %{http_code}\n" "$JENKINS_URL$job/buildWithParameters"; }
bao kv get -mount=kv -field=trigger_url eso/prd/iot/prd/architecture-pipeline </dev/null \
  | python3 -c 'import sys, urllib.parse as u; print(u.parse_qs(u.urlsplit(sys.stdin.read().strip()).query)["token"][0], end="")' | ask 'the token of the leaf'
printf wrong | ask 'a wrong token'
srviac 'secret-rotator plan eso/prd/iot/prd/architecture-pipeline'
```

**Reading.**

- `<authToken>{` alone: the job has a token, and no parameters. Without that line `Trigger builds
  remotely` is off. With `ParametersDefinitionProperty` the plan stops before it asks, and the
  question of this block has started a build.
- `the token of the leaf: 400` and `a wrong token: 403`: the job takes the token of the leaf, and
  Jenkins tells it from another. Seen on 2026-12-31 with Jenkins 2.568.3.
- `the token of the leaf: 403`: the job takes another one. Bring the two into line before the kind
  goes on.
- `a wrong token: 400`: Jenkins no longer refuses a wrong token, so the plan can't tell and stops.
- The plan: silent `jenkins_job_token.generate`, `kv.write`, the `eso.sync` of
  `iot-prd/iot-architecture-pipeline`, the `k8s.rollout` of `iot-prd/deployment/iotsupport`, then
  `jenkins_job_token.set` and `kv.stamp`.

**Settles:** this kind's part of slice 047's V18.

### Before the commit

**The kind waits for IoTSupport,** for the card in YouTrack's project `IS` on its architecture
trigger. That the job takes the token doesn't say that IoTSupport's own request gets through. On
2026-12-31 it didn't: it is a POST without a login, and Jenkins refuses that before it looks at the
token, `403 No valid crumb was included in the request`. The card says what else the mend takes, and
why it comes before a renewed token. While it is open, pass the kind over: the next one takes the
night.

It is mended once the card is `Done`, and a change of a device or a model in IoTSupport, made since,
has started the job:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl '/job/AaC/job/IoTSupport/api/json?tree=builds[number,timestamp,actions[causes[shortDescription]]]{0,20}' \
  | jq -r '.builds[] | "\(.number) \(.timestamp / 1000 | todate) \([.actions[].causes[]?.shortDescription] | join(", "))"' | grep -m 1 'remote host'
curl -gfsS -K <(printf 'user = "%s:%s"\n' "$ELASTIC_USER" "$ELASTIC_PASSWORD") -H 'Content-Type: application/json' \
  "$ELASTIC_URL/filebeat-*/_search" -d '{"size":10,"sort":[{"@timestamp":"desc"}],"_source":["@timestamp","message"],"query":{"bool":{
    "filter":[{"term":{"kubernetes.namespace":"iot-prd"}},{"match_phrase":{"message":"architecture pipeline"}}]}}}' \
  | jq -r '.hits.hits[]._source | .["@timestamp"] + " " + (.message | if test("token=") then "THE LINE HOLDS THE TOKEN" else . end)'
```

**Reading.**

- A build `Started by remote host <address>`, from after the mend. No line: no request of
  IoTSupport's has got through among the last 20 builds.
- The newest log line holds `Triggered architecture pipeline (host: …)`, and no line from after the
  mend reads `THE LINE HOLDS THE TOKEN`. No line at all: nothing in IoTSupport changed this week, so
  wait for the next change.

### First night

It rotates the one key and restarts IoTSupport. From that restart until `jenkins_job_token.set`, the
job doesn't take the new URL: a device or model that changes in between starts no architecture
build. The console's plan ends in `rotated`, with `✓ set the remote-trigger token of Jenkins job
AaC/IoTSupport from eso/prd/iot/prd/architecture-pipeline#trigger_url · set; the job takes it`.

**Settles:** this kind's part of slice 047's V19.

### When it fails

A rollback puts the old URL back, restarts IoTSupport, and sets the old token on the job again.
After a failed rollback the two can differ, and the job takes another token than IoTSupport sends: the
check above tells.

## `grafana-admin`

One leaf, `eso/prd/grafana/prd/admin`: the password of Grafana's admin. Once a year the tool writes
a new one and sets it in Grafana, logged in with the old one. Nothing restarts. Slice 047.

**Ends:** the admin's old password.

### Plan and check

**Seen on 2027-01-01:** the login and the plan read as below.

The kind logs in as the leaf's own `admin-user`, so nothing is created. Its plan stops before it
writes unless Grafana takes the leaf's password from a server admin:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao kv get -mount=kv -format=json eso/prd/grafana/prd/admin </dev/null \
  | jq -r '.data.data | "user = \"\(.["admin-user"]):\(.["admin-password"])\""' \
  | curl -sS -K - http://grafana.home/api/user | jq -r '.login, .isGrafanaAdmin'
srviac 'secret-rotator plan eso/prd/grafana/prd/admin'
```

**Reading.**

- The admin's login, then `true`, as on 2026-12-31.
- `null` twice: Grafana refuses the password. Grafana keeps the one it made its database with,
  whatever the leaf holds. Set Grafana's to the leaf's, then check again. `k` passes no input, so
  the command is written out:

  ```sh
  cd /work/Ansible && . scripts/rotator-agent.sh
  v=$(bao kv get -mount=kv -field=admin-password eso/prd/grafana/prd/admin </dev/null)
  [ -n "$v" ] && printf %s "$v" | cexec iac kubectl --kubeconfig "$HOME/.kube/config-prd-write" --context prd -n grafana-prd exec -i deploy/grafana -c grafana -- \
    grafana cli --homepath /usr/share/grafana --config /etc/grafana/grafana.ini admin reset-admin-password --password-from-stdin; unset v
  ```

- The plan: silent `grafana.login` and `random.generate`, `kv.write`, the `eso.sync` of
  `grafana-prd/grafana-admin`, `grafana.set_admin_password` and `kv.stamp`.

**Settles:** this kind's part of slice 047's V18.

### First night

It rotates the one key. The console's plan ends in `rotated`, with `✓ set Grafana's admin password
to the new one · set; Grafana takes a login with it`. Run the check once more: the login and `true`.

**Settles:** this kind's part of slice 047's V19.

### When it fails

The old password is set back in Grafana and in the leaf. A failure at `grafana.login` changed
nothing.

## `youtrack-token`

The permanent tokens of YouTrack: Fieldnotes', the one of youtrack-mcp and intercom, the backup's,
the Jenkins configuration job's and KubeCoder's catalog's every 14 days, the rotator's own two
yearly. Hub mints the successor for the owner of the token the leaf holds, with the same scope, as
the administrator whose token is in `rotator/youtrack-token/credentials`. Slice 049.

**Ends:** the token the leaf held, at its first rotation a hand-made one.

### Plan and check

**Seen on 2027-01-01:** all seven plans and the Hub check read as below, seven tokens with seven ids.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/fieldnotes/prd/youtrack-token eso/prd/youtrack/prd/{mcp,backup} jenkins/youtrack \
    eso/prd/kubecoder/prd/catalog rotator/youtrack rotator/youtrack-token/credentials; do
  secret-rotator plan $l | awk '/^[^ ]/ {print} /^  [^ ]/ {p = /youtrack-token plan of|: blocked: |in flight: |cannot be read/} p && !/^      [A-Z]/'; done
EOF
```

**Reading:** each plan is `youtrack_token.mint` of a token named `<leaf>#<key>`, `kv.write`, the
syncs and rollouts below, the silent `youtrack_token.prove`, `youtrack_token.revoke` and `kv.stamp`.

- `fieldnotes/prd/youtrack-token`: `fieldnotes-prd/fieldnotes-youtrack-token`, then
  `fieldnotes-prd/deployment/fieldnotes`.
- `youtrack/prd/mcp`'s `youtrack-api-key`: `intercom-prd/intercom-mcp-tokens` and
  `youtrack-mcp-prd/youtrack-mcp`, then `intercom-prd/deployment/intercom` and
  `youtrack-mcp-prd/deployment/youtrack-mcp`.
- `youtrack/prd/backup`: `youtrack-prd/youtrack-backup`, before the revoke, and no rollout.
- The catalog's `youtrack-api-key`: `kubecoder-prd/kubecoder-secret-catalog`, then
  `kubecoder-prd/deployment/kubecoder-controller`.
- `jenkins/youtrack`'s `admin-token`, `rotator/youtrack` and `rotator/youtrack-token/credentials`:
  neither.

**The Hub check,** from srviac. For each leaf: whose token it holds, asked with the token itself as
the kind does, the id its value carries, and the name Hub lists that id by. A token reads
`perm-<login>.<id>.<secret>`, the first two parts in base64. A leaf's plan finds its token by that
id, and stops before it mints when none of the owner's tokens has it:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'from secret_rotator.kinds.youtrack_token import hub
admin = hub.client(val("rotator/youtrack-token/credentials#token"), None)
for p in ["eso/prd/fieldnotes/prd/youtrack-token#token", "eso/prd/youtrack/prd/mcp#youtrack-api-key",
          "eso/prd/youtrack/prd/backup#token", "jenkins/youtrack#admin-token",
          "eso/prd/kubecoder/prd/catalog#youtrack-api-key", "rotator/youtrack#token",
          "rotator/youtrack-token/credentials#token"]:
    owner, carried = hub.owner(val(p), None), hub.carried(val(p))
    if carried is None:
        print(f"{p}: {owner.login}: not of the form perm-<login>.<id>.<secret>")
        continue
    named = [t.name for t in hub.tokens(admin, owner.id) if t.id == carried[1]]
    print(f"{p}: {owner.login}, carrying {carried[0]}, token {carried[1]}, named {named}")'
```

**Reading.**

- Seven lines, `<leaf>#<key>: <owner>, carrying <owner>, token <id>, named ['<name>']`, as on
  2026-12-31. A line with `named []`, another login carried, or `not of the form`, is a leaf whose
  plan would stop before it mints: stop and read it.
- No two lines name the same token id. Two leaves holding one token: the first one's
  plan would revoke the token the other's consumers still use. Stop, and give one of them its own,
  as [the pre-go-live
  runbook](secret-rotator-pre-go-live.md#2-a-token-of-its-own-for-each-secret-that-shares-one) does.
- The last line is the counterpart's, with the admin account's login. A line with another owner is a
  leaf whose first plan proves that Hub mints a token for another user.
- A traceback from `/hub/api/rest/users/<id>/permanenttokens` means Hub refuses the counterpart: its
  scope is not YouTrack Administration. One from `/hub/api/rest/users/me` means YouTrack and Hub
  both refuse that leaf's token.

**Settles:** this kind's part of slice 049's V22, each wave-2 leaf's plan read against the live
store, and every endpoint answering from srviac. It closes with the last of `youtrack-token`,
`github-webhook-secret`, `home-assistant-token`, `google-sa-key`, `elastic-user`, `kubecoder-client`
and `k8s-sa-token`.

### First night

It rotates the five keys without a stamp. The rotator's own two fall due a year after theirs.
Fieldnotes, intercom, youtrack-mcp and production's KubeCoder controller restart. No running
environment held `youtrack-api-key` on 2026-12-31, so none restarts for it.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── youtrack-token plan of/} p'
```

**Reading:** five plans that end in `rotated`. Each has `✓ mint a new YouTrack permanent token named
<leaf>#<key> · token <id> of <login>, with the scope of token <id>`, a token that Hub minted and
returned, and `✓ revoke the token the leaf held · revoked token <id> of <login>`. A call of the MCP
server `youtrack` answers. YouTrack can take a revoked token for up to 15 seconds more, so a check
that the old one is refused waits that long first.

A `<login>` that isn't the admin account's is a token minted for another user. When no leaf of the
five has such an owner in the Hub check, only `rotator/youtrack` does, Jeeves's. Then run that plan
by hand, once, after the first clean night: `rstart rotator/youtrack`, and `y`. The card's
client takes the new token at the plan's `kv.write`.

**Settles:**

- slice 049's V04: Hub minted a permanent token for another user's account and returned it;
- this kind's part of slice 049's V23, each wave-2 kind's first rotation succeeded and its consumers
  came back, with V04's proof. It closes with the last of the seven kinds.

### When it fails

- A mint that Hub refuses, or whose answer carries no token, fails the plan before its `kv.write`,
  and the run rolls it back.
- A mint that fails with a transport error may have left a token named `<leaf>#<key>` that no leaf
  holds. Look on the owner's Account Security page for one created that night, and revoke it. No later
  plan does: each finds the leaf's token by its id.
- After the revoke nothing is rolled back: the old token is gone, and the leaf holds the new one.

## `github-webhook-secret`

One leaf, `eso/prd/fieldnotes/prd/github-webhook-secret`: the secret with which GitHub signs what it
sends to Fieldnotes, for hook 682399688 of `pvginkel/Fieldnotes`. Every 14 days the tool writes a
new one, restarts Fieldnotes, its API and its webhook relay in one pod, sets it on the hook, and has
GitHub send again what failed in between. Slice 049.

**Ends:** the hook's old secret.

### Plan and check

**Seen on 2027-01-01:** the plan reads as below, and the hook's newest five deliveries were each
answered with `200`.

This kind reaches GitHub last, after Fieldnotes has restarted. With a bad token the plan would fail
with Fieldnotes on a secret the hook doesn't sign with, until the rollback. The check finds that
before:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan eso/prd/fieldnotes/prd/github-webhook-secret'
check 'from secret_rotator.github import GitHub
github = GitHub()
github.authenticate(val("rotator/github#token"))
print(github.hook_config("pvginkel/Fieldnotes", 682399688)["url"])
for d in github.deliveries("pvginkel/Fieldnotes", 682399688)[:5]:
    print(d["delivered_at"], d["event"], d["status_code"], "redelivery" if d["redelivery"] else "")'
```

**Reading.**

- The plan: silent `random.generate`, `kv.write`, the `eso.sync` of
  `fieldnotes-prd/fieldnotes-github-webhook-secret`, the `k8s.rollout` of
  `fieldnotes-prd/deployment/fieldnotes`, then `github.webhook` on `pvginkel/Fieldnotes/682399688`,
  and `kv.stamp`.
- `https://fieldnotes-hooks.webathome.org/api/webhook`, then up to five of the hook's newest
  deliveries.
- `HTTP 403` or `404`: the token doesn't reach the hook or its deliveries. Check its repositories
  and its Webhooks permission.

**Settles:** this kind's part of slice 049's V22.

### Before the commit

At most three days before the first night, ping the hook. GitHub signs the ping with the hook's
secret of that moment, and sends deliveries of the last three days again when asked. The ping also
proves that the token may write. `ghapi` calls GitHub with the token:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
ghapi() { bao kv get -mount=kv -field=token rotator/github </dev/null | sed 's/^/Authorization: Bearer /' \
  | curl -sS -H @- -H 'Accept: application/vnd.github+json' "$@"; }
hook=https://api.github.com/repos/pvginkel/Fieldnotes/hooks/682399688
ghapi -X POST $hook/pings; sleep 10
ghapi "$hook/deliveries?per_page=5" | jq -r '.[] | "\(.id) \(.guid) \(.delivered_at) \(.event) redelivery=\(.redelivery) \(.status_code)"'
```

**Reading:** the newest line is a `ping`, `redelivery=false`, `200`. Note its id for the morning
after. A list without it is read again after some seconds. A JSON `message` from the `POST` means
that the token lacks write on Webhooks.

### First night

It rotates the one key and restarts Fieldnotes. Its last line reads `✓ set the secret of GitHub hook
pvginkel/Fieldnotes/682399688 from eso/prd/fieldnotes/prd/github-webhook-secret#secret · secret set;
ping answered HTTP 200; no failed delivery to redeliver`. A push that GitHub delivered between the
restart and the change makes it end `redelivered <n>: <guid>, …` instead.

**The proof.** Have GitHub send the ping from before the rotation again, and read how Fieldnotes
answers it:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── github-webhook-secret plan of/} p'
ghapi() { bao kv get -mount=kv -field=token rotator/github </dev/null | sed 's/^/Authorization: Bearer /' \
  | curl -sS -H @- -H 'Accept: application/vnd.github+json' "$@"; }
hook=https://api.github.com/repos/pvginkel/Fieldnotes/hooks/682399688
ghapi -X POST $hook/deliveries/<ping id>/attempts; sleep 10
ghapi "$hook/deliveries?per_page=5" | jq -r '.[] | "\(.id) \(.guid) \(.delivered_at) \(.event) redelivery=\(.redelivery) \(.status_code)"'
```

**Reading:** the newest line is the ping's guid with `redelivery=true`, and one of:

- `200`: GitHub signs a redelivery with the hook's current secret, so what the step sends again
  reaches Fieldnotes.
- `401`: GitHub sends the original signature. A push it delivered between Fieldnotes' restart and
  the hook's change then stays undelivered, a gap of seconds that is accepted.

The step doesn't judge what it sent again. Each guid that its line names reads the same way in the
hook's Recent Deliveries, https://github.com/pvginkel/Fieldnotes/settings/hooks/682399688: `200` or
`401`.

**Settles:** this kind's part of slice 049's V23, a redelivery is accepted under the hook's new
secret, or the gap of seconds stands. Write down which.

### When it fails

A plan that stopped before it reached the hook never changed it. Its rollback puts the old secret
back in the leaf and restarts Fieldnotes. What GitHub sent in between is in Recent Deliveries as
failed: redeliver it from there.

A plan that stopped at the hook has the old secret set on the hook too, and its rollback has GitHub
send again what failed. With a token that GitHub refuses, the rollback stops there as well: `It
stays stopped part-way`. The leaf and Fieldnotes are on the old secret by then. Have the token
mended ([section 5](secret-rotator-go-live.md#5--the-other-hand-made-tokens)), then `rstart
eso/prd/fieldnotes/prd/github-webhook-secret`, and `r` continues the rollback.

## `home-assistant-token`

Home Assistant's long-lived tokens, homeassistant-mcp's and the one of the Jenkins job
`AaC/Home Assistant Fleet`. Every 14 days the token the leaf holds mints its own successor, which
expires in 90 days, and the successor deletes it. Slice 049.

**Ends:** the token the leaf held, at its first rotation a hand-made one.

### Plan and check

**Seen on 2027-01-01:** both plans read as below, and the two leaves hold two different tokens.

Each leaf's token logs in at `wss://homeassistant.webathome.org/api/websocket`, as the plan's mint
does, and names the token it is:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/homeassistant-mcp/prd/homeassistant jenkins/home-automation-fleet; do secret-rotator plan $l | grep -v '^      [A-Z]'; done
EOF
check 'from secret_rotator.kinds.home_assistant_token import homeassistant
for p in ["eso/prd/homeassistant-mcp/prd/homeassistant#token", "jenkins/home-automation-fleet#ha_token"]:
    with homeassistant.connect(val(p)) as session:
        print(p, [f"{t.name} ({t.type})" for t in session.tokens() if t.current])'
```

**Reading.**

- Each plan: `home_assistant_token.mint` of a token `that expires in 90 days`, `kv.write`, the
  silent `home_assistant_token.prove`, `home_assistant_token.delete`, `kv.stamp`. After its
  `kv.write`, homeassistant-mcp's syncs `homeassistant-mcp-prd/homeassistant-mcp-token` and rolls
  out `homeassistant-mcp-prd/deployment/homeassistant-mcp`. The Jenkins leaf's does neither: the job
  reads it when it runs.
- Two lines, each a leaf and its token, `[<name> (long_lived_access_token)]`.
- Two different names. One token for both leaves: the first one's plan would delete the token that
  the other's consumer still uses. Stop, and give one of them its own, as [the pre-go-live
  runbook](secret-rotator-pre-go-live.md#2-a-token-of-its-own-for-each-secret-that-shares-one) does.
- `login refused` names a leaf whose token Home Assistant refuses. A transport error is srviac's
  reach of the websocket, or its TLS.

**Settles:** this kind's part of slice 049's V22.

### First night

It rotates both keys. homeassistant-mcp restarts, and the Jenkins job takes the new token at its
next run.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── home-assistant-token plan of/} p'
```

**Reading:** two plans that end in `rotated`, each with `✓ mint a new Home Assistant long-lived
access token that expires in 90 days · <leaf>#<key> <UTC time>, which expires <date>`: a long-lived
token has minted its successor. That date is the key's `expires_at`. The check above now names the
two new tokens. A call of the MCP server `homeassistant` answers.

**Settles:** this kind's part of slice 049's V23, Home Assistant minted a successor with a
long-lived token.

### When it fails

Until the delete, the undo deletes the new token and the old one is back. After it nothing is rolled
back, and the leaf holds the new one.

## `google-sa-key`

The keys of two Google service accounts, calendar-support's and mydownloads'. Every 30 days the
account makes its own next key, and the successor deletes the one the leaf held. Slice 049.

**Ends:** the key the leaf held. A key that was made elsewhere on the account stays, as the
account's Keys tab in Google's console shows.

### Plan and check

**Seen on 2027-01-01:** both plans read as below. Each account has one key, the one its leaf holds.

Each account needs the Identity and Access Management (IAM) API in its project, and the role Service
Account Key Admin on itself, which gives it nothing on any other account. Both grants are in place
since 2026-12-31. Each leaf's key logs in to its account, and lists the account's keys:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/calendar-support/prd/google-service-account eso/prd/media/prd/mydownloads-firebase; do secret-rotator plan $l | grep -v '^      [A-Z]'; done
EOF
check 'from secret_rotator.kinds.google_sa_key import google
for p in ["eso/prd/calendar-support/prd/google-service-account#key_json",
          "eso/prd/media/prd/mydownloads-firebase#firebase-service-account.json"]:
    key = google.parse(val(p))
    ids = google.Google().login(key).key_ids()
    print(f"{p}: {key.email}, key {key.id}: {len(ids)} user-managed key(s), the leaf key listed: {key.id in ids}")'
```

**Reading.**

- Each plan: `google_sa_key.mint`, `kv.write`, one sync, one rollout, the silent
  `google_sa_key.prove`, `google_sa_key.delete`, `kv.stamp`. calendar-support's are
  `calendar-support-prd/calendar-support-sa-key` and
  `calendar-support-prd/deployment/calendar-support`, mydownloads' are
  `media-prd/media-mydownloads-firebase` and `media-prd/deployment/mydownloads`.
- Two lines, two accounts, each ending `True`.
- Each account with fewer than 10 keys. Google holds at most 10, and a plan makes the new key before
  it deletes the old one.
- An error on `POST /token`: Google refuses the leaf's key.
- `HTTP 403` on the list, `GET /v1/projects/-/serviceAccounts/…/keys`: the account lacks its grant,
  or its project the IAM API. See below.

**The operator's,** only on that `403`: the grant, since it needs the login of the projects' owner.
An agent reads the two accounts for them and passes them on in the chat, not in a file of a
repository:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao kv get -mount=kv -field=key_json eso/prd/calendar-support/prd/google-service-account </dev/null | jq -r .client_email
bao kv get -mount=kv -field=firebase-service-account.json eso/prd/media/prd/mydownloads-firebase </dev/null | jq -r .client_email
```

They run this in Google's Cloud Shell, https://shell.cloud.google.com. An account's project is what
stands between its `@` and the first dot:

```sh
for m in <the first account> <the second account>; do p=${m#*@}; p=${p%%.*}; gcloud services enable iam.googleapis.com --project="$p" && gcloud iam service-accounts add-iam-policy-binding "$m" --project="$p" --member="serviceAccount:$m" --role=roles/iam.serviceAccountKeyAdmin --condition=None; done
```

They report the line `Updated IAM policy for serviceAccount […]`, one for each of the two. The same
by hand is in Google's console: enable the API under APIs & Services, then IAM & Admin → Service
Accounts → the account → Permissions → Grant access, with the account's own address as principal.

**Settles:** this kind's part of slice 049's V22.

### First night

It rotates both keys. calendar-support and mydownloads restart.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── google-sa-key plan of/} p' | sed -E 's/ of [^ ]+@[^ ]+/ of <account>/'
```

**Reading:** two plans that end in `rotated`. `✓ create a new key of the service account · key <id>
of <account>` is the account keying itself under its grant. `✓ delete the key the leaf held` is
reached only once Google has taken the new key, for which the silent proof before it waits at most 5
minutes.

**Settles:** this kind's part of slice 049's V23, each Google account keyed itself.

### When it fails

- A refused create fails the plan before its `kv.write`: the grant, as above.
- A create whose answer is lost can leave a key that nobody holds, which Google keeps. The check's
  count shows one more. It counts towards the ten: delete it on the account's Keys tab.
- After the delete nothing is rolled back, and the leaf holds the new key.

## `elastic-user`

The passwords of five Elasticsearch users: the superuser `elastic` yearly, `reader`,
`kibana_system`, `filebeat_writer` and `iotsupport` every 14 days. The tool sets the password as the
superuser and restarts what reads it. Slice 049.

**Ends:** the user's old password.

### Plan and check

**Seen on 2027-01-01:** all five plans read as below, and each of the five users logs in.

Each user logs in at `http://elasticsearch.home` with its leaf's password, as the plan's first step
does:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/elasticsearch/prd/{elastic,filebeat-reader,kibana-system} eso/prd/{filebeat,iot}/prd/elastic-credentials; do secret-rotator plan $l | grep -v '^      [A-Z]'; done
EOF
check 'from secret_rotator.kinds.elastic_user import BASE
from secret_rotator.kinds.elastic_user.elasticsearch import Elasticsearch
es = Elasticsearch(BASE)
for leaf, user in [("elasticsearch/prd/elastic", "elastic"), ("elasticsearch/prd/filebeat-reader", "reader"),
                   ("elasticsearch/prd/kibana-system", "kibana_system"),
                   ("filebeat/prd/elastic-credentials", "filebeat_writer"),
                   ("iot/prd/elastic-credentials", "iotsupport")]:
    print(leaf, es.authenticate(user, val(f"eso/prd/{leaf}#password"))["username"])'
```

**Reading.**

- Each plan: the silent `elastic.login` and `random.generate`, `kv.write`, the syncs below, then
  `elastic.set_password`, then the rollout below, and `kv.stamp`.
  - `elasticsearch/prd/elastic`: `elasticsearch-prd/elasticsearch-elastic`, then
    `elasticsearch-prd/deployment/elasticsearch`.
  - `elasticsearch/prd/filebeat-reader`: a `kv.copy` to the prd catalog's `elastic-password`,
    `elasticsearch-prd/elasticsearch-reader` and `kubecoder-prd/kubecoder-secret-catalog`, then
    `kubecoder-prd/deployment/kubecoder-controller`.
  - `elasticsearch/prd/kibana-system`: `elasticsearch-prd/elasticsearch-kibana-system`, then
    `elasticsearch-prd/deployment/kibana`.
  - `filebeat/prd/elastic-credentials`: `elasticsearch-prd/elasticsearch-filebeat-writer` and
    `filebeat-prd/filebeat-es-credentials`, then `filebeat-prd/daemonset/filebeat`.
  - `iot/prd/elastic-credentials`: `elasticsearch-prd/elasticsearch-iotsupport` and
    `iot-prd/iot-elastic-credentials`, then `iot-prd/deployment/iotsupport`.
- Five lines from the check, each a leaf and its user: `elastic`, `reader`, `kibana_system`,
  `filebeat_writer`, `iotsupport`.
- `HTTP 401`: Elasticsearch refuses that leaf's password, and the plan would fail at its login. A
  transport error: srviac doesn't reach `elasticsearch.home`.

**Settles:** this kind's part of slice 049's V22.

### First night

It rotates all five.

- The superuser's plan restarts Elasticsearch, which has 10 minutes to come back. Kibana, the logs
  and every search wait for it.
- From each `elastic.set_password` until the restart after it, that user's consumer is refused:
  Kibana, filebeat's writes, IoTSupport's, and the environments' reads as `reader`. For the
  superuser it is Elasticsearch's own probes, so it turns unready until it restarts.
- `reader`'s plan restarts production's KubeCoder controller, and with it every running production
  environment, since each holds that password.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── elastic-user plan of/} p'
curl -gfsS -K <(printf 'user = "%s:%s"\n' "$ELASTIC_USER" "$ELASTIC_PASSWORD") -H 'Content-Type: application/json' \
  "$ELASTIC_URL/filebeat-*/_search" -d '{"size":1,"sort":[{"@timestamp":"desc"}],"_source":["@timestamp"]}' | jq -r '.hits.hits[0]._source["@timestamp"]'; date -u +%FT%TZ
```

**Reading.**

- Five plans that end in `rotated`, each with `✓ set the password of Elasticsearch user <user> to
  the new one · set; Elasticsearch takes a login with it`.
- The newest line of the logs is less than a minute old: filebeat writes, and your environment
  reads, both with new passwords.
- [Which environments restarted](#which-environments-restarted): all of them, for
  `elastic-password`.
- The check above still reads its five lines.

**Settles:** this kind's part of slice 049's V23.

### When it fails

The undo sets the old password back in Elasticsearch, logged in as the superuser, and puts it back
in the leaf. When Elasticsearch doesn't come back after the superuser's plan, HomelabAppsDeploy's
`elasticsearch/README.md` has the superuser's procedure by hand, in the plan's order.

## `kubecoder-client`

One leaf, `eso/prd/fieldnotes/prd/kubecoder-controller`: the credential with which Fieldnotes calls
KubeCoder. Once a year KubeCoder's controller mints a new one, asked with the old one. Production
Pilot's, `eso/prd/pilot/prd/kubecoder`, is of this kind too. The seed holds it at `never` for now,
so no night takes it. Slice 049.

**Ends:** Fieldnotes' old credential, at the mint. The mint has no undo.

**The operator is asked first,** before the commit. Once the mint has run, Abort is refused. If its
answer is lost, Fieldnotes has no credential that works until the rescue below.

### Plan and check

**Seen on 2027-01-01:** the plan reads as below, and the client as `minted`.

The leaf's own credential asks `https://kubecoder.home` for its list of clients, as the mint does
first:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan eso/prd/fieldnotes/prd/kubecoder-controller'
check 'from secret_rotator.kinds.kubecoder_client import BASE
from secret_rotator.kinds.kubecoder_client.kubecoder import KubeCoder
print(KubeCoder(BASE).clients(val("eso/prd/fieldnotes/prd/kubecoder-controller#token")).get("fieldnotes"))'
```

**Reading.**

- The plan: `kubecoder_client.mint` for client `fieldnotes`, `kv.write`, the `eso.sync` of
  `fieldnotes-prd/fieldnotes-kubecoder-controller`, the `k8s.rollout` of
  `fieldnotes-prd/deployment/fieldnotes`, the silent `kubecoder_client.prove`, `kv.stamp`.
- `minted`. `static`: the chart provisions the name, and the controller refuses to mint it. `None`:
  it has no client `fieldnotes`. `HTTP 401`: it refuses the leaf's credential. Each would stop the
  plan at its mint, before anything changes.

**Settles:** this kind's part of slice 049's V22.

### First night

It rotates the one key and restarts Fieldnotes. From the mint until Fieldnotes is back, about a
minute, its calls to KubeCoder fail. KubeCoder's controller doesn't restart.

**Reading:** the console's plan ends in `rotated`, with `✓ mint a new credential for KubeCoder
client fieldnotes · client fieldnotes: minted; the controller refuses the credential it held`. Run
the check again: `minted`, now asked with the new credential.

**Settles:** this kind's part of slice 049's V23.

### When it fails

- Before the mint, or when the controller refuses it: nothing changed.
- After it: no rollback, and the plan stays stopped. Mend the cause and retry. The new credential is
  staged.
- **The mint's answer was lost.** Fieldnotes' credential is ended, and nobody has the new one. A
  Retry fails with `KubeCoder's controller refuses the credential
  eso/prd/fieldnotes/prd/kubecoder-controller#token holds`. Mint `fieldnotes` once more, with the
  credential of the client `bot`, and write it to the leaf:

  ```sh
  cd /work/Ansible && . scripts/rotator-agent.sh
  v=$(bao kv get -mount=kv -field=token eso/prd/kubecoder/prd/client-token-bot </dev/null | sed 's/^/Authorization: Bearer /' \
    | curl -fsS -H @- -H 'Content-Type: application/json' --data '{"name":"fieldnotes"}' https://kubecoder.home/clients | jq -r '.credential // empty')
  [ -n "$v" ] && printf %s "$v" | bao kv patch -mount=kv eso/prd/fieldnotes/prd/kubecoder-controller token=-; unset v
  rstart eso/prd/fieldnotes/prd/kubecoder-controller; rwait 120
  ```

  **Reading:** the leaf's next version, then `ASKS: [r]etry, …`. Answer `r`. The plan mints again
  with the credential that is in the leaf now, and goes on to `Done: token of … rotated.` No
  version: run the block again, since each mint replaces the one before it.

## `k8s-sa-token`

The tokens of Kubernetes ServiceAccounts: the three kubeconfigs of KubeCoder's catalog, and the
rotator's own `iac/rotator-k8s-token`. Once a year the tool makes a new token Secret on each cluster
the key names, writes the key with only the token changed, and deletes the old Secret. Slice 049.

**Ends:** the old token, with its Secret. An environment that would miss the restart then has a
`kubectl` that is refused.

### Plan and check

**Seen on 2027-01-01:** the four plans read as below, and so does the check of the dev apiserver, at
20:48 UTC, `v1.36.2`. Its first try, 58 seconds after the boot, got `Connection refused`, from [the second
restart of dev's apiserver](#the-second-restart-of-devs-apiserver). The plans on dev wait that out by
themselves, so the kind waits for nothing on dev.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/kubecoder/prd/catalog iac/rotator-k8s-token; do
  secret-rotator plan $l | awk '/^[^ ]/ {print} /^  [^ ]/ {p = /k8s-sa-token plan of|: blocked: |in flight: |cannot be read/} p && !/^      [A-Z]/'; done
EOF
```

**Reading,** one plan per key:

- `kubeconfig`: `vm.start` (`start srvk8sdev if it is off`), `k8s.sa_token` on dev, then on prd,
  `kv.write`, the `kv.copy` to `eso/prd/kubecoder/dev/catalog#kubeconfig`, the `eso.sync` of
  `kubecoder-secret-catalog` in `kubecoder-prd` and in `kubecoder-dev`, the `k8s.rollout` of both
  stages' `deployment/kubecoder-controller`, the silent proofs, `k8s.sa_token.delete` on dev, then
  on prd, and `kv.stamp`.
- `kubeconfig-dev-write`: the same on dev alone. `kubeconfig-prd-write`: on prd alone, with no
  `vm.start`.
- `iac/rotator-k8s-token`: `k8s.sa_token` on prd, `kv.write`, the silent proof,
  `k8s.sa_token.delete` on prd, `kv.stamp`. It is due a year after its stamp.

**The dev apiserver,** with srvk8sdev up. It is VM 919 on `pve` and off by default
([`live-infra-access.md`](../live-infra-access.md)). [`approle`](#approle) and the Ceph kinds have a
check on it too: do them in one start. In the background:

```sh
ssh -o BatchMode=yes root@pve 'qm status 919; qm start 919'
timeout 900 bash -c 'until cexec iac kubectl --context dev --request-timeout=5s get nodes </dev/null 2>/dev/null; do sleep 10; done'
```

**Reading:** `status: stopped`, then dev's node, within the 15 minutes that a plan's `vm.start`
waits too. `already running`: somebody uses it, so leave it running at the end. Or the standing card
has it under `VMs left up`: then the rotator could not shut it down, and does so at the next night
that is no dry run. Shut it down and start it again, which makes it yours.

The plans reach dev at the address in `kubeconfig-dev-write`, over TLS checked against the CA it
names, with its token. The check does the same, asks dev who the token is, and whether it may
create, read and delete Secrets in `kube-system`:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'from secret_rotator.devcluster import connect
from secret_rotator.kubeconfig import access
p = "eso/prd/kubecoder/prd/catalog#kubeconfig-dev-write"
server, ca, token = access(val(p), "dev", p)
kube = connect(token, server, ca)
print(server, kube.call("GET", "/version")[1]["gitVersion"])
review = {"apiVersion": "authentication.k8s.io/v1", "kind": "SelfSubjectReview"}
print(kube.call("POST", "/apis/authentication.k8s.io/v1/selfsubjectreviews", review)[1]["status"]["userInfo"]["username"])
for verb in ("create", "get", "delete"):
    attrs = {"namespace": "kube-system", "verb": verb, "resource": "secrets"}
    review = {"apiVersion": "authorization.k8s.io/v1", "kind": "SelfSubjectAccessReview", "spec": {"resourceAttributes": attrs}}
    print(verb, "secrets in kube-system:", kube.call("POST", "/apis/authorization.k8s.io/v1/selfsubjectaccessreviews", review)[1]["status"]["allowed"])'
```

**Reading.**

- `https://10.1.3.3:16443` and dev's version, then `system:serviceaccount:kube-system:kubecoder-rw`,
  then `create`, `get` and `delete`, each `True`.
- `CERTIFICATE_VERIFY_FAILED`: Python refuses the apiserver's certificate under the kubeconfig's CA.
  The dev plans would then fail, not be skipped: stop. The words after it say why:
  - `CA cert does not include key usage extension`: Python's strict check, which MicroK8s's own CA
    doesn't pass. `connect`, in SecretRotator's `devcluster.py`, leaves that check out for dev alone.
  - `IP address mismatch`: the certificate must carry the IP `10.1.3.3`, as it did on 2027-01-01.
- `False` for a verb: dev's `edit` doesn't grant it, and the dev plans rest on that grant: stop.
- `Connection refused` in the first two minutes after the boot: [the second restart of dev's
  apiserver](#the-second-restart-of-devs-apiserver). Run the check again.
- Any other transport error while dev is up: srviac doesn't reach `10.1.3.3:16443`.

Then `ssh -o BatchMode=yes root@pve qm shutdown 919`, and `qm status 919` reads `status: stopped`
some minutes later.

**Settles:** this kind's part of slice 049's V22, the dev apiserver among its endpoints. Settled on
2027-01-01.

### First night

It takes the three kubeconfigs, which have no stamp. Each plan restarts the KubeCoder controllers of
both stages, and with them the running environments that hold that kubeconfig. Only an environment
with the capability `kubePrdWrite` holds `kubeconfig-prd-write`. Each comes back with the new token.
The old one is deleted once both controllers are up, which can be before an environment is back:
until then its `kubectl` may be refused.

- **`kubeconfig-prd-write`** is the proof on prd: the token controller fills a new Secret within the
  mint's minute, and prd takes a delete that names the Secret's uid.
- **`kubeconfig-dev-write` and `kubeconfig`** start srvk8sdev when it is off, and shut it down again
  when the plan ends. If dev doesn't answer within 15 minutes, the plan is skipped: nothing rotated,
  nothing rolled back, no Telegram line, srvk8sdev off again. The card says `srvk8sdev did not
  answer within 15 min: dev does not answer at https://10.1.3.3:16443: …`, and the plan is due again
  the next night.
- **A srvk8sdev that the rotator can't shut down** doesn't touch the rotation. The console says
  `srvk8sdev is not shut down: …`, the standing card has it under `VMs left up`, and every nightly
  run tries again ([`openbao.md`](openbao.md) §5). Shut it down by hand, and the next night takes it
  off the card.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── k8s-sa-token plan of/} p'
k -n kube-system get secrets --field-selector type=kubernetes.io/service-account-token -o custom-columns=NAME:.metadata.name,CREATED:.metadata.creationTimestamp
ssh -o BatchMode=yes root@pve qm status 919
```

**Reading.**

- Each plan ends in `rotated`, with `✓ mint a new ServiceAccount token on <cluster> · ServiceAccount
  <kubecoder-rw or kubecoder-ro>: Secret kube-system/<it>-token-<5 characters> minted` and `✓ delete
  the old ServiceAccount token on <cluster> · Secret kube-system/<the old one> deleted`.
- prd's list has the new names and no longer `kubecoder-rw-token`, nor `kubecoder-ro-token` once
  `kubeconfig` has rotated. That this command works at all is your environment's own new token.
- `status: stopped`, unless srvk8sdev ran before the night.
- [Which environments restarted](#which-environments-restarted), for `stage=prd` and for
  `stage=dev`.

**The dev plans by hand,** when the night skipped them. Start srvk8sdev and run the dev check, as
above. A plan that finds dev running leaves it running. Queue a resume nudge first, because the plan
restarts your own environment when it holds that kubeconfig. The session on srviac goes on without
it.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart eso/prd/kubecoder/prd/catalog; rwait 120; rsee | grep -E 'k8s-sa-token plan of'
```

**Reading:** the plans with their numbers. `rsend` the number of `kubeconfig-dev-write`'s, read its
steps with `rsee`, `rsend y`, and `rwait` in the background, again after a resume. `Done:
kubeconfig-dev-write of eso/prd/kubecoder/prd/catalog rotated.` ends it, and `rend` closes it. Then
the same for `kubeconfig`. Shut srvk8sdev down after the second.

The first dev plan is the proof that dev's `edit` lets `kubecoder-rw` create, read and delete
Secrets in `kube-system`. A refusal fails it at its mint, before its `kv.write`.

**Settles,** once the three have rotated: this kind's part of slice 049's V23, dev's `kubecoder-rw`
minted on dev.

**KubeCoder's page.** After that, and not before, KubeCoder's
`docs/operations/cluster-identity-remint.md` names Secrets that are gone. In a clone of
`pvginkel/KubeCoder` that is up to date, change what it says is deployed: the row `Token Secrets`,
and the check under "Verifying the finished state". They are `<ServiceAccount>-token-<5 characters>`
now, and the rotator renews them every year. The names in its re-mint steps can stay, since a
rotation takes a token Secret of any name. Commit it there. That repository's `CLAUDE.md` says who
pushes: a push to its `main` builds KubeCoder and deploys its dev stage.

### The rotator's own token

`iac/rotator-k8s-token` rotates a year after its stamp. Its plan switches the running rotator to the
new token before it deletes the old one, and the next `iac` container on srviac starts with the new
one. An `iac` container that was started before the rotation keeps the old token, and its cluster
calls fail: start it again.

### When it fails

- At a mint, or before the first delete: the undo deletes the new Secret, and the old token is back
  in the leaf and its copies. Both stages' controllers restart once more, and the environments with
  them.
- After a delete: no rollback, since a deleted Secret can't be restored. The leaf holds the new
  token, and the plan stays stopped for a Retry.
- Nobody's `kubectl` works any more: an environment's way back is KubeCoder's
  `cluster-identity-remint.md`, from `sudo microk8s kubectl` on a node.

## `pve-root-password`

One leaf, `iac/proxmox#password`: `root@pam` of the PVE cluster, which is the Linux root password of
`pve`, `pve1` and `pve2`. A rotation sets a new one on the three nodes. It is due every 365 days,
runs only by hand, and ends with the operator, who stores it in RoboForm. It restarts the prd
KubeCoder controller, which restarts each running environment that holds the password: Ansible's
alone. The kind is slice 052's. The procedure is also in
[`proxmox-credentials.md`](proxmox-credentials.md#rotation).

### Plan and check

**Seen on 2027-01-01:** the plan reads as below, and each of the three nodes as `0`.

The plan, and the login and the sudo that each `ssh.set_password` tries first. The nodes are the
Ansible inventory's group `proxmox`, read when the plan is built. It reaches them by their short
names, as `ansible`, and checks each host key against the homelab SSH host CA:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
secret-rotator plan iac/proxmox
check 'from secret_rotator.inventory import read
from secret_rotator.sshsteps import REACH, Ssh
for node in read().nodes():
    ran = Ssh().run(node, REACH, "")
    print(node, ran.code, ran.output.strip())'
EOF
```

**Reading.**

- `random.generate`, then `ssh.set_password` on `root@pve`, `root@pve1` and `root@pve2`, `kv.write`,
  the `kv.copy` to the KubeCoder catalog, its `eso.sync`, the `k8s.rollout` of
  `kubecoder-prd/deployment/kubecoder-controller`, a `you` line for the `operator.show`, `Store it
  in RoboForm (PVE root@pam)`, and `kv.stamp`. `cannot be built:`: stop and read it.
- `pve 0`, `pve1 0` and `pve2 0`, as on 2026-12-31, a line for each node of the group. Another code:
  the text after it says what refused, and the plan would fail at that node before it changed
  anything there.

### First night

Nothing rotates: the plan has an operator step. The key has no stamp, so the card and Telegram say
``Manual rotation of password at `iac/proxmox` is due``. Do it the next day, by hand.

### The rotation, by hand

1. The agent starts it. The plan restarts the environment you work from, so call
   `queue_resume_nudge` first. After the resume, source the script again and `rwait` again:

   ```sh
   cd /work/Ansible && . scripts/rotator-agent.sh
   rstart iac/proxmox; rwait
   ```

   **Reading:** `ASKS: Start it? [y/N]`. Read the plan with `rsee`, then:

   ```sh
   cd /work/Ansible && . scripts/rotator-agent.sh
   rsend y; rwait
   ```

   **Reading:** `ASKS: [r]eveal, [d]one, [a]bort or e[x]it?`. The three nodes, OpenBao and the
   controller now have the new password. Never answer `r`.
2. **The operator's:** only now they open
   https://secrets.home/ui/vault/secrets/kv/show/iac/proxmox , take the value of `password`, and put
   it in RoboForm's entry `PVE root@pam` in place of the old one. They report that it is stored.
3. The agent finishes it:

   ```sh
   cd /work/Ansible && . scripts/rotator-agent.sh
   rsend d; rwait; rsee | grep -E '^(Done|backup): '
   ```

   **Reading:** `ENDED exit=0`, `Done: password of iac/proxmox rotated.` and its two `backup:`
   lines. Then `rend`.
4. Terraform logs in with the new password, from the pod, which has restarted since:

   ```sh
   cd /work/Ansible/terraform/prd && cexec iac terraform init -input=false -no-color >/dev/null \
     && cexec iac terraform plan -input=false -no-color | tail -n 5
   ```

   **Reading:** Terraform's last lines, `No changes.` or a `Plan:` line: it logged in. The rotation
   itself changes nothing there. An authentication failure: the environment still has the old
   password, so it has not restarted. srviac's Terraform takes the new one at its next `iac` start:
   the next `IaC/Scheduled Drift` shows it, read as in
   [`ssh-key`](#the-old-key-is-refused-everywhere).

**Settles:** slice 052's V17, for `iac/proxmox`: its first live rotation ran green, and its
consumers are healthy. V17 has four leaves: this one, `eso/prd/media/prd/mydownloads-user`,
`shared/samba/users#pvginkel` and `eso/prd/kubecoder/prd/step-ca-provisioner-password`. It passes
with the last of them.

### When it fails

The plan stops where it failed, with `[r]etry, [a]bort, [d]etails or e[x]it?`. A node it can't reach
fails its `ssh.set_password` before anything changes there. Up to the operator's part, Abort puts
back the catalog copy and the leaf, sets the old password, read from OpenBao, on each node the plan
changed, and restarts the controller again. Answer `a`, and `y` to `Abort and roll back <n> steps?`.
A workstation's `terraform.tfvars` is not part of it: it is updated by hand, from RoboForm.

## `samba-user`

Three leaves, one Samba account each. Slice 052.

| Leaf | Account | How it rotates |
| --- | --- | --- |
| `eso/prd/media/prd/mydownloads-user#password` | an app's | at night, every 14 days |
| `eso/prd/storage/prd/deploy-user#password` | an app's: share.home's automated deployments | at night, every 14 days |
| `shared/samba/users#pvginkel` | the operator's own | by hand, every 365 days: they choose and type it |

The Samba servers take a password at their start, so a rotation restarts them. Only the second leaf
restarts the prd KubeCoder controller, which restarts the running environments that hold that
password.

### Prepare

The media Samba server takes mydownloads' password from the Secret `samba-creds`, which ESO builds
from the leaf. That is live. With a literal in the chart instead, a rotation would restart
mydownloads with the new password against a server that has the old one, and its mount would fail.
The check, also for the morning after the first night:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n argocd-prd get application media-prd -o jsonpath='{.status.sync.status} {.status.health.status}{"\n"}'
k -n media-prd get deploy media -o json | jq -c '.spec.template.spec.containers[] | select(.name == "samba") | .env[] | select(.name == "PASSWORD_mydownloads") | .valueFrom // "a literal"'
k -n media-prd get deploy mydownloads -o jsonpath='{.status.readyReplicas}{"\n"}'
k -n media-prd exec deploy/mydownloads -c mydownloads -- ls /mnt | wc -l
```

**Reading:** as on 2026-12-31 and 2027-01-01:

- `Synced Healthy`;
- `{"secretKeyRef":{"key":"password","name":"samba-creds"}}`. `"a literal"`: the change is gone from
  HomelabAppsDeploy's `media/`. Stop, and don't enable the kind;
- `1`, then a number above `0`: the entries of the share that mydownloads mounts at `/mnt`. An error
  from `ls`, or `0`: the mount is broken. Stop.

### Plan and check

**Seen on 2027-01-01:** the plans of the three leaves read as below.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in eso/prd/media/prd/mydownloads-user eso/prd/storage/prd/deploy-user shared/samba/users; do
  secret-rotator plan $l; done
EOF
```

**Reading.** `cannot be built:`: stop and read it.

- `mydownloads-user`, no `you` line: `random.generate`, `kv.write`, the `eso.sync` of
  `media-prd/samba-creds`, the `k8s.rollout` of `media-prd/deployment/media`, then that of
  `media-prd/deployment/mydownloads`, and `kv.stamp`.
- `deploy-user`, no `you` line: `random.generate`, `kv.write`, the `kv.copy` to the prd catalog's
  `share-deployment-password`, an `eso.sync` of `storage-prd/storage-passwords` and one of
  `kubecoder-prd/kubecoder-secret-catalog`, the `k8s.rollout` of `storage-prd/deployment/storage`
  and of `kubecoder-prd/deployment/kubecoder-controller`, and `kv.stamp`.
- `shared/samba/users`, the plan of `pvginkel`: it opens with a `you` line for the
  `operator.credential`, where the operator types the password, and has no `random.generate`. Then
  `kv.write`, seven `eso.sync`, five `k8s.rollout`, a `you` line for the Windows `operator.confirm`,
  and `kv.stamp`.
  - The syncs: `kubecoder-samba-credential` in `kubecoder-dev` and `kubecoder-prd`, and the
    `<app>-passwords` of filexfer, media, newsfilter, scantopdf and storage.
  - The rollouts: `filexfer-prd/deployment/samba`, `media-prd/deployment/media`,
    `newsfilter-prd/deployment/samba`, `scantopdf-prd/deployment/samba` and
    `storage-prd/deployment/storage`.
- `shared/samba/users`, the `manual` plan of the leaf's other key, somebody else's own password: it
  reads `never due: rotated by hand only`.

### First night

Both app accounts have no stamp, so both rotate, at 05:30 UTC, and then every 14 days:

- `mydownloads-user` restarts the media pod, so Plex and the media shares go down briefly. Then it
  restarts mydownloads, which mounts the share with the new password. A media pod that doesn't come
  back fails the plan before mydownloads restarts.
- `deploy-user` restarts the storage pod, so share.home goes down briefly, and the prd KubeCoder
  controller.
- `pvginkel` rotates nothing: ``Manual rotation of pvginkel at `shared/samba/users` is due``.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── samba-user plan of/} p'
```

**Reading:** each app account's plan ends in `rotated`. Run the block of Prepare again: it reads as
before.

**Settles:** slice 052's V17, for `mydownloads-user`.

### The operator's own password, by hand

**The operator's**, all of it, in [their screen](#the-operators-screen), at a moment when the shares
may drop for a minute. They open the plan of `pvginkel` at `shared/samba/users`, choose a password
they can type, and enter it. The plan restarts the five Samba servers. Its last screen asks them to
set the password in the Windows environments that mount the shares, and to restart the KubeCoder
environments that mount them. They do the Windows part, press **Done**, and report that.

The rotator restarts no environment itself. A running environment keeps the old password until it is
restarted, or until the next start of KubeCoder's controller, which restarts those that hold a
changed value. So the operator restarts by hand only an environment whose share they need sooner.

The agent then reads that the servers came back:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for d in filexfer-prd/samba media-prd/media newsfilter-prd/samba scantopdf-prd/samba storage-prd/storage; do
  k -n "${d%/*}" get deploy "${d#*/}" -o jsonpath='{.metadata.namespace} {.status.readyReplicas} {.spec.template.metadata.annotations.kubectl\.kubernetes\.io/restartedAt}{"\n"}'; done
```

**Reading:** five lines, each `1` and the time of the plan.

**Settles:** slice 052's V17, for `shared/samba/users#pvginkel`.

### When it fails

A server that doesn't come back Ready fails its rollout. At night the run rolls the plan back: the
leaf holds the old password again, and each server that was restarted restarts once more. In the UI
the plan stops there, with Retry and Abort. Abort stays possible up to and with the Windows screen,
and sets the old password back on every server.

## `operator-password`

One leaf, `rotator/operator-password#password`: the password of the operator's own Linux account,
`pvginkel`, which `sudo`, a login on the console and, as `pvginkel@pam`, PVE's web interface take.
It is the same on 13 hosts, the Ansible inventory's group `operator_password`: pve, pve1, pve2,
srviac, srvk8s1–4, srvvault1–3, srvk8sdev and wrkdev. A renewal sets one new password on all of
them. The operator chooses it and types it, so it runs only by hand, every 365 days. srvk8sdev and
wrkdev take it through their PVE node's guest agent: one that is off is started for it, and shut
down again after. Nothing restarts. Slice 063.

A renewal that fails sets back what the leaf holds. So the leaf has to hold the present password
before the first one, and only the operator can enter it.

### Prepare

**Done on 2027-01-01.** The operator entered it, at version 1, and its key is named `password`. Section
6 of the go-live gave the leaf its entry. [The renewal](#the-renewal-by-hand) followed the same day.

**The operator's**, once, in the dry-run week: they enter the present password in OpenBao, in the
browser. No agent types, copies or reads it.

1. They open https://secrets.home/ui/vault/secrets/kv/create?initialKey=rotator/operator-password
   and log in. The path of the new secret reads `rotator/operator-password`.
2. Under it they give one key, named `password`, and as its value the password that `sudo` takes on
   the hosts today: one line of at most 511 bytes, without a line break at its end.
3. They look at the value once more, with **show value** beside the field, and save it. **What a
   wrong entry costs:** the rotator can't tell that the hosts take another password. A renewal that
   fails sets the wrong one on every host that it had already changed. Their SSH key still logs them
   in there, and the leaf shows which password `sudo` takes then.
4. They report that it is stored, and nothing of the value. An entry that turns out wrong they
   correct with a new version of the secret, at
   https://secrets.home/ui/vault/secrets/kv/show/rotator/operator-password .

**The agent's part, after it.** Without the leaf's entry the operator's screen has no renewal to
start. In the dry-run week [the annotations of the new
leaves](secret-rotator-go-live.md#the-annotations-of-the-new-leaves) write it, or section 6 of the
go-live when the leaf was there before it. The name of the key first, then the entry, by itself or
with those of the other new leaves:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao read -format=json kv/subkeys/rotator/operator-password </dev/null | jq -c '.data.subkeys | keys'
srviac 'secret-rotator annotate' > /tmp/annotate.txt
grep -vE '^  ' /tmp/annotate.txt; grep -A 2 '^rotator/operator-password$' /tmp/annotate.txt
```

**Reading.**

- `["password"]`. The kind takes no key of another name, and `annotate` then says `no kind in the
  seed, no entry: rotator/operator-password#<name>`. The operator enters it again, as `password`.
- `rotator/operator-password`, with `add     rotation_password={"kind":"operator-password",
  "interval":"365d","activate":"none"}` on one line, then `set     max_versions=20  (was 0)`. Any
  other leaf with a change: read what changed before you apply it.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator annotate --apply' | grep -E '^(patching|patched|created|stopped|cannot)'
srviac 'secret-rotator annotate' | tail -n 1
```

**Reading:** `patched rotator/operator-password`, then `would patch (dry run; --apply writes) 0
leaf(s), …`. Don't stamp the key: without a stamp the first renewal is due at once. The plan below
now stands in the operator's screen, from the screen's next start on.

### Plan and check

**Seen on 2027-01-01, 18:59 UTC:** the plan reads as below, and each of the 13 hosts let the rotator in.
srvk8sdev was off, was started for it, and is off again. Run it again when a host was rebuilt or added
since. The plan makes the same check by itself.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan rotator/operator-password'
```

**Reading:** `operator-password plan of password · due: never rotated · type the new password`, the
description, then these steps. `error: no leaf rotator/operator-password`: the operator has not
entered it yet. `cannot be built:`: stop and read it.

- `vm.start` for srvk8sdev and for wrkdev;
- `operator_password.held`, `check that rotator/operator-password holds the present password`;
- `operator_password.reach`, `check that the 13 hosts let the rotator in`;
- the one `you` line, `operator.credential`. Nothing has changed on any host before it;
- `operator_password.set_in_vm` for srvk8sdev and wrkdev, then `ssh.set_password` for the other
  eleven;
- `kv.write`, and the silent `kv.stamp`.

**Each of the 13 answers.** This starts srvk8sdev and wrkdev when they are off, waits for their
guest agents, and runs `true` on every host the way the password is set there: over SSH as
`ansible`, with the key of `iac/ansible-ssh-key`, and `sudo`; for the two VMs the same login goes to
their PVE node, whose guest agent runs it as root. It changes nothing on them and reads nothing from
OpenBao. Run it in the background:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'import time
from secret_rotator.kinds.operator_password import USER, OperatorPassword
from secret_rotator.kinds.operator_password.steps import SetInVm
from secret_rotator.model import StepFailed
from secret_rotator.sshsteps import Ssh, SshSetPassword
from secret_rotator.vmsteps import Pve
pve, held = Pve(), (USER, "rotator/operator-password", "password")
hosts, vms = OperatorPassword().hosts()
for vm in vms:
    guest = pve.live(pve.find(vm))
    print(guest, flush=True)
    if guest.status != "running":
        pve.start(guest)
    for _ in range(90):
        if pve.agent(guest) is None:
            break
        time.sleep(10)
for host in hosts:
    step = SetInVm(pve, host, *held) if host in vms else SshSetPassword(Ssh(), host, *held)
    try:
        step.reach()
        print(host, "lets the rotator in", flush=True)
    except StepFailed as e:
        print(host, "NOT:", e.error, flush=True)'
```

**Reading.**

- `Guest(name='srvk8sdev', …, status='stopped', uptime=0)` and `Guest(name='wrkdev', …,
  status='running', uptime=…)`. Note which of them was `stopped`.
- 13 lines `<host> lets the rotator in`, srvk8sdev and wrkdev among them. The plan makes the same
  check, and stops there before it asks for anything.
- `<host> NOT: …` says why: `ssh to <host> as ansible failed`, `sudo -n true on <host> exited …`,
  or `qm guest exec <vmid> on <node> exited …`. Mend that host first.

Shut down again what was `stopped`, with the block **The shutdown** of [`ssh-key`](#ssh-key). It has
srvk8sdev's name: put wrkdev's there for wrkdev.

### First night

Nothing rotates: the plan has an operator step, so no night starts it. Nothing is announced either:
since the renewal of 2027-01-01 the key is due on 2028-01-01. Its first line on the card and in Telegram
comes 28 days before that.

### The renewal, by hand

**Done on 2027-01-01, 19:45 UTC.** The operator reported the box `done`, and the new password works on
the hosts they tried. The block at the end read the plan due on 2028-01-01, version 2, and `status:
stopped`. The next renewal is due that day.

**The operator's**, all of it, in [their screen](#the-operators-screen), once the check above has
read all 13 hosts as it should. They open the plan of `rotator/operator-password` and start it. It
starts a VM that is off, checks the leaf and the 13 hosts, and then asks for the new password, once,
in a masked field. They choose one that they can type on a console, and put it in RoboForm beside
the old one: it is their way in when OpenBao is down. The plan sets it on every host and writes the
leaf last.

**The old password stays in RoboForm** until the new one has worked on a few hosts, wrkdev or
srvk8sdev among them, since those two are set by another way than the rest. Their SSH key does the
login, so `sudo` is what tries the password:

```sh
for h in srviac pve srvk8s1 wrkdev; do ssh -t pvginkel@$h 'sudo -k; sudo id -un'; done
```

**Reading:** on each host `sudo` asks for the password, takes the new one and prints `root`. On a
refusal they keep both and report the host. The account on srvceph1, srvceph2 and srvceph3 is no
part of the renewal and keeps the password it has, so that one stays in RoboForm under a name of its
own. They report that the box read `done`, and on which hosts the new password worked.

The agent then reads:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan rotator/operator-password' | grep 'plan of'
bao kv metadata get -mount=kv -format=json rotator/operator-password </dev/null | jq .data.current_version
ssh -o BatchMode=yes ansible@pve 'sudo qm status 919'
```

**Reading:** the plan due in a year, one version more than before, and `status: stopped`, unless
srvk8sdev ran before.

### When it fails

The plan stops where it failed, with Retry and Abort.

- **Before it asked,** no host has changed. `… holds no password`, `… holds the marker text, not a
  password` or `what … holds is empty or more than one line, which chpasswd refuses` each end in
  `Enter pvginkel's present password there first`: the operator corrects the leaf, as in Prepare,
  and presses Retry. A host that doesn't answer or refuses the login is named with why, every one of
  them at once.
- **After it,** Abort sets the password that the leaf held before on each host that was changed, and
  leaves the others alone. A host that is down by then stops the rollback there, and Retry goes on
  once it is back.
- `srvk8sdev is not shut down: …`: as for [`ssh-key`](#ssh-key), when it fails.

## `step-ca-password`

One leaf, `eso/prd/kubecoder/prd/step-ca-provisioner-password#password`, and its copy for dev: the
password of step-ca's provisioner `kubecoder-jwk`, with which KubeCoder's controllers sign. A
rotation gives the provisioner a new key pair under a new password. It is due every 365 days and
runs only by hand. It restarts the KubeCoder controllers of `kubecoder-prd` and `kubecoder-dev`, and
no environment: none holds this password. Slice 052.

### Plan and check

**Seen on 2027-01-01:** the plan reads as below, and the key as `True`.

The plan, then the two calls of its first step and of its last check: step-ca at `ca.home` serves
the key, and step-cli in the `iac` container opens it with the password the leaf holds:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
secret-rotator plan eso/prd/kubecoder/prd/step-ca-provisioner-password
check 'from secret_rotator.kinds.step_ca_password.stepca import StepCa, material
ca = StepCa()
key, encrypted = ca.jwk("kubecoder-jwk")
password = val("eso/prd/kubecoder/prd/step-ca-provisioner-password#password")
print(key["kid"], ca.opens(encrypted, password) == material(key))'
EOF
```

**Reading.**

- The silent `step_ca.read_key`, `random.generate`, a `you` line for the `operator.show`, `Give
  kubecoder-jwk a new key pair under the new password`, then `kv.write`, the `kv.copy` to
  `eso/prd/kubecoder/dev/step-ca-provisioner-password`, two `eso.sync`, two `k8s.rollout`
  (`kubecoder-controller` of `kubecoder-prd`, then of `kubecoder-dev`), and `kv.stamp`. No
  `operator.confirm`. `cannot be built:`: stop and read it.
- The key's id, then `True`. Note the id: the rotation changes it. `GET
  https://ca.home/provisioners: …`: srviac doesn't reach step-ca, and the plan would fail before it
  made a password. A line of step-cli: the leaf's password doesn't open the served key. Stop at
  both.

### First night

Nothing rotates: the card and Telegram say ``Manual rotation of password at
`eso/prd/kubecoder/prd/step-ca-provisioner-password` is due``.

### The rotation, by hand

**The operator's**, in [their screen](#the-operators-screen), by
[`step-ca-bootstrap.md`](step-ca-bootstrap.md#kubecoder-jwk). They need the new password before
OpenBao has it: the key pair is made under it first. So it comes from the plan's own step, by Reveal
or Copy. No way to make the key pair without a screen exists today. They:

1. open the plan of `eso/prd/kubecoder/prd/step-ca-provisioner-password`;
2. make the new key pair in the `step_ca` role's `ca.json` under the password that the step shows;
3. run `playbooks/step-ca.yml`, and commit and push `ca.json`;
4. press **Done**, and report `Done` or the reason that the screen gives.

They can hand the playbook and the commit to an agent once the new `ca.json` is in a checkout that
the agent sees, such as `/work/Ansible`. From the playbook until the plan has restarted them, the
KubeCoder controllers hold a password that signs nothing, so don't let the two lie apart.

**Can't be undone, once Done has passed:** step-ca then serves a key pair that only the new password
opens, and there is no Abort. The operator's Done is their yes.

The agent then runs the block of Plan and check again, and:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for ns in kubecoder-prd kubecoder-dev; do
  k -n $ns get deploy kubecoder-controller -o jsonpath='{.metadata.namespace} {.status.readyReplicas} {.spec.template.metadata.annotations.kubectl\.kubernetes\.io/restartedAt}{"\n"}'; done
```

**Reading:** another key id than before and `True`, and the plan due in a year. Then two lines, each
`1` and the time of the plan.

**Settles:** slice 052's V17, for this leaf.

### When it fails

- `ca.home` out of reach at the start: the plan fails before it makes a password, and Abort cancels
  it.
- Done's check fails: the step stays open and says why, `The CA check failed: <reason>. Redo the key
  pair or the playbook, then press Done again.` Abort stays possible. `step-ca-bootstrap.md` lists
  the reasons, and how to back out before a passing Done.
- A restart that fails after a passing Done is retried, not rolled back.

## `terraform`

The credentials that Terraform mints in an app's Argo CD PreSync hook: database passwords, S3 keys,
backup tokens and Keycloak client secrets. OpenBao holds a marker for each,
`rotator/terraform/<Application>/<keeper>`, and never the credential. A rotation commits a new
keeper to the app's `config/<stage>/rotation.tfvars` in its deploy repo, waits for the sync whose
hook mints the credential again, proves that the Secret changed, and restarts every workload that
reads it. It runs at night, every 14 days per marker, but for the markers that the seed holds at
`never`. It restarts two apps a night at most, and nothing of KubeCoder. Slices 048 and 078.

**Where the commit goes** depends on the branch that the stage's Application follows:

- **`main`,** for every stage but two: the commit goes to `main`.
- **`prd`,** for `kubecoder-prd` and `pilot-prd`. Otherwise only a promotion moves that branch. The
  commit is made over what production runs. `main` gets it first, and then `prd` moves to it. So it
  reaches production in the same night without a promotion, and nothing else that waits on `main` goes
  along (secret-rotation R183, the operator's answer D1). What holds where it stops halfway is in
  [`design.md`](../../../AnsibleSpecs/secret-rotation/design.md) §3.7, under "A stage that follows
  `prd`".

An Application that follows any other branch is refused before the commit.

`kinds_enabled` gates the nightly run alone: `secret-rotator run <leaf>` of a marker commits to the
deploy repo at once, and the sync mints the credential again. Run none by hand before the kind is
on.

### Prepare

**The token.** `terraform.commit_keeper` reads and commits each keeper file through GitHub's API with
the token in `rotator/terraform/credentials`. Nothing else reads it. It is stored since 2026-12-31:

```sh
cd /work/Ansible && scripts/rotator-token.py --check github-deploy
```

**Reading:** `a token of pvginkel, which ends: 2027-12-30 23:00:00 UTC`, `it is limited to no list:
it can write to Fieldnotes too`, `it has none of the other permissions that GitHub shows` and `OK`.
Fieldnotes is the test because it is private and no deploy repo. GitHub shows no permission that
only writes, such as Workflows, nor that of a feature Fieldnotes has off: those are read on the
token's page. For `NOT FINISHED` or `REFUSED`:

- **The operator's:** they correct it with Edit on the token's page, never Regenerate, which ends
  the value. One that has expired they make again: fine-grained, named `secret-rotator-terraform`,
  resource owner `pvginkel`, a year; **All repositories**, so that a new deploy repo needs no change
  to it (the operator's ruling of 2026-12-31, secret-rotation R134); only Contents, read and write
  (GitHub adds Metadata). They store it as a new version of key `token` at
  https://secrets.home/ui/vault/secrets/kv/show/rotator/terraform/credentials , and report that it
  is in and when it ends.
- Run the check again, and stamp a new one with its end date, as section 6 of
  [the go-live](secret-rotator-go-live.md#6--the-annotations-and-the-first-stamps) does.

**The markers.** Ten joined the seed with slice 078, after the go-live's section 6: `claude-home`'s, the
seven of production's Pilot and the two database passwords of Pilot dev. A marker has its leaf and its
entry in OpenBao once the apply has run since. `error: no leaf <leaf>` from a plan below means that it
hasn't: run it as [the annotations of the new
leaves](secret-rotator-go-live.md#the-annotations-of-the-new-leaves) gives. Each new marker then reads
`create  marker leaf, data key <key>`, and three older entries read `change`, since their notes changed
with the slice: `rotator/terraform/credentials`, `rotator/terraform/pilot-dev/keycloak_client_service`
and `pilot-prd-db-readonly-password` in `eso/prd/kubecoder/prd/catalog`. That apply ran on 2027-01-01:
the ten are in OpenBao with their entries and without a stamp, and the audit has nothing on them.

### Plan and check

**Seen on 2027-01-01:** all three blocks read as below: twenty-four plans due and fourteen at `never`,
seventeen sources `ok`, and seventeen keeper files, `claude-home`'s alone `not found`.

The seed has 38 markers. Twenty-four get a night, in the order of the stagger below. The blocks of
this section read them from this table, into `rows`:

| Leaf under `rotator/terraform/` | Key | Repo | Path | Branch | Secret | Restarts |
| --- | --- | --- | --- | --- | --- | --- |
| `electronics-inventory-prd/db` | `password` | ElectronicsInventoryDeploy | `""` | `main` | `electronics-inventory-db` | `electronics-inventory-prd/deployment/electronics-inventory` |
| `iot-prd/db` | `password` | IotDeploy | `""` | `main` | `iotsupport-db` | `iot-prd/deployment/iotsupport` |
| `keycloak-dev/db` | `password` | HomelabAppsDeploy | `keycloak` | `main` | `keycloak-db` | `keycloak-dev/deployment/keycloak` |
| `guacamole-prd/db` | `password` | HomelabAppsDeploy | `guacamole` | `main` | `guacamole-db` | `guacamole-prd/deployment/guacamole` |
| `keycloak-prd/db` | `password` | HomelabAppsDeploy | `keycloak` | `main` | `keycloak-db` | `keycloak-prd/deployment/keycloak` |
| `3dhouse-prd/db` | `password` | 3DHouseDeploy | `""` | `main` | `3dhouse-db` | `3dhouse-prd/deployment/3dhouse` |
| `electronics-inventory-prd/s3` | `access_key` | ElectronicsInventoryDeploy | `""` | `main` | `s3-credentials` | `electronics-inventory-prd/deployment/electronics-inventory` |
| `iot-prd/s3` | `access_key` | IotDeploy | `""` | `main` | `s3-credentials` | `iot-prd/deployment/iotsupport` |
| `3dhouse-prd/s3` | `access_key` | 3DHouseDeploy | `""` | `main` | `s3-credentials` | `3dhouse-prd/deployment/3dhouse` |
| `storage-prd/backup_reader` | `access_key` | HomelabAppsDeploy | `storage` | `main` | `backup-reader-credentials` | none: the CronJob `s3-mirror` reads it |
| `pgadmin-prd/keycloak_client` | `client_secret` | HomelabAppsDeploy | `pgadmin` | `main` | `keycloak-client` | `pgadmin-prd/deployment/pgadmin` |
| `youtrack-prd/backups` | `token` | HomelabAppsDeploy | `youtrack` | `main` | `youtrack-backup-upload` | none: the CronJob `youtrack-backup` reads it |
| `postgres-pas-prd/backups` | `token` | HomelabAppsDeploy | `postgres-pas` | `main` | `postgres-backup-upload` | none: the CronJob `postgres-backup` reads it |
| `kubecoder-prd/claude_home` | `token` | KubeCoderDeploy | `""` | `prd` | `claude-home-backup-upload` | none: the CronJob `claude-home-backup` reads it |
| `iot-prd/keycloak_client` | `client_secret` | IotDeploy | `""` | `main` | `keycloak-client` | `iot-prd/deployment/iotsupport` |
| `dnsmasq-prd/keycloak_client` | `client_secret` | DnsmasqDeploy | `""` | `main` | `keycloak-client` | `dnsmasq-prd/deployment/dhcp-app` |
| `electronics-inventory-prd/keycloak_client` | `client_secret` | ElectronicsInventoryDeploy | `""` | `main` | `keycloak-client` | `electronics-inventory-prd/deployment/electronics-inventory` |
| `fieldnotes-prd/keycloak_client` | `client_secret` | FieldnotesDeploy | `""` | `main` | `keycloak-client` | `fieldnotes-prd/deployment/fieldnotes` |
| `zigbee2mqtt-prd/keycloak_client` | `client_secret` | Zigbee2mqttDeploy | `""` | `main` | `keycloak-client` | `zigbee2mqtt-prd/deployment/zigbee-control` |
| `iot-prd/keycloak_client_admin` | `client_secret` | IotDeploy | `""` | `main` | `keycloak-client-admin` | `iot-prd/deployment/iotsupport` |
| `grafana-prd/keycloak_client` | `client_secret` | PlatformAddOnsDeploy | `grafana` | `main` | `keycloak-client` | `grafana-prd/deployment/grafana` |
| `3dhouse-prd/keycloak_client` | `client_secret` | 3DHouseDeploy | `""` | `main` | `keycloak-client` | `3dhouse-prd/deployment/3dhouse` |
| `filexfer-prd/keycloak_client` | `client_secret` | HomelabAppsDeploy | `filexfer` | `main` | `keycloak-client` | `filexfer-prd/deployment/filebrowser` |
| `recipe-import-prd/keycloak_client` | `client_secret` | RecipeImportDeploy | `""` | `main` | `keycloak-client` | `recipe-import-prd/deployment/recipe-import` |

- They are six Postgres roles' passwords, four S3 keys, three backup tokens and eleven Keycloak client
  secrets. `keycloak_client_admin` is IoTSupport's admin client.
- **Path** is the app's directory in the repo, `""` for its root. The keeper file is
  `config/<stage>/rotation.tfvars` in it: seventeen files, one per Application, in ten repos.
- **Branch** is the one that the Application follows, and that its hook reads the keeper file on.
- **Secret** is in the namespace named after the Application.
- **Restarts** are the workloads that read the Secret, as read on 2027-01-01. The CronJob
  `iotsupport-rotation-cronjob` reads IoTSupport's four Secrets too, and takes a new value at its
  next run.

**Fourteen more stand at `never`.** They get no night and no stamp, since a stamp would show a rotation
that never was. So they are not in the table above, and no block below stamps them:

| Leaf under `rotator/terraform/` | Repo | Secret | Restarts | At `never` until |
| --- | --- | --- | --- | --- |
| `3dhouse-prd/readonly` | 3DHouseDeploy | `3dhouse-db-readonly` | none | the kind also writes the copy of the password in KubeCoder's prd catalog |
| `iot-prd/readonly` | IotDeploy | `iotsupport-db-readonly` | none | the same |
| `pilot-dev/core_db` | PilotDeploy | `pilot-core-db` | `pilot-dev/deployment/pilot-core` | a time is set at which Pilot dev is quiet |
| `pilot-dev/db` | PilotDeploy | `pilot-db` | `pilot-dev/deployment/pilot` | the same |
| `pilot-dev/keycloak_client` | PilotDeploy | `keycloak-client` | `pilot-dev/deployment/pilot` and `pilot-core` | the same |
| `pilot-dev/keycloak_client_projects` | PilotDeploy | `keycloak-client-projects` | `pilot-dev/deployment/pilot` and `pilot-core` | the same |
| `pilot-dev/keycloak_client_service` | PilotDeploy | `keycloak-client-service` | `pilot-dev/deployment/pilot` and `pilot-tools` | the same |
| `pilot-prd/core_db` | PilotDeploy | `pilot-core-db` | none today | production's Pilot is no longer held, and the promotion that ends the hold has brought the keeper and the Secret |
| `pilot-prd/db` | PilotDeploy | `pilot-db` | `pilot-prd/deployment/pilot` | production's Pilot is no longer held |
| `pilot-prd/keycloak_client` | PilotDeploy | `keycloak-client` | `pilot-prd/deployment/pilot` | the same |
| `pilot-prd/keycloak_client_projects` | PilotDeploy | `keycloak-client-projects` | none today | as `pilot-prd/core_db` |
| `pilot-prd/keycloak_client_service` | PilotDeploy | `keycloak-client-service` | `pilot-prd/deployment/pilot` | as `pilot-prd/db` |
| `pilot-prd/keycloak_client_status_matrix` | PilotDeploy | `keycloak-client-status-matrix` | `pilot-prd/deployment/pilot-status-matrix` | as `pilot-prd/db` |
| `pilot-prd/readonly` | PilotDeploy | `pilot-db-readonly` | none | production's Pilot is no longer held, and the kind also writes the copy in KubeCoder's prd catalog |

- **The two `readonly` of 3DHouse and IoTSupport** are run by hand alone, with the steps in the seed's
  note of the catalog's copy, `3dhouse-prd-db-readonly-password` or
  `iotsupport-prd-db-readonly-password`.
- **Pilot's twelve** wait until after the go-live. Pilot dev's five are run by hand
  ([Pilot dev's seven](secret-rotator-post-go-live.md#4-pilot-devs-seven-at-a-quiet-moment)). Nobody
  runs one of production's seven while its Pilot is held ([the secrets of production's
  Pilot](secret-rotator-post-go-live.md#2--the-secrets-of-productions-pilot)).

**The plans**, against the live store:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rows=$(sed -n 's/^| `\([^`/]*\)\/\([^`]*\)` | `\([^`]*\)` | \([A-Za-z0-9]*\) | `\([^`]*\)` | `\([a-z]*\)` |.*/\1 \2 \3 \4 \5 \6/p' docs/runbooks/secret-rotator-kinds.md)
wc -l <<<"$rows"
leaves=$(awk '{print $1 "/" $2}' <<<"$rows" | xargs)
iacsh <<EOF
for l in credentials $leaves {3dhouse,iot,pilot}-prd/readonly pilot-{dev,prd}/{core_db,db,keycloak_client{,_projects,_service}} \
    pilot-prd/keycloak_client_status_matrix; do
  secret-rotator plan rotator/terraform/\$l; done
EOF
```

**Reading.** `cannot be built:`: stop and read it.

- `24`: every row of the first table was read, and none of the second.
- `rotator/terraform/credentials`: `manual plan of token · due <date>`, 7 days before the token
  ends. Its first step is a `you` line for the `operator.credential`.
- Each marker of the first table: `terraform plan of <key> · due: never rotated`, the description, then
  its steps, none of them a `you` line, so the nightly run takes the plan:
  - `terraform.marker` (silent);
  - `terraform.commit_keeper`, `commit a new <keeper> keeper to pvginkel/<Repo>`;
  - `argocd.sync`, `sync Argo CD Application <app>`;
  - `terraform.prove_remint`, `prove Terraform re-minted Secret <app>/<Secret>`;
  - `kv.write`, one `k8s.rollout` per restart of the table, and `kv.stamp` (silent).

  Where nothing restarts, the `argocd.sync` itself waits for the Application to be Healthy.
- `kubecoder-prd/claude_home`, and the seven of `pilot-prd`: the description ends on `The commit goes to
  prd, the branch production runs, and into main: no promotion is needed, and nothing else of main goes
  along.` No other plan has that sentence.
- The last fourteen, the markers at `never`: the same steps, under `terraform plan of <key> · never due:
  rotated by hand only`. No night takes them. Another marker that reads so has gone to `never` in the
  seed since: take its row out of the first table, or the stagger stamps it. One of the fourteen that
  reads `due: never rotated` has an interval again: give it a row, or it rotates on the first night.
- A restart that the tables lack, or one of theirs that the plan lacks, is a workload that has
  started or stopped reading the Secret since: read it.

**Each Application's source.** The commit step first reads the Application, whose hook must apply
the marker's repo at its path, from `main` or `prd`. This compares each with the table:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rows=$(sed -n 's/^| `\([^`/]*\)\/\([^`]*\)` | `\([^`]*\)` | \([A-Za-z0-9]*\) | `\([^`]*\)` | `\([a-z]*\)` |.*/\1 \2 \3 \4 \5 \6/p' docs/runbooks/secret-rotator-kinds.md)
awk '!seen[$1]++ {print $1, $4, $5, $6}' <<<"$rows" | while read -r app repo path branch; do
  got=$(k -n argocd-prd get application "$app" -o json | jq -r '
    (.spec.source // first(.spec.sources[] | select(any(.helm.parameters[]?; .name == "hook.stage")))) as $s
    | def p(n): first($s.helm.parameters[] | select(.name == n) | .value) // "\"\"";
      "\($s.targetRevision) \(p("hook.repo")) \(p("hook.stage")) \(p("hook.path"))"')
  [ "$got" = "$branch https://github.com/pvginkel/$repo.git ${app##*-} $path" ] && echo "ok $app $branch" || echo "DIFFERS $app: $got"
done
```

**Reading:** seventeen lines `ok <app> <branch>`, as on 2027-01-01: `kubecoder-prd` on `prd`, every other
on `main`. `grafana-prd` has several sources: the one that counts is the one that sets `hook.stage`, as
the kind reads it. `DIFFERS`: another repo or path than the table's fails that marker's commit step with
`Argo Application <app>'s hook applies …`, and a third branch with `Argo Application <app> tracks
<branch>, not main or prd`. A stage that went from one of the two branches to the other still rotates,
on the branch it now follows. Stop and read it in each case.

**The keeper files.** The commit step then reads the keeper file with the token, on the branch that the
stage follows, and parses it:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rows=$(sed -n 's/^| `\([^`/]*\)\/\([^`]*\)` | `\([^`]*\)` | \([A-Za-z0-9]*\) | `\([^`]*\)` | `\([a-z]*\)` |.*/\1 \2 \3 \4 \5 \6/p' docs/runbooks/secret-rotator-kinds.md)
files=$(awk '!seen[$1]++ {stage = $1; sub(/.*-/, "", stage); print $4 ":" $6 ":" ($5 == "\"\"" ? "" : $5 "/") "config/" stage}' <<<"$rows" | xargs)
iacsh <<EOF
export FILES="$files"
check 'from secret_rotator.github import GitHub
from secret_rotator.kinds.terraform import keepers
github = GitHub()
github.authenticate(val("rotator/terraform/credentials#token"))
for repo, branch, file in (f.split(":") for f in os.environ["FILES"].split()):
    found = github.contents(f"pvginkel/{repo}", f"{file}/rotation.tfvars", branch)
    print(repo, branch, file, "not found" if found is None else keepers.parse(found[0])[1])'
EOF
```

**Reading.**

- Seventeen lines, each a repo, the branch, the keeper file's directory and `{}`: the file's keepers,
  none until the app's first rotation.
- `KubeCoderDeploy prd config/prd not found`, as on 2027-01-01: no promotion of KubeCoder has brought
  the file yet. It doesn't hold the kind back: [`claude-home`'s keeper
  file](#claude-homes-keeper-file) says what to do.
- `not found` in another line: the file isn't on that branch, or the token no longer has all
  repositories, since GitHub answers a token that lacks a private one as if the file were not there.
  `scripts/rotator-token.py --check github-deploy` tells which. The plan would fail the same way,
  with `pvginkel/<Repo> has no <keeper file> on main, or the token in rotator/terraform/credentials
  lacks the repository`.
- `HTTP 401`: GitHub refuses the token. A `ValueError` names a keeper file that the commit step
  can't rewrite.
- The read proves no write. GitHub refuses a commit without Contents' write, and that plan fails
  before anything changed.

#### `claude-home`'s keeper file

`kubecoder-prd/claude_home` renews the token with which the nightly backup of the Claude home is
uploaded. Production takes its keeper, and the file `config/prd/rotation.tfvars`, with a promotion of
KubeCoder, as every change to its Terraform. Only the renewals after that need none.

**Until that promotion has come:**

- **The marker is stamped with the others.** Its row has the last night of the first round, the
  fourteenth, so the promotion has until then. Without a stamp it would be due on the kind's first
  night already, and fail before its commit on that night and the ones after it.
- **The operator's:** promote KubeCoder before that night, by [the
  SOP](https://github.com/pvginkel/SOPs/blob/main/sops/kubecoder-promote-prd.md), with whatever they
  promote next. The commit they promote has to have `config/prd/rotation.tfvars`, as the tip of `main`
  has. Give them the date of the night. They report that it is done.

**After that promotion,** read that the keeper came without a renewal:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n argocd-prd get application kubecoder-prd -o jsonpath='{.status.sync.revision} {.status.sync.status} {.status.health.status}{"\n"}'
k -n argocd-hooks logs job/tf-presync-kubecoder-prd | sed 's/\x1b\[[0-9;]*m//g' | grep -E 'tfvars file|rotation\.tfvars|claude_home|Apply complete'
```

**Reading:**

- The promoted commit, then `Synced Healthy`.
- `with 2 tfvars file(s)`, and the `terraform … apply` line with a `-var-file` ending in
  `config/prd/rotation.tfvars`. `with 1 tfvars file(s)`, as on 2027-01-01, is a sync from before the
  promotion, or of a commit that lacks the file.
- `homelab_backup_credential.claude_home[0]` and `kubernetes_secret_v1.claude_home_backup_upload[0]`,
  each in its `Refreshing state...` line alone. A plan line of one of them, `# … will be updated
  in-place` or `# … must be replaced`, means that the sync renewed the token: read why. The next nightly
  backup takes the new one, so nothing has stopped.

The Job holds its latest run alone. Where a later sync has replaced it, read the run of the promotion in
Kibana or through the API ([`argocd.md`](argocd.md#a-replaced-hooks-log-kibana-or-the-api)).

**Settles:** slice 078's V09, in AnsibleSpecs
`slices/completed/078_rotation_of_a_stage_reached_by_promotion/verification.json`.

**If it hasn't come on the day before the fourteenth night,** when the keeper files still read `not
found`, stamp the marker anew with that day. Its next turn is 14 days later:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac "secret-rotator stamp rotator/terraform/kubecoder-prd/claude_home token --rotated-at $(date -u +%F)"
```

**Reading:** `rotator/terraform/kubecoder-prd/claude_home#token: rotation stamp <today>, was <date>`. Do
the same before that turn if it is still not there.

### Before the commit

**Can't be undone, the operator is asked first:** each rotation ends the credential it replaces, and
once a keeper is committed nothing brings the old one back.

Read the plans, the sources and the keeper files again. Then stagger the first nights, on the day of
the commit and before it (slice 048's ruling F5). A marker without a stamp is due at once, so all
twenty-four would rotate on the kind's first three nights, and again every 14 days: ten commits a
night, the cap, and one app restarted up to four times in it. Each marker is stamped as if it had
rotated 14 days before its own first night, one night apart, in the order of the table: the Postgres
roles, the S3 keys, pgAdmin's client secret, the backup tokens, then the other Keycloak client secrets,
with `keycloak-dev` two nights before `keycloak-prd`. The last of the backup tokens is `claude-home`'s,
on the fourteenth night, since [it may wait for a promotion](#claude-homes-keeper-file).

Twenty-four markers don't fit in fourteen nights, so the last ten share the first ten, each with
another app's credential. They are all Keycloak client secrets:

| Night | The Keycloak client secret of | Shares it with |
| --- | --- | --- |
| 1 | IoTSupport | ElectronicsInventory's database password |
| 2 | DHCPApp | IoTSupport's database password |
| 3 | ElectronicsInventory | `keycloak-dev`'s database password |
| 4 | FieldnotesApp | Guacamole's database password |
| 5 | ZigbeeControl | `keycloak-prd`'s database password |
| 6 | IoTSupport, its admin client | 3DHouse's database password |
| 7 | Grafana | ElectronicsInventory's S3 key |
| 8 | 3DHouse | IoTSupport's S3 key |
| 9 | FileXfer | 3DHouse's S3 key |
| 10 | RecipeImportServer | the S3 reader of the storage mirror |

A rotation stamps the night it runs, so the interval keeps them apart.

`first` is the date of the kind's first night: the one after the commit, whose build and image
rebuild finish that day.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
first=<YYYY-MM-DD>
rows=$(sed -n 's/^| `\([^`/]*\)\/\([^`]*\)` | `\([^`]*\)` | \([A-Za-z0-9]*\) | `\([^`]*\)` | `\([a-z]*\)` |.*/\1 \2 \3 \4 \5 \6/p' docs/runbooks/secret-rotator-kinds.md)
stamps=$(i=0; while read -r app keeper key _; do
  day=$(date -d "$first $((i % 14 - 14)) days" +%F); i=$((i + 1))
  echo "secret-rotator stamp rotator/terraform/$app/$keeper $key --rotated-at $day"; done <<<"$rows")
plans=$(awk '{print "secret-rotator plan rotator/terraform/" $1 "/" $2 " | grep plan.of"}' <<<"$rows")
iacsh <<<"$stamps"
iacsh <<<"$plans"
```

**Reading.**

- Twenty-four lines `rotator/terraform/<leaf>#<key>: rotation stamp <date>, was none`: the first dated
  14 days before `first`, each next one a day later, and the last ten dated as the first ten.
  `--rotated-at` takes no date after today, so `first` is at most a day out. An `error:` line wrote
  nothing for that marker: section 6 of the go-live makes its leaf and key.
- Twenty-four lines `terraform plan of <key> · due <date>`, from `first` to 13 days after it, in the
  same order, the last ten due on `first` and the nine nights after it.

Then commit `terraform` into `kinds_enabled`, alone. If the night of `first` still ran an earlier
commit, by the console's first line, it ran without the kind: stamp again before the next night,
with that night as `first`. The lines then read `was <date>`.

### First night

- One marker rotates a night, two on each of the first ten nights and on each fourteenth night after
  one of them. Then each one 14 days after its rotation.
- The cap of 10 rotations a night holds for all kinds together. A marker past it reads `not started:
  past the cap of 10`, rotates the next night, and keeps that day from then on.
- The commit, `rotate <keeper> (secret-rotator)`, starts the Application's auto-sync. Where no sync
  of it has started within a minute, the step requests one itself, of the head of the branch that the
  Application follows. It waits 15 minutes at most.
- From the hook's re-mint until the restart is Ready, the app's new database connections fail, its
  S3 requests, or its sign-in (slice 048's ruling D1).
- The CronJobs take a new S3 reader key or backup token at their next run. A backup token's scope
  has no token between the hook's `DELETE` and its `PUT`.
- The first round takes fourteen nights. How each of its nights is read, and how a plan that failed
  is taken up, is in [the first round of
  `terraform`](secret-rotator-post-go-live.md#the-first-round-of-terraform), which also settles
  slice 048's V16 and slice 078's V10.

### When it fails

A plan that fails before its commit is rolled back, and nothing changed. One that fails after it is
not rolled back: a keeper mints a new credential, and nothing undoes that. Nor is one whose commit is
in `main` and not yet on `prd`, for a stage that follows `prd`. Such a plan stays stopped for
`secret-rotator run <leaf>`: [how a `terraform` plan
fails](secret-rotator-post-go-live.md#how-a-terraform-plan-fails) says how to find the cause and
take it up.

## The Ceph checks

`rgw-admin` and `cephx` rotate one leaf each on prd and on dev. These checks prove the paths that
both kinds take, in the dry-run week: first with prd, then with [dev](#the-ceph-checks-on-dev).
Slice 061.

**Seen on 2027-01-01:** every check read as below, on prd from 20:33 to 20:36 UTC and on dev from 20:46
to 20:54. Both imports and both self-removals worked, and no added key is left in RGW: each cluster has
one S3 key of `k8s`, the leaf's.

They make the calls that the kinds' steps make, with the rotator's own clients and the credentials
in the store, and no check prints a key. A traceback names the call that failed and its answer. `C`
names the cluster: `prd` in the blocks below, `dev` when you run them again for dev.

**Two of them write**, each to a key that nobody holds. An agent may run them:

- [the import](#the-import) gives `client.k8s-b` a key that exists only in the check's process. The
  first rotation does the same before it writes the leaf, and gives it another key;
- [the self-removal](#the-self-removal) adds an S3 key to `k8s` and removes it again.

The rotator reaches Ceph over SSH, as `ansible`, to the PVE node that a Ceph VM runs on, and from
there with `sudo -n qm guest exec` into the VM. Keys go in on standard input, never on a command
line. It reaches RGW's admin API on the storage backplane.

### The PVE nodes

Each kind asks the first PVE node that answers where each VM is, by `sudo -n pvesh`:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'from secret_rotator.vmsteps import Pve
pve = Pve()
for name in ("srvceph1", "srvceph2", "srvceph3", "srvk8sdev"):
    print(pve.find(name))'
```

**Reading.**

- Four lines `Guest(name=…, node=…, vmid=…, status=…, uptime=…)`: `srvceph1`, `srvceph2` and
  `srvceph3`, VMs 113, 114 and 115, each `running`; `srvk8sdev`, VM 919 on `pve`, `stopped` while
  dev is off. `uptime` is in seconds, `0` for a stopped VM. On 2026-12-31 the three Ceph VMs ran on
  `pve1`, `pve2` and `pve`. The kinds look the node up at each use, so they may run elsewhere.
- `no PVE node lists the cluster's VMs: on pve it exited 255: …`: the container's SSH to the PVE
  nodes fails at its key, the host CA or the login. `exited 1: sudo: a password is required`: sudo.
  Stop.

### The guest agent

For each Ceph VM in turn, the CLI runs through `sudo -n qm guest exec`, once without standard input.
Then it runs as `cephx.prove` runs it: as the leaf's client, with the leaf's key on standard input
(`--pass-stdin`). Last, Ceph's key for that client is compared with the leaf's, as the mint does:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh; C=prd
check 'import dataclasses
from secret_rotator.vmsteps import Pve
from secret_rotator.kinds.cephx import SITES
from secret_rotator.kinds.cephx.ceph import Ceph
c = os.environ["C"]
leaf, pve = f"shared/{c}/ceph-csi", Pve()
site = SITES[leaf]
user, key = val(f"{leaf}#user_id"), val(f"{leaf}#user_key")
for name in site.guests:
    ceph = Ceph(dataclasses.replace(site, guests=(name,)), pve)
    fsid, proof = ceph.run(["fsid"]).strip(), ceph.authenticates(f"client.{user}", key)
    print(name, fsid, proof, f"client.{user}", ceph.entity(f"client.{user}").key == key)'
```

**Reading.**

- One line per Ceph VM, three on prd: `srvceph<n> <fsid> <fsid> client.k8s True`, the cluster's fsid
  twice. The second is the monitors taking the leaf's key from standard input.
- `no Ceph VM of prd answers: qm guest exec <vmid> on <node> exited …`: the hop failed. Its last
  line names what refused: ssh, sudo (`a password is required`), or qm (an unknown option, no guest
  agent running). Stop.
- `ceph --name client.k8s fsid in srvceph<n> exited 1` with nothing after it: the `read` got no
  standard input, so `--pass-stdin` doesn't pass it through. With a message after it: the monitors
  refuse the leaf's key. Stop.
- `False`: Ceph's `client.k8s` doesn't hold the leaf's key, and the plan's mint would stop before
  any change. Stop, and find which of the two is current.

### The monitors' sessions

The mint first asks every monitor for its client sessions, by client, and names each host by its
address:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh; C=prd
check 'from secret_rotator.vmsteps import Pve
from secret_rotator.kinds.cephx import SITES
from secret_rotator.kinds.cephx.ceph import HOST_VARS, Ceph, where
c = os.environ["C"]
site = SITES[f"shared/{c}/ceph-csi"]
ceph = Ceph(site, Pve())
for entity in site.pair:
    found = ceph.clients(f"client.{entity}")
    print(f"client.{entity}:", found, where(found, HOST_VARS))'
```

**Reading.**

- `client.k8s:` the backplane addresses of the k8s nodes whose pods mount Ceph volumes, on prd some
  of `192.168.188.27` to `.30`, then the same nodes by name, of `srvk8s1` to `srvk8s4`. On
  2026-12-31 they were `srvk8s1` to `srvk8s3`.
- `client.k8s-b: [] []`: no client uses it.
- An address that stays an address among the names: a client from a host that no host_vars name. A
  blocked rotation would name it the same way. Find what it is.
- `client.k8s: [] []` while prd's CSI volumes are mounted: the sessions don't carry the client that
  the check reads, so it would never block. Stop.
- `mon.<name> printed no list of sessions`, or a failing `tell`: every plan would fail at its mint,
  before any change. Stop.

### The import

This one writes. It makes the mint's import and the proof's login, with a new key. Run it only
before the kind's first rotation on that cluster, and while the sessions list no client on
`client.k8s-b`. It refuses to run otherwise:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh; C=prd
check 'import datetime
from secret_rotator.vmsteps import Pve
from secret_rotator.kinds.cephx import SITES
from secret_rotator.kinds.cephx.ceph import Ceph, keyring, new_key
c = os.environ["C"]
leaf = f"shared/{c}/ceph-csi"
site, user = SITES[leaf], val(f"{leaf}#user_id")
ceph, idle = Ceph(site, Pve()), site.other(user, leaf)
if found := ceph.clients(f"client.{idle}"):
    raise SystemExit(f"client.{idle} has clients at {found}: nothing imported")
active = ceph.entity(f"client.{user}")
key = new_key(datetime.datetime.now(datetime.UTC))
ceph.run(["auth", "import", "-i", "-"], keyring(f"client.{idle}", key, active.caps))
imported = ceph.entity(f"client.{idle}")
print(f"client.{idle}", imported.key == key, imported.caps == active.caps, ceph.authenticates(f"client.{idle}", key))'
```

**Reading.**

- `client.k8s-b True True <fsid>`. Ceph took the keyring from standard input, with the AES key that
  the rotator makes and the active client's caps, and the monitors take the new key. On prd, the
  import of 2027-01-01 created `client.k8s-b`. On dev it replaced the key that the converge gave it.
- `ceph auth import -i - in <VM> exited …`: Ceph refuses the keyring, and each plan would fail at
  its mint, its leaf unchanged. On dev this can also be squid refusing an AES key. Stop.
- `False` first: Ceph holds another key than the one imported. `False` second: other caps than the
  active client's. Each plan would fail at its mint after the import, its leaf unchanged. Stop.

### RGW's admin API

Each RGW instance lists the admin user's keys, signed with the leaf's key by the rotator's own
client. Each step of the plan makes that call first:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh; C=prd
check 'from secret_rotator.kinds.rgw_admin import SITES
from secret_rotator.kinds.rgw_admin.rgw import Gateway, Key, Unanswered
c = os.environ["C"]
leaf = f"shared/{c}/ceph-rgw/s3"
site = SITES[leaf]
key = Key(val(f"{leaf}#access_key_id"), val(f"{leaf}#secret_access_key"))
gateway = Gateway(site)
for endpoint in site.endpoints:
    try:
        keys = gateway.admin(endpoint, key).keys(site.uid)
    except Unanswered as e:
        print(endpoint, e.error)
        continue
    print(endpoint, f"{site.uid}: {len(keys)} S3 key(s), the leaf key among them: {key.access in keys}")'
```

**Reading.**

- On prd three lines, `http://192.168.188.24:7480`, `.25` and `.26`, each `k8s: <n> S3 key(s), the
  leaf key among them: True`. A plan removes the leaf's old key alone, so any other key of `k8s`
  stays.
- `HTTP 403: SignatureDoesNotMatch`: RGW computes another signature than the rotator's client. Every
  plan would fail at its mint, before any change. Stop.
- `HTTP 403: InvalidAccessKeyId`, or `False`: RGW doesn't hold the leaf's key as `k8s`'s. Stop.
- `<endpoint> GET …: transport error: …`: srviac doesn't reach that instance. A plan passes over an
  instance that takes no connection, so one down is no stop. All three down is: read why.

### The self-removal

This one writes. It makes the mint's add, then its undo's removal, each signed with the leaf's key:
the admin user removes a key of its own. On 2027-01-01 RGW allowed that, on prd and on dev:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh; C=prd
check 'from secret_rotator.kinds.rgw_admin import SITES
from secret_rotator.kinds.rgw_admin.rgw import Gateway, Key
c = os.environ["C"]
leaf = f"shared/{c}/ceph-rgw/s3"
site = SITES[leaf]
key = Key(val(f"{leaf}#access_key_id"), val(f"{leaf}#secret_access_key"))
admin, before = Gateway(site).user(key)
(added,) = [k.access for k in admin.add_key(site.uid) if k.access not in before]
print("added", added, "at", admin.endpoint, flush=True)
admin.remove_key(site.uid, added)
after = admin.keys(site.uid)
print(f"removed: {added not in after}; the leaf key kept: {key.access in after}")'
```

**Reading.**

- `added <access key id> at http://192.168.188.24:7480`, then `removed: True; the leaf key kept:
  True`. The added key's secret was never printed or stored.
- A traceback from `PUT …/admin/user?key`: RGW refuses the add. Each plan would fail at its mint,
  before any change. Stop.
- A traceback from `DELETE …/admin/user?key` after the `added` line: RGW refuses that the admin user
  removes a key of its own. A plan would then fail at `rgw_admin.delete`, and its rollback at the
  mint's undo, the leaf back on the old key and both keys valid. Don't enable `rgw-admin`: stop.
  Remove the added key by hand, as below.

**The removal by hand**, of a key that a check or a plan left behind. It goes through a Ceph VM's
guest agent, with the pod's own root key to the PVE nodes. The access key id is no secret.
`radosgw-admin` prints the user's keys, their secrets too, so `jq` shows the exit code and the
errors alone. The node and the VM id are those of [the PVE nodes](#the-pve-nodes):

```sh
ssh -i ~/.ssh/id_ed25519_pve root@<node> "qm guest exec <vmid> --timeout 60 -- microceph.radosgw-admin key rm --uid=k8s --key-type=s3 --access-key=<access key id>" \
  | jq '{exitcode: .exitcode, err: .["err-data"]}'
```

**Reading:** `"exitcode": 0`. RGW's admin API then no longer counts the key.

### The Ceph checks on dev

Dev is off by default. A dev plan starts srvk8sdev through its node and shuts it down again. Here
the checks do the same through the rotator's own `Pve`, and dev's checks run while it is up.

**The start**, as `vm.start` sends it, `sudo -n qm start 919`, and what it waits for: dev's
apiserver, dev's Ceph through the guest agent, and dev's RGW:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'import time
from secret_rotator.vmsteps import Pve
from secret_rotator.kinds.cephx import SITES as CEPHX
from secret_rotator.kinds.cephx.ceph import Ceph
from secret_rotator.kinds.rgw_admin import SITES as RGW
from secret_rotator.kinds.rgw_admin.rgw import Gateway
from secret_rotator.devcluster import Dev, connect
pve = Pve()
guest = pve.live(pve.find("srvk8sdev"))
print(guest, flush=True)
if guest.status != "running":
    pve.start(guest)
parts = {"apiserver": lambda: Dev(connect).unanswered(bao),
         "ceph": lambda: Ceph(CEPHX["shared/dev/ceph-csi"], pve).unanswered(),
         "rgw": lambda: Gateway(RGW["shared/dev/ceph-rgw/s3"]).unanswered()}
for _ in range(60):
    left = {name: why for name, ask in parts.items() if (why := ask())}
    if not left:
        break
    time.sleep(10)
print(left or "all three answer")'
```

**Reading.**

- `Guest(name='srvk8sdev', node='pve', vmid=919, status='stopped', uptime=0)`, then `all three
  answer`. `status='running'`: somebody uses srvk8sdev, so leave out the shutdown at the end.
- A traceback from `qm start 919 on pve`: PVE refuses the start, and every dev plan would fail at
  its `vm.start`. Stop.
- A part and why it doesn't answer: a dev plan waits 15 minutes for all three, and past that the
  nightly run skips it. Run the block once more. If the part still doesn't answer, read it before
  you go on.

Then wait until two minutes after the boot, since this block ends at the first answer: [the second restart
of dev's apiserver](#the-second-restart-of-devs-apiserver).

**The converge** of the dev `microceph` role, which declares `client.k8s-b` with `client.k8s`'s
caps:

```sh
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-ceph.yml --limit srvk8sdev
```

**Reading.**

- `changed=0` where `client.k8s-b` is there already, as on 2027-01-01. Where nothing has created it
  yet, `changed` on `Create missing cephx users`, for it alone. That gives it a key that Ceph makes and
  nobody holds, and the import replaces it. Read any other change.
- Host key verification fails: srvk8sdev's SSH host certificate lapsed while it was off. Issue it
  again with `-e reissue_target=srvk8sdev` ([`ssh-host-cert-expiry.md`](ssh-host-cert-expiry.md)),
  then converge again.

**Dev's readers**, with the base kubeconfig's read-only `dev` context:

```sh
kd() { cexec iac kubectl --context dev "$@" </dev/null; }
kd get externalsecrets.external-secrets.io -A -o json | jq -r '.items[] | . as $es
  | [.spec.data[]?.remoteRef.key, (.spec.dataFrom[]?.extract.key // empty)]
  | map(select(startswith("shared/dev/ceph-"))) | unique | select(length > 0)
  | "\($es.metadata.namespace)/\($es.metadata.name) \(join(" "))"'
```

**Reading.**

- Four lines, each ending in `shared/dev/ceph-csi`: `ceph-csi-cephfs-prd/csi-cephfs-secret`,
  `ceph-csi-cephfs-prd/csi-cephfs-secret-user`, `ceph-csi-rbd-prd/csi-rbd-secret` and
  `ceph-csi-rbd-prd/csi-rbd-secret-user`. They are the four that the dev `cephx` plan syncs
  (`DEV_READERS`, SecretRotator `kinds/cephx/ceph.py`).
- Another reader of `shared/dev/ceph-csi`: the dev plan would not sync it. Stop.
- Any reader of `shared/dev/ceph-rgw/s3`: the dev `rgw-admin` plan syncs nothing, and its
  `rgw_admin.delete` would cut that reader off. Stop.

**The dev write token's sync.** One of the four is synced by the step that each `eso.sync … on dev`
is, with the dev write token of the KubeCoder catalog. It first waits until dev takes a write of the
ExternalSecret, which external-secrets' webhook has to answer for, and after a boot that comes later
than the apiserver. The Secret stays as it is, since the leaf is unchanged:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'import datetime, types
from secret_rotator.cluster import Ref
from secret_rotator.devcluster import Dev, DevSync, connect
ctx = types.SimpleNamespace(bao=bao, now=datetime.datetime.now(datetime.UTC), progress=print)
es = Ref("ceph-csi-rbd-prd", "csi-rbd-secret-user")
print(es, DevSync(Dev(connect), es).run(ctx))'
```

**Reading.**

- Perhaps lines with `HTTP 500: …`, one every 10 seconds while the webhook doesn't answer yet, and
  `waiting for ESO to sync it`. Then `ceph-csi-rbd-prd/csi-rbd-secret-user synced, Ready`.
- `dev took no write of ExternalSecret … within 15 min: …`: the webhook didn't answer. A dev `cephx`
  plan would fail at its first dev sync in the same way, and roll back. Read external-secrets' pods
  on dev.
- `HTTP 403` on the patch: dev's `edit` doesn't let `kubecoder-rw` patch ExternalSecrets. A dev
  `cephx` plan would fail at its first dev sync, after its `kv.write`, and roll back. Stop.
- `did not sync within …`: its last answer is ESO's message on dev. Read it.

**The checks again, with `C=dev`:** [the guest agent](#the-guest-agent), [the
sessions](#the-monitors-sessions), [the import](#the-import), [RGW's admin API](#rgws-admin-api) and
[the self-removal](#the-self-removal).

**Reading:** as on prd, with one VM, `srvk8sdev`, and one RGW instance, `http://192.168.188.17`.
`client.k8s: ['10.1.3.3'] ['10.1.3.3']` while dev's pods mount Ceph volumes. That is srvk8sdev: its clients
come from its LAN address, which it has by DHCP, so its host_vars don't name it. A blocked rotation on dev
names it by that address too.

**The shutdown**, as the run makes it after a dev plan that started the VM, `sudo -n qm shutdown 919
--timeout 300 --forceStop 1`:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
check 'from secret_rotator.vmsteps import Pve
pve = Pve()
guest = pve.find("srvk8sdev")
pve.shutdown(guest)
print(pve.live(guest))'
```

**Reading:** within 5 minutes, `Guest(name='srvk8sdev', node='pve', vmid=919, status='stopped',
uptime=0)`. A traceback from `qm shutdown 919 on pve`: a night would leave srvk8sdev running, with
the console line `srvk8sdev is not shut down: …`. The standing card would list it under *VMs left
up*, and every nightly run would try again ([`openbao.md`](openbao.md) §5). Read the traceback, then
shut dev down by hand.

#### The second restart of dev's apiserver

**After a boot, dev's apiserver answers, and then goes away once more.** MicroK8s renews its certificates
twice and restarts the apiserver each time, the second time when the pod network's interface comes up.
On 2027-01-01 `all three answer` came 45 seconds after the boot. From 57 seconds on dev refused every
connection, and after 73 it was back. srvk8sdev's journal has the same for nearly each boot before it: the
second restart between 37 and 77 seconds, for up to 36.

**For a check run by hand,** wait until two minutes after the boot before you go on, and run a check again
that ends in `Connection refused` before that:

```sh
ssh -o BatchMode=yes ansible@srvk8sdev 'sudo journalctl -b --no-pager -u snap.microk8s.daemon-apiserver-kicker | grep Reconfiguring; uptime'
```

**Reading:** `up 2 min` or more, and as a rule two lines `cert change detected. Reconfiguring the
kube-apiserver`.

**A plan waits it out by itself.** Where the plan started the VM, `vm.start` ends once everything it waits
for has answered for 60 seconds without a break, counted anew after each failure, in a run and in a rollback
alike. Its 15 minutes bound the whole wait. A srvk8sdev that somebody else has running is used at its first
answer.

**Seen on 2027-01-01,** in one start through the rotator's own `vm.start`, with the steps of dev's
[`cephx`](#cephx) plan: dev's apiserver answered 34 seconds after the boot, was away from 59 to 75 seconds,
and `vm.start` ended after 146, 72 seconds after the last refused answer. Dev then answered each `GET
/version` for two more minutes.

## `rgw-admin`

Two leaves, `shared/prd/ceph-rgw/s3` and `shared/dev/ceph-rgw/s3`: the S3 key of RGW's admin user
`k8s`. A rotation adds a new key to that user, writes it, syncs, proves it, and removes the old key
last. It runs at night, every 365 days. It restarts nothing: Argo CD's Terraform hook reads its
Secret at each run. A dev plan starts srvk8sdev when it is off, and the run shuts it down again.
Slice 061.

`kinds_enabled` gates the nightly run alone. Run no plan by hand before
[the Ceph checks](#the-ceph-checks) read as they should on both clusters.

### Plan and check

**Seen on 2027-01-01:** both plans read as below, and its checks as they should, on prd and on dev. The
kind can go on once the operator has said yes.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in shared/prd/ceph-rgw/s3 shared/dev/ceph-rgw/s3; do secret-rotator plan $l; done
EOF
```

**Reading:** each `rgw-admin plan of access_key_id, secret_access_key · due: never rotated`.
`cannot be built:`: stop and read it.

- prd: `rgw_admin.mint`, `kv.write`, the `eso.sync` of `argocd-hooks/argocd-hook-credentials`, the
  silent `rgw_admin.prove`, `rgw_admin.delete` and `kv.stamp`.
- dev: `vm.start` (`start srvk8sdev if it is off`) first, then the same steps with no `eso.sync`.

Its checks are [RGW's admin API](#rgws-admin-api) and [the self-removal](#the-self-removal), on both
clusters.

### Before the commit

**Can't be undone, the operator is asked first:** each rotation removes the old S3 key of `k8s`, and
RGW can't restore a removed key.

Run the plans and the check of RGW's admin API again. The keys have no stamp, so the first night
rotates both leaves.

### First night

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── rgw-admin plan of/} p'
```

**Reading:** two plans, each ending in `rotated`, and under dev's `srvk8sdev shut down on pve`. In
each:

- `✓ add a new S3 key to the RGW admin user k8s on prd · added key <id> to k8s`;
- the write of the new pair, and on prd the sync of `argocd-hooks/argocd-hook-credentials`;
- the proof is silent: every instance took the new key;
- `✓ remove the key the leaf held · removed key <old id> of k8s`.

The first live plans prove what the checks could not: the whole plan, in its order. The hook takes
the new pair at its next run. Run [RGW's admin API](#rgws-admin-api) once more with `C=prd`: `the
leaf key among them: True`, with as many keys as before. A shell of the operator's that sourced
`scripts/setup-env.sh` before the rotation holds the removed key: it is sourced again.

### When it fails

- A refused mint fails the plan before its `kv.write`, and nothing changes.
- A failed proof rolls back, and so does a delete that RGW refuses with an `HTTP 4xx`: the leaf
  holds the old key again, synced again, and the mint's undo removes the added key.
- A delete that failed in any other way may have removed the old key: no answer, an `HTTP 5xx`, or a
  check after it that failed. It isn't rolled back: `a removed RGW key cannot be restored`. The leaf
  holds the new key, which the proof took. Take the plan up with `rstart <leaf>` and answer `r`: it
  removes the old key if that still stands, and stamps.
- Where RGW refuses every removal, the mint's undo fails like the delete, which the self-removal
  check rules out. The rollback stops there: the leaf holds the old key, both keys are valid, and on
  prd the hook's Secret still holds the added one, since the syncs come after the undos. Remove the
  added key by hand, as [the self-removal](#the-self-removal) gives it, its id from the mint's line.
  Right after it, go on with `rstart <leaf>` and answer `r` to `[r]etry, [d]etails or e[x]it?`. It
  syncs the Secret and prints `Rolled back: the rotation of access_key_id, secret_access_key is
  undone.` Until then the plan stays in flight, and no night rotates the leaf.

## `cephx`

Two leaves, `shared/prd/ceph-csi` and `shared/dev/ceph-csi`: the Ceph client that the CSI drivers
and Argo CD's Terraform hook log in as. Two clients with the same caps, `client.k8s` and
`client.k8s-b`, take turns. A rotation gives the one the leaf doesn't hold a new key, moves the leaf
onto it, syncs and proves it, and ends no key. It runs at night, every 365 days. It restarts
nothing: CSI reads its Secret at each operation, and the hook at each run. A dev plan starts
srvk8sdev when it is off, and the run shuts it down again. Slice 061.

`kinds_enabled` gates the nightly run alone. Run no plan by hand before
[the Ceph checks](#the-ceph-checks) read as they should on both clusters.

### Plan and check

**Seen on 2027-01-01:** both plans read as below, and its checks as they should, on prd and on dev. The
dev plan waits out [the second restart of dev's apiserver](#the-second-restart-of-devs-apiserver) by
itself. **The kind waits for the operator's yes** alone.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
for l in shared/prd/ceph-csi shared/dev/ceph-csi; do secret-rotator plan $l; done
EOF
```

**Reading:** each `cephx plan of user_id, user_key · due: never rotated`, whose text names
`client.k8s and client.k8s-b`. No rollout and no delete. `cannot be built:`: stop and read it.

- prd: `cephx.mint`, `kv.write`, five `eso.sync`, the silent `cephx.prove` and `kv.stamp`. The syncs
  are of `argocd-hooks/argocd-hook-credentials`, `ceph-csi-cephfs-prd/csi-cephfs-secret`,
  `ceph-csi-cephfs-prd/csi-cephfs-secret-user`, `ceph-csi-rbd-prd/csi-rbd-secret` and
  `ceph-csi-rbd-prd/csi-rbd-secret-user`.
- dev: `vm.start` (`start srvk8sdev if it is off`) first, then `cephx.mint`, `kv.write`, four
  `eso.sync … on dev`, the silent `cephx.prove` and `kv.stamp`. The four are the same CSI names, on
  the dev cluster. The plan names them itself, because no read of dev finds them while it is off.

Its checks are [the guest agent](#the-guest-agent), [the sessions](#the-monitors-sessions) and [the
import](#the-import) on both clusters, and dev's readers and sync.

### Before the commit

**Can't be undone, the operator is asked first:** a rotation replaces the key of the client that the
leaf doesn't hold. The first one finds nobody on `client.k8s-b`. From the second on, the old key of
a client that was in use is gone for good, and a mistake there can shut the cluster out of its
storage.

Run the plans and the sessions again, on prd: `client.k8s-b: [] []`. The keys have no stamp, so the
first night rotates both leaves.

### First night

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── cephx plan of/} p'
for c in prd dev; do bao kv get -mount=kv -field=user_id shared/$c/ceph-csi </dev/null; echo; done
```

**Reading:** two plans, each ending in `rotated`, and under dev's `srvk8sdev shut down on pve`. In
each:

- `✓ give the idle Ceph client on prd a new key · client.k8s-b re-keyed with client.k8s's caps`;
- the write, which moves the leaf to `client.k8s-b`;
- the syncs: on prd the four CSI Secrets and the hook's, on dev dev's four;
- the proof is silent: the monitors took `client.k8s-b`'s new key.

Then `k8s-b` twice. The user name is no secret. Volumes mounted before keep `client.k8s` and its old
key. New mounts and the hook use `client.k8s-b` at once.

So the old key still works after the first night. The second rotation ends it, by hand, once a node
update round has rebooted the nodes: [the second rotation of the Ceph
keys](secret-rotator-post-go-live.md#the-second-rotation-of-the-ceph-keys).

### When it fails

- `the monitors list Ceph clients of client.k8s-b, which the plan would re-key, on <nodes>: …`: the
  rotation is blocked, before any change. How it is cleared, on any night, is in
  [`openbao.md`](openbao.md) §5.
- Any other failure of the mint leaves the leaf as it is.
- A failed sync or proof rolls back: the leaf holds `client.k8s` again, and is synced again.
  `client.k8s-b` keeps its new key, which nobody holds.
- `dev took no write of ExternalSecret … within 15 min: …`: external-secrets' webhook on dev didn't
  answer after the boot. The plan rolls back in the same way.
