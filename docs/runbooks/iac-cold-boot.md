# IaC agent cold-boot runbook

When to use this runbook: OpenBao is down, and `iac` on srviac has to run all the same, to bring
OpenBao back or to work on the rest of the estate.

Every `iac` container resolves the `!bao` references in srviac's `/etc/iac/secrets.yaml` against
OpenBao at its start. When OpenBao is down it doesn't start, by design. The way around it is a
backup. Every run of SecretRotator ends by uploading that file with each reference's value in its
place. You decrypt the newest one, put it in the place of srviac's file, do the recovery, and put
the file with the references back.

- **What you need:** your own login to Google Drive, and the backups' age key from RoboForm. The
  backup holds every other value.
- **What has to be up: the registry.** `iac` pulls its image from `registry:5000` at every start,
  also when srviac has the image, and the registry runs on the prd cluster. Step 2 shows whether it
  answers, before any secret goes onto srviac's disk. Where it doesn't, this runbook can't start
  `iac`: go to [The registry doesn't answer](#the-registry-doesnt-answer).
- **srviac is lost too:** start at [srviac is lost](#srviac-is-lost-and-its-file-with-it).

Design context: "Runtime secrets — IaC agent resolver" in
[`/work/AnsibleSpecs/decisions.md`](../../../AnsibleSpecs/decisions.md) and
[`iac-secrets-resolver.md`](../../../AnsibleSpecs/slices/completed/iac-secrets-resolver.md).

## Before the rotator's first run

Until SecretRotator has run on srviac once, there is no such backup. Then every value is put into the
file by hand, as [this page had it before](https://github.com/pvginkel/Ansible/tree/9b1813244c791a7bcab642a03d57b38701dcb0ff/docs/runbooks/iac-cold-boot.md).
Section 7 of [the go-live](secret-rotator-go-live.md#7--iacscheduled-secret-rotation) takes this
passage out once the first backup is there.

## 1 — Decrypt the newest backup

All commands of this page run in one bash shell on the machine you work from, not on srviac: wrkdev,
or a KubeCoder environment for Ansible that still runs. It needs `age`, `ssh` and Python's YAML
(`sudo apt install age python3-yaml`). In a KubeCoder environment `age` is in the sidecar: give the
shell `age() { cexec iac age "$@"; }` first, and keep the download under `/work/scratch`.

Download the newest `<UTC time>_secrets.yaml.age` from the folder `Homelab Backups/srviac-secrets` on
Google Drive, not the `.metadata.json` beside it. Then paste this, with the download's path, and the
age key at the prompt:

```bash
file=~/Downloads/<UTC time>_secrets.yaml.age
```

```bash
read -rsp 'The line AGE-SECRET-KEY-1... of the age key: ' age_key; echo
plain() { printf '%s\n' "$age_key" | age -d -i - "$file"; }
lib='
import json, os, subprocess, sys, yaml
sys.excepthook = lambda kind, *_: print("stop:", kind.__name__, file=sys.stderr)
def entries(text):
    top = {key.value: value.value for key, value in yaml.compose(text).value}
    rows = [{key.value: value for key, value in row.value} for row in top["env"] + top["files"]]
    return {(row.get("name") or row["path"]).value: row.get("value") or row["content"] for row in rows}
'
value() { plain | python3 -I -c "$lib"'print(entries(sys.stdin.read())[sys.argv[1]].value)' "$1"; }
plain | python3 -I -c "$lib"'print(len(entries(sys.stdin.read())), "entries")'
```

`plain` is the decrypted file and `value <name>` one value of it, both only ever on a pipe. An error
of the Python here is printed as its type alone, because its text can quote the file.

**Reading:** the number of entries, some two dozen. `no identity matched any of the recipients`: that
is not the backups' age key.

**What the backup can miss:** a rotation made after the time in its name, by a run whose backup failed
or that was cut off before it. Nothing reports the second case, so look at what ran since: the nightly
builds of `IaC/Scheduled Secret Rotation` in Jenkins, and the plans run by hand.
[`openbao.md`](openbao.md#3--whole-cluster-loss) §3 step 8 has how. Most often that is nothing. Else:

- **The Ansible key:** step 3 takes care of it.
- **`TF_VAR_dns_reservation_token` and `TF_VAR_backup_server_token`,** which the nightly run renews: the
  cluster keeps the new ones while OpenBao is down, in the Secrets `dnsmasq-prd/management-api-auth`
  (`token`) and `storage-prd/storage-backup-server` (`management_token`).
- **`TF_VAR_proxmox_password`:** the operator alone renews it, and has the new one from that run.

**The login to srviac.** Every command there goes through `on`:

```bash
on() { ssh -o IdentitiesOnly=no ansible@srviac "sudo $1"; }
on true </dev/null && echo "logged in"
```

**Reading:** `logged in`. Without it, this machine has no Ansible key, or an old one. Take the
backup's into an SSH agent, and try again:

```bash
eval "$(ssh-agent)"; value /root/.ssh/id_ed25519_ansible | ssh-add -
```

If srviac refuses that one too, the key was rotated after the backup. Log in as `pvginkel`, with your
own key. Its sudo asks for a password, which goes ahead of the file on the same pipe:

```bash
read -rsp 'The sudo password of pvginkel on srviac: ' pw; echo
on() { { printf '%s\n' "$pw"; cat; } | ssh pvginkel@srviac "sudo -kSp '' $1"; }
```

## 2 — See that the registry answers

```bash
on 'docker pull -q registry:5000/iac:latest' </dev/null
```

**Reading:** `registry:5000/iac:latest`. An error, or nothing within a minute: the registry is down,
or the cluster's DNS that names it. The backup stays off srviac. Go to
[The registry doesn't answer](#the-registry-doesnt-answer).

## 3 — Put the backup in the place of srviac's file

```bash
place='
FILE, KEPT = "/etc/iac/secrets.yaml", "/etc/iac/secrets.yaml.pre-cold-boot"
COPY, NAME = "/var/lib/iac/ansible-ssh-key/id_ed25519_ansible", "/root/.ssh/id_ed25519_ansible"
def public(key):
    return subprocess.run(["ssh-keygen", "-y", "-f", "/dev/stdin"], input=key, text=True,
                          check=True, capture_output=True).stdout.split()[1]
new = sys.stdin.read()
got = entries(new)
key, which = got[NAME], "the one of the backup, and srviac has no copy to compare it with"
if os.path.exists(COPY):
    copy, which = open(COPY).read(), "the same in the backup and in the copy on srviac"
    if public(copy) != public(key.value):
        new = new[:key.start_mark.index] + json.dumps(copy) + new[key.end_mark.index:]
        which = "the copy on srviac, since the backup has another"
old = entries(open(KEPT if os.path.exists(KEPT) else FILE).read())
references = sum(node.tag == "!bao" for node in old.values())
if not references:
    sys.exit("stop: the file on srviac has no reference")
if not os.path.exists(KEPT):
    os.rename(FILE, KEPT)
with open(os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
    f.write(new)
print("kept:", KEPT, "with", references, "references")
print("the Ansible key:", which)
print("in place:", len(got), "entries, without", *(old.keys() - got.keys() or ["none"]))
'
plain | on "python3 -I -c '$lib$place'"
```

What it does on srviac:

- It keeps the file with the references as `/etc/iac/secrets.yaml.pre-cold-boot`.
- It compares the public half of the backup's Ansible key with that of srviac's own copy,
  `/var/lib/iac/ansible-ssh-key/id_ed25519_ansible`. Each rotation switches that copy with the key,
  so where the two differ, the copy is the key the hosts take, and it goes into the file.
- It writes the file to `/etc/iac/secrets.yaml`, root's, `0600`. That is the one place where it is in
  plain text, until step 5.

**Reading,** three lines:

- `kept: … with <n> references`. Note the number for step 5.
- `the Ansible key: the same in the backup and in the copy on srviac`, or `the copy on srviac, since
  the backup has another`. Both are right. `srviac has no copy`: see
  [Is it the current Ansible key?](#is-it-the-current-ansible-key)
- `in place: <n> entries, without none`. A name in place of `none`: the pipe was cut, or the entry came
  into srviac's file after the backup. Run the block again. A name that stays is an entry that `iac`
  runs without.

`stop: …` changed nothing. `stop: FileNotFoundError` means that srviac has no such file, and
`the file on srviac has no reference` that an earlier cold boot's was never taken out. For both, first
make one [with the references](#srviac-is-lost-and-its-file-with-it). Any other: what arrived is not
the whole file, so run the block again.

## 4 — Start `iac` and recover

```bash
on 'iac -c true' </dev/null; echo "exit $?"
```

**Reading:** `exit 0`. From here `iac` on srviac works as ever. It asks OpenBao for nothing while this
file is in place, so that it starts says nothing about OpenBao.

- **OpenBao itself:** [`openbao.md`](openbao.md) §2 for one lost node, §3 for the whole cluster. Its
  lapsed certificate: [`internal-tls-expiry.md`](internal-tls-expiry.md).
- **The workloads that read OpenBao** keep what they have
  ([`openbao.md`](openbao.md#eso-external-secrets-operator), § ESO). Bringing OpenBao back mends them.

## 5 — Put the file with the references back

As soon as OpenBao answers. In a whole-cluster recovery that is at step 6 of
[`openbao.md`](openbao.md#3--whole-cluster-loss) §3, which has to see srviac log in.

The dot in `.bao` stands for the `!`, which an interactive bash would expand:

```bash
on "sh -c 'cd /etc/iac && mv secrets.yaml.pre-cold-boot secrets.yaml && ls -l && grep -c \"^[^#]*: .bao \" secrets.yaml'" </dev/null
on 'iac -c true' </dev/null; echo "exit $?"
```

**Reading.**

- Two files, `secrets.example.yaml` and `secrets.yaml`, both `-rw------- 1 root root`. No
  `secrets.yaml.pre-cold-boot` is left.
- The number of references from step 3. They are back.
- `exit 0`: srviac logged in to OpenBao and resolved every one of them. `OpenBao AppRole login failed`
  after a restore: OpenBao came back with an older secret_id than srviac has. Step 6 of `openbao.md` §3
  gives srviac a new one.

After a restore, don't start an `iac` run that logs in as `ansible` before the key check at the start
of step 8 there. OpenBao can have come back with an Ansible key that the hosts no longer take.

Then forget the age key, `unset age_key pw`. srviac's disk had every value in plain text until now. If
that was for days, or somebody else had root there, rotate what the references name.

## The registry doesn't answer

The backup stays off srviac, since `iac` wouldn't start on it. There are two ways on:

- **Bring the registry back first,** which needs neither `iac` nor OpenBao: steps 4 to 6 of
  [`cold-boot.md`](cold-boot.md#order-and-checks), Kubernetes, the registry and DNS. Then go on at
  step 2.
- **Work from the workstation,** set up as
  [`operator-workstation.md`](operator-workstation.md) says, with Terraform and Ansible from the
  checkout. What they would take from OpenBao comes out of the backup. From the checkout:

  ```bash
  (umask 077; value /root/.ssh/id_ed25519_ansible >~/.ssh/id_ed25519_ansible
    value /etc/iac/ansible_vault_pass >ansible/.vault_pass)
  export ANSIBLE_VAULT_PASSWORD_FILE=$PWD/ansible/.vault_pass
  for v in TF_VAR_proxmox_{endpoint,username,insecure,password} TF_VAR_dns_reservation_{url,token} \
      TF_VAR_backup_server_{url,token} SOPS_AGE_KEY; do export "$v=$(value "$v")"; done
  export GITHUB_TOKEN=$(value GIT_API_TOKEN)
  ```

  `scripts/tf-backend.sh` then starts Terraform's state backend with the last two.

### Is it the current Ansible key?

For when srviac's copy is out of reach, or there is none. `ansible.pub` on `main` is the public half of
the current key:

```bash
value /root/.ssh/id_ed25519_ansible | ssh-keygen -y -f /dev/stdin
curl -fsS https://raw.githubusercontent.com/pvginkel/Ansible/main/ansible/roles/bootstrap/files/ansible.pub
```

**Reading:** the same key, the `AAAA…` field, in both: it is the current one. Two keys: it was
rotated after the backup. The current one is then in the cluster's Secret
`kubecoder-prd/kubecoder-secret-catalog` (`ssh-key-ansible`), and in `~/.ssh/id_ed25519_ansible` of
any running KubeCoder environment for Ansible. Give srviac that one as its own copy, and run the
block of step 3 again, which takes it from there:

```bash
on "sh -c 'umask 077; cat >/var/lib/iac/ansible-ssh-key/id_ed25519_ansible'" <~/.ssh/id_ed25519_ansible
```

Without either, the way in to the hosts is the account `pvginkel`.

## srviac is lost, and its file with it

Rebuild srviac from the workstation, as [`iac-agent.md`](iac-agent.md#rebuild-srviac-from-scratch)
says. While OpenBao is down, the workstation takes its values
[from the backup](#the-registry-doesnt-answer). The role stops at the missing `secrets.yaml`, and has
put `/etc/iac/secrets.example.yaml` there. Then do step 1, and make the file with the references: the
references come from the example, and the literals from the backup.

```bash
refer='
FILE, EXAMPLE = "/etc/iac/secrets.yaml", "/etc/iac/secrets.example.yaml"
if os.path.exists(FILE) and any(node.tag == "!bao" for node in entries(open(FILE).read()).values()):
    sys.exit("stop: srviac has a file with references")
text = sys.stdin.read()
got, example = entries(text), entries(open(EXAMPLE).read())
back = {name: node for name, node in got.items() if name in example and example[name].tag == "!bao"}
for name, node in sorted(back.items(), key=lambda item: -item[1].start_mark.index):
    text = text[:node.start_mark.index] + "!bao " + example[name].value + text[node.end_mark.index:]
with open(os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
    f.write(text)
print("references:", len(back), "of", sum(node.tag == "!bao" for node in example.values()), "in the example")
print("values that the example does not know:", *(sorted(got.keys() - example.keys()) or ["none"]))
'
plain | on "python3 -I -c '$lib$refer'"
```

**Reading:**

- `references: <n> of <n> in the example`, twice the same number. A lower first one: the backup has no
  entry for a reference that came into the example after it.
- `values that the example does not know: none`. A name there is an entry that only srviac had, and its
  value is in the file in plain text now. If OpenBao holds it, put its reference in by hand, as
  `!bao kv/<leaf>#<key>`.

Then converge srviac again, which starts its Jenkins agent. While OpenBao is still down, go on with
step 2: this file is the one that step 3 keeps.

The new srviac has no copy of the Ansible key of its own. Compare the backup's
[with `ansible.pub`](#is-it-the-current-ansible-key).

## What can go wrong

- **You forget step 5.** `iac` runs on with the backup's values, and each rotation from then on makes
  one of them stale. Every run of SecretRotator then says it: `backup: the rendered secrets.yaml is not
  uploaded: /etc/iac/secrets.yaml has no !bao reference: it is a cold boot's, still in place of the file
  with the references`, on its output and in Telegram.
- **A container keeps the file it started with.** Each `iac` has `/etc/iac/secrets.yaml` mounted as it
  was at its start. An `iac` shell that was open during step 3 or 5 doesn't see the change: start a new
  one.

## Pre-flight checklist

Before the next time you might need this runbook:

- [ ] The backups' age key is in RoboForm.
- [ ] `srviac-secrets` has a file from last night. `BackupOverdue` fires when two nights are missing
      ([`backup-freshness.md`](backup-freshness.md)).
- [ ] The machine you would work from has `age` and Python's YAML, and its login to srviac works, as
      `ansible` or as `pvginkel`.
