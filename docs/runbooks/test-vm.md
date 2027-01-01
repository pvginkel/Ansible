# The test VM `srvk3stest`: build, rebuild, and what waits while it is off

`srvk3stest` is VM 921 on `pve`, always on and a Jenkins agent. A Jenkins job installs k3s and
KubeCoder on it from nothing, by KubeCoder's own install documentation, and takes them off again.
The VM sees the homelab as an outsider's machine would:

- It resolves through public DNS alone. Of the homelab's names it knows two, pinned in `/etc/hosts`:
  `registry` and `jenkins.webathome.org`. Any other name that is missing there is a finding about the
  install, never a third pin.
- What an installer does themselves never comes from this repository: k3s, MetalLB, a registry,
  KubeCoder's sandbox profile, and every file of theirs.

Its settings are in `ansible/inventories/prd/host_vars/srvk3stest.yml` and, for the machine itself,
in `terraform/prd/vms.tf`.

## The addresses that are its own

**`10.1.4.10` to `10.1.4.19` belong to this VM: never give one of them to anything else.** They are
the range for the MetalLB that an install puts on it, in layer 2 mode, so that two Services can
listen on the same port. They answer only while such an install is there, and an address of them
that is silent is not a free one.

The VM's own address is not in that range: dnsmasq reserves it in `10.1.3.0/24`, as for every VM that
Terraform makes. The DHCP pool, `10.1.1.10` to `10.1.1.199`, stays clear of it too. Nothing enforces
the range, so this page is what keeps it free.

## Who runs this

**The sessions of the Pilot project "KubeCoder for others" run this runbook without asking, and
those of no other project do.** They may run `terraform apply` and `ansible-playbook` for this one
VM, and destroy this one VM on `pve` to have Terraform create it again. That is an exception to the
rule that the operator runs both, and it ends at this VM:

- an apply that changes anything else is outside it, and so is a playbook without the limits below;
- `terraform destroy` is outside it. Terraform's `prevent_destroy` stays; the destroying is done on
  `pve`, by [Rebuild](#rebuild).

For a session of any other project this VM is the operator's to apply, like every other machine. The
operator's `IaC/Apply` converges it as any other.

## Before you start

Everything runs in a KubeCoder environment of this repository. Each block stands on its own, so it
can go in a shell that keeps nothing from the one before.

```sh
cd /work/Ansible && git fetch -q origin && git rev-parse HEAD origin/main && git status --short
./scripts/kubecoder-keys.sh
```

**Right:** the same commit twice and no file after it, and then lines that start with `keys:`.

- Two different commits: push what is yours, or take in `origin/main`, before you go on. A tree that
  is behind plans to undo what was applied since. It can also lack the CA that signs the hosts' SSH
  certificates now, and every host then ends in `Host key verification failed.`
- The script puts that CA in `~/.ssh/known_hosts` too, which Terraform reads and Ansible doesn't.

Do steps 2 to 4 in one go, and not across 06:00 or 06:30. The VM fetches and installs its updates at
those hours, and where one went by between the VM's start and its first converge, the converge sets
off that run there and then. If a play stops at apt's lock, run it again.

## Build

### 1. The node in Jenkins

Once. A rebuild skips this step, since the node stays in Jenkins.

```sh
jcurl() { local path=$1; shift; curl -gfsS -K <(printf 'user = "%s:%s"\n' "$JENKINS_USER" "$JENKINS_TOKEN") "$@" "$JENKINS_URL$path"; }
jcurl '/computer/doCreateItem?name=srvk3stest&type=hudson.slaves.DumbSlave' \
  -o /dev/null -w '%{http_code}\n' --data-urlencode json@- <<'JSON'
{"name": "srvk3stest", "type": "hudson.slaves.DumbSlave", "$class": "hudson.slaves.DumbSlave",
 "nodeDescription": "The test VM of KubeCoder's install documentation. Ansible docs/runbooks/test-vm.md",
 "numExecutors": "1", "remoteFS": "/var/lib/jenkins-agent", "labelString": "kubecoder-test", "mode": "EXCLUSIVE",
 "launcher": {"stapler-class": "hudson.slaves.JNLPLauncher", "$class": "hudson.slaves.JNLPLauncher", "webSocket": true},
 "retentionStrategy": {"stapler-class": "hudson.slaves.RetentionStrategy$Always", "$class": "hudson.slaves.RetentionStrategy$Always"},
 "nodeProperties": {"stapler-class-bag": "true"}}
JSON
jcurl /computer/srvk3stest/config.xml | grep -E '<(remoteFS|numExecutors|mode|webSocket|label)>'
```

**Right:** `302`, then:

```
  <remoteFS>/var/lib/jenkins-agent</remoteFS>
  <numExecutors>1</numExecutors>
  <mode>EXCLUSIVE</mode>
    <webSocket>true</webSocket>
  <label>kubecoder-test</label>
```

`EXCLUSIVE` is what keeps out a build that doesn't name the label, and the one executor is what keeps
two tests apart. `400` means that the node is there already. If the five lines are right, go on.

### 2. The VM

Plan it, and save the plan:

```sh
cd /work/Ansible/terraform/prd && cexec iac terraform init -input=false -no-color >/dev/null &&
cexec iac terraform plan -input=false -no-color -out=/tmp/srvk3stest.tfplan \
  -target='module.vm["srvk3stest"]' \
  -target='proxmox_virtual_environment_file.cloud_init["srvk3stest"]' \
  -target='tls_private_key.host_ed25519["srvk3stest"]'
```

Read it before you go on. **Right:** these four and no other, and a warning that resource targeting
is in effect:

```
  # proxmox_virtual_environment_file.cloud_init["srvk3stest"] will be created
  # tls_private_key.host_ed25519["srvk3stest"] will be created
  # module.vm["srvk3stest"].homelab_dns_reservation.this[0] will be created
  # module.vm["srvk3stest"].proxmox_virtual_environment_vm.this will be created

Plan: 4 to add, 0 to change, 0 to destroy.
```

The three targets leave out whatever else waits in `terraform/prd`, which isn't yours to apply. All
three are needed: with the module's alone, Terraform takes along each change that waits in another
VM's first-boot snippet. If the plan has anything that isn't `srvk3stest`'s, don't apply it.

Then apply that plan, which takes a few minutes, and delete it, since it holds secrets:

```sh
cd /work/Ansible/terraform/prd
cexec iac ssh-agent sh -c 'ssh-add -q ~/.ssh/id_ed25519_pve && terraform apply -input=false -no-color /tmp/srvk3stest.tfplan'
rm -f /tmp/srvk3stest.tfplan
```

**Right:** `Apply complete! Resources: 4 added, 0 changed, 0 destroyed.` The agent is there for the
first-boot snippet: Terraform uploads it over SSH, with a key from an agent and from nowhere else.

Terraform returns before the first boot is over, and until then the VM still has the homelab's
resolvers. So wait for its end, and read what it left:

```sh
ssh root@pve 'qm guest exec 921 --timeout 900 -- cloud-init status --wait'
ssh root@pve 'qm guest exec 921 -- grep -E "^(nameserver|search)" /run/systemd/resolve/resolv.conf'
```

**Right:** `"exitcode" : 0` with `status: done`, and then the two public resolvers and no search
domain: `"nameserver 8.8.8.8\nnameserver 8.8.4.4\nsearch .\n"`.

### 3. The certificate, and everything else

```sh
cd /work/Ansible/ansible
cexec iac poetry run ansible-playbook playbooks/reissue-host-cert.yml -e reissue_target=srvk3stest
```

**Right:** `failed=0` and `unreachable=0` for both `localhost` and `srvk3stest`. This is the first
connection, and it is checked against the host key in Terraform's output: nothing here accepts a key
it doesn't know. `reissue_target` is the limit. A `--limit` would skip the play on `localhost`, which
pins that key.

```sh
cd /work/Ansible/ansible
cexec iac poetry run ansible-playbook playbooks/site.yml --limit srvk3stest
```

**Right:** `unreachable=0 failed=0`, with many tasks changed. Run the same again: `changed=0`.

### 4. The node's secret

Jenkins made it with the node. It goes straight into the VM's file, past every command line and every
output:

```sh
jcurl() { local path=$1; shift; curl -gfsS -K <(printf 'user = "%s:%s"\n' "$JENKINS_USER" "$JENKINS_TOKEN") "$@" "$JENKINS_URL$path"; }
(
  secret=$(jcurl /computer/srvk3stest/jenkins-agent.jnlp \
    | sed -n 's/.*<application-desc[^>]*><argument>\([0-9a-f]\{64\}\)<.*/\1/p')
  [ ${#secret} = 64 ] || { echo "no secret in Jenkins' answer: nothing written" >&2; exit 1; }
  printf %s "$secret" | ssh ansible@srvk3stest 'sudo sh -c "umask 077 && cat > /etc/jenkins-agent/secret"'
)
ssh ansible@srvk3stest 'sudo stat -c "%U %a %s" /etc/jenkins-agent/secret'
```

**Right:** `root 600 64`. Never run it with `set -x`, which prints the secret.

The agent starts by itself within a minute. Until then `journalctl -u jenkins-agent` on the VM says
`/etc/jenkins-agent/secret is missing or empty.` Then:

```sh
jcurl() { local path=$1; shift; curl -gfsS -K <(printf 'user = "%s:%s"\n' "$JENKINS_USER" "$JENKINS_TOKEN") "$@" "$JENKINS_URL$path"; }
jcurl '/computer/srvk3stest/api/json?tree=displayName,offline,numExecutors,assignedLabels[name]'
```

**Right:** `"offline":false`, `"numExecutors":1` and the labels `kubecoder-test` and `srvk3stest`, the
second being the node's own name.

If you replace the file under an agent that runs, restart it: `ssh ansible@srvk3stest 'sudo systemctl
restart jenkins-agent'`. It keeps the secret it started with, and tries a wrong one forever.

## Rebuild

For a VM that a test left in a bad state, a first boot that came out wrong, or a create that failed
halfway. Everything on the VM goes. Its node in Jenkins stays, and with it the node's secret, and so
do its address and its host key.

First do [Before you start](#before-you-start), and see that no build runs on the VM:

```sh
jcurl() { local path=$1; shift; curl -gfsS -K <(printf 'user = "%s:%s"\n' "$JENKINS_USER" "$JENKINS_TOKEN") "$@" "$JENKINS_URL$path"; }
jcurl '/computer/srvk3stest/api/json?tree=idle'
```

**Right:** `"idle":true`.

Then destroy it on `pve`. This reads the VM's number and name there first, and destroys nothing unless
921 is `srvk3stest` and `srvk3stest` is 921. Run it whole, as it stands:

```sh
ssh root@pve bash -s <<'EOF'
set -euo pipefail
found=$(qm list | awk '$1 == 921 || $2 == "srvk3stest" { print $1, $2 }')
if [ "$found" != "921 srvk3stest" ]; then
  echo "STOPPED, nothing destroyed. pve has: ${found:-neither VM 921 nor a srvk3stest}"
  exit 1
fi
[ "$(qm status 921)" = "status: stopped" ] || qm stop 921
qm destroy 921
echo "destroyed: $found"
EOF
```

**Right:** `destroyed: 921 srvk3stest` as the last line. `STOPPED` with neither of the two there means
that a failed create left nothing to destroy, so go on. At any other `STOPPED`, find out what `pve`
has there and why, and don't work round the check.

Last, do steps [2](#2-the-vm), [3](#3-the-certificate-and-everything-else) and
[4](#4-the-nodes-secret) of the build. The plan of step 2 is a smaller one this time:

```
  # module.vm["srvk3stest"].proxmox_virtual_environment_vm.this will be created

Plan: 1 to add, 0 to change, 0 to destroy.
```

`proxmox_virtual_environment_file.cloud_init["srvk3stest"] must be replaced` can stand beside it, and
then it is `2 to add, 0 to change, 1 to destroy`. That is this VM's own first-boot snippet, which
changes with every rotation of the Ansible key. After a create that failed, what it had not made yet
is in the plan too.

## While it is switched off

The operator shuts it down before starting wrkmariska: with both on, and srvk8sdev too, `pve` keeps
about 1.5 GiB of memory with its swap full. Nothing switches it off or on by itself, and after a
restart of `pve` it comes up again.

Until it is on again, every job that counts on a managed host to answer stumbles over it:

- **`IaC/Scheduled Drift`**, daily after 11:00, is red, at `Check Ansible drift (site)`. Its other
  checks still run.
- **`IaC/Apply`** is red and stops at its site stage. The Terraform apply is done by then, and
  `site.yml` on the other hosts, but the OpenBao hosts and the k8s clusters aren't converged.
- **`IaC/Scheduled Certs`**, on Fridays, is red, at `Renew host certs (excl. k8s dev)`. Every other
  host still gets its certificates.
- **The rotation of the Ansible key** waits, for every host: SecretRotator skips it on a night when one
  of them doesn't answer, and tries again the next.
- Builds that name `kubecoder-test` wait in Jenkins' queue.

Once it is on again the agent connects by itself. Its SSH host certificate is the one thing that can
lapse: it lasts 47 days, and is renewed in its last 14. So after more than a week off, Ansible can get
`Certificate invalid: expired` from it. The first command of
[step 3](#3-the-certificate-and-everything-else) issues a new one.

## When it goes wrong

- **The apply ends in `ssh: no authorities for hostname`**: `~/.ssh/known_hosts` lacks the CA. Run
  `./scripts/kubecoder-keys.sh`, then plan and apply again. Terraform keeps what it had made by then.
- **The apply fails with the VM half made, or the first boot never ends.** Terraform has the VM as
  tainted, and every later plan, the daily drift check's too, ends in `Error: Instance cannot be
  destroyed`. Read why first: `ssh root@pve 'qm guest exec 921 -- tail -n 50
  /var/log/cloud-init-output.log'`, or the VM's console in Proxmox where the guest agent doesn't answer.
  Then [rebuild](#rebuild) it.
- **`Host key verification failed.` at `reissue-host-cert.yml`**: the VM's key isn't the one in
  Terraform's output. Don't accept it by hand. A VM that came from another state is rebuilt.
- **The node stays offline**: `ssh ansible@srvk3stest 'sudo journalctl -u jenkins-agent -n 50
  --no-pager'` says whether the secret is missing, refused, or Jenkins out of reach.
