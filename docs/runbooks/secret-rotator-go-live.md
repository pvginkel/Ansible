# SecretRotator go-live (slice 045)

This runbook brings SecretRotator up on srviac: its credentials, its annotations and its nightly
job in dry run, a week of dry run, and then live, one kind of secret at a time.

It is one of four:

| Runbook | What it holds |
| --- | --- |
| [`secret-rotator-pre-go-live.md`](secret-rotator-pre-go-live.md) | What is done before section 1 |
| This one | How an agent runs a step, sections 1 to 7, the dry-run week, and how a kind goes on |
| [`secret-rotator-kinds.md`](secret-rotator-kinds.md) | Each kind: its preparation, plan and check, its first night, how it fails |
| [`secret-rotator-post-go-live.md`](secret-rotator-post-go-live.md) | What comes after the last kind |

Behind them: [`secret-rotation/design.md`](../../../AnsibleSpecs/secret-rotation/design.md) and
[`catalog.md`](../../../AnsibleSpecs/secret-rotation/catalog.md), and [`openbao.md`](openbao.md) §5,
rotation as the rotator does it.

- [Who does what](#who-does-what)
- [How an agent runs a step](#how-an-agent-runs-a-step)
- [Before section 1](#before-section-1)
- [1 — The `rotator` AppRole](#1--the-rotator-approle-and-kviacrotator-approle)
- [2 — The ServiceAccount](#2--the-serviceaccount-and-kviacrotator-k8s-token)
- [3 — srviac's `secrets.yaml` entries](#3--srviacs-secretsyaml-entries)
- [4 — The Telegram bot and its chat](#4--the-telegram-bot-and-its-chat)
- [5 — The other hand-made tokens](#5--the-other-hand-made-tokens)
- [W1 — jenkins-mcp's header becomes a template](#w1--jenkins-mcps-header-becomes-a-template)
- [6 — The annotations, and the first stamps](#6--the-annotations-and-the-first-stamps)
- [7 — `IaC/Scheduled Secret Rotation`](#7--iacscheduled-secret-rotation)
- [The dry-run week](#the-dry-run-week)
- [Going live](#going-live)

**Where it stands.** Sections 1 to 7 and W1 were done on 2027-01-01. Each has its own note, and none of
their blocks is run again. The rotator runs every night at 05:30 UTC, in dry run.

- **The operator has no step left in these sections.** Their last one, the opening of [the first
  file](#7--iacscheduled-secret-rotation) with their own age key, was done on 2027-01-01.
- **Next is [the dry-run week](#the-dry-run-week).** Its first night, 2027-01-02, wasn't clean, so the
  seven run from 2027-01-03 to 2027-01-09 at the earliest. Its seven preparations are done. What some
  kinds still wait for is in [§ The order](#the-order).
- **Nothing more has to be prepared for `ssh-key`.** The operator renewed their Linux password on
  2027-01-01, so their account on srvvault1 to 3 has one again. Left are their yes, and what is read on
  the day of its commit: [`ssh-key`, Before the commit](secret-rotator-kinds.md#before-the-commit).

## Who does what

**Agents run these steps.** That holds for this project alone, by the operator's ruling
https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D1: playbooks, Terraform, OpenBao
writes, and passing a secret from one place to another unseen. Ansible's `CLAUDE.md` keeps its own
rules for all other work.

**The operator's** steps carry that mark, with what they do and what they report. In this runbook
none is left that must be done. Their sitting of 2026-12-31 made the tokens and the Keycloak
clients. On 2027-01-01 they entered their Linux password in OpenBao and renewed it, and opened the
first backup of [section 7](#7--iacscheduled-secret-rotation).
Theirs again are a token that turns out wrong (sections 4 and 5), the few steps marked in
the other three runbooks, and always the promotion of KubeCoder: only the operator runs
`KubeCoder/Promote-PRD`.

**Can't be undone, the operator is asked first,** marks these, whatever else an agent may do by
itself. One question covers all that is due at that moment. The operator said yes to the first three on
2027-01-01, https://pilot.ginbov.nl/projects/secret-rotation/items/150, and they are done:

- [section 4](#4--the-telegram-bot-and-its-chat): the chat's id, published in a public repository;
- [W1](#w1--jenkins-mcps-header-becomes-a-template): jenkins-mcp's stored header, removed;
- [section 6](#6--the-annotations-and-the-first-stamps): the old annotations and notes, removed;
- a kind that goes on: what it ends at its rotations, every time from then on. The operator's answer
  to https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D4 covers it: sixteen of the 21
  switches go on after a clean night without a question, and five are asked first
  ([§ The order](#the-order)). `operator-password` came after that answer. It isn't asked first: no
  night starts its plan, so switching it on ends nothing.

## How an agent runs a step

**The helpers** are in [`scripts/rotator-agent.sh`](../../scripts/rotator-agent.sh). A shell keeps
nothing between two calls, so each block of these runbooks that uses one starts by sourcing it, which
also logs in to OpenBao:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
```

| Helper | What it does |
| --- | --- |
| `bao …` | OpenBao's CLI. Give a command that reads no stdin `</dev/null` |
| `k …` | `kubectl` on prd, with write access |
| `jcurl <path> [curl options]` | Jenkins, the login off the command line |
| `night [build]` | The console of a nightly run, without the time before each line |
| `srviac '<command>'` | One command in srviac's `iac` container |
| `check '<python>'` | One snippet there, logged in to OpenBao as the rotator. `val("<leaf>#<key>")` is a key's value, which a snippet never prints |
| `iacsh <<'EOF'` | A whole script in one such container, with `check` in it. `C=dev` before `check` or `iacsh` names the cluster, prd without it |
| `stamp <leaf> <key>` | Stamps the key with the day its leaf's current version was written |
| `rstart`, `rwait`, `rsee`, `rsend`, `rend` | A plan run by hand, below |

Every `secret-rotator` command that reaches OpenBao runs on srviac, because the rotator's AppRole is
bound to srviac's address.

**Rules.**

- **No secret on a screen, on a command line, or in a file outside tmpfs.** A value goes from one
  command to the next on stdin. tmpfs is `/dev/shm`, in the pod, where its `iac` sidecar shares it,
  and in srviac's container; `/tmp` is not. Never run `env`, `printenv`, `set` or `export -p`, not
  even cut down to the names: an Ansible environment holds private keys as variables. `compgen -e`
  prints the names alone.
- **A write is checked by its version:** the `version` that `bao kv put` or `patch` answers, or
  `bao kv metadata get`. It is never read back. The names of a leaf's keys come without values from
  `bao read -format=json kv/subkeys/<leaf> </dev/null | jq -c '.data.subkeys | keys'`.
- **A pipe that ends in `bao kv put` stores what it gets,** also when its source failed. So a value
  goes through a variable that is tested first, as the steps have it.
- **A reading must hold before the next step starts.** Where a step gives no other way out, one that
  doesn't hold stops the work: read why, mend it or put it to the operator. A command that proves
  wrong is corrected in the runbook in the same work.
- **What takes longer than the shell allows runs in the background:** every playbook, a build with
  what it triggers, a plan by hand, a night.
- **A push that deploys is followed** with `track_build.py`, in the background: `track_build.py
  <job> --hash <sha>` for a build and what it starts, `track_build.py --deploy <Repo> main <sha>` for
  a deploy repo's commit that no build follows.
- **The merge of an old branch is not followed with `--deploy`.** It compares a merge with the branch
  too, so it waits for every app that `main` changed since the branch was cut, and exits 7 with `Argo CD
  had not seen the commit on …`. Wait for the one app, `<sha>` the last commit that was pushed:

  ```sh
  cd /work/Ansible && . scripts/rotator-agent.sh
  for c in syncResult.revision=<sha> phase=Succeeded; do
    k -n argocd-prd wait application/<app> --for=jsonpath="{.status.operationState.${c%=*}}=${c#*=}" --timeout=10m; done
  ```

**A plan run by hand,** `secret-rotator run <leaf>`, asks before it starts and when it fails. An agent
runs it in a tmux session on srviac, which outlives the agent's own environment:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart <leaf>   # starts it; one at a time
rwait           # ASKS: <prompt>, ENDED exit=<n>, STILL RUNNING or NO SESSION
rsee            # everything it printed
```

Read what `rwait` names, answer it with `rsend <answer>`, and wait again. After `ENDED`, `rend` closes
the session.

| It asks | Answer |
| --- | --- |
| `Which plan? [1-<n>, ⏎ for none]` | the plan's number in the list it printed |
| `Start it? [y/N]` | `y`, once its steps are the ones the runbook gives |
| `[r]etry, [a]bort, [d]etails or e[x]it?` | `d` first. Then `r` once the cause is gone, or `a` and `y` to roll back |
| `[r]esume, [a]bort or e[x]it?` | `r`: a plan left in flight goes on |
| `Is <holder> gone? Break its lock?` | `y` only when that holder runs nowhere. It names its container: `<command> on <id>, pid <n>`. It is gone when `on_srviac 'sudo docker ps -q' </dev/null` doesn't list that `<id>`. This run's own container is always in that list |
| `[r]eveal, [d]one, …` | never `r`, which here shows a secret. `d` once the step's work is done |

- **Done** is the line `Done: <keys> of <leaf> rotated.` The exit code doesn't tell: it is 0 for a
  plan rolled back, cancelled or left in flight too.
- **Its backup** comes after that, and `ENDED` after the backup. It is two lines, `backup: the OpenBao
  snapshot is uploaded by <node> (…)` and `backup: the rendered secrets.yaml is uploaded as
  srviac-secrets/<time>_secrets.yaml.age`. One that reads `is not uploaded: <why>` has failed, which
  Telegram says too and the exit code doesn't. The plan's rotation stands. Mend the cause: the next run
  takes the backup, and until then the newest one misses this rotation. A plan that wasn't started takes
  no backup.
- **A plan that restarts KubeCoder's controller** may restart the environment the agent works in.
  Queue a resume nudge first (`queue_resume_nudge`), and call `rwait` again after the resume.
- **While a plan runs, and while it waits at a step of the operator's, it holds the rotator's
  lock.** A nightly run that starts then, at 05:30 UTC, rotates nothing and takes its backup alone.
- **At `Start it?`, `[r]esume, …` and `[r]etry, …` no lock is held.** A nightly run that starts then
  rotates whatever is due, and leaves only a leaf alone whose plan is in flight. So leave no plan at
  one of these prompts over 05:30 UTC.
- The operator can look in with `ssh -t ansible@srviac tmux -L agent attach -t rotate`.

**A live check** is a criterion of a delivered slice that only the live system could show. `Settles:`
names it at the step that shows it, by slice and V-number. Settle it at once, in AnsibleSpecs
`slices/completed/<slice>/verification.json`: `verdict` from `owed` to `pass`, `rationale` with what
was seen and when, and the command or build in `evidence`. Where the slice's `close-out.json` has an
open entry for it, close that too. AnsibleSpecs is a clone that others share: `git add` nothing by
pattern, and commit with `git commit -- <paths>`.

## Before section 1

[`secret-rotator-pre-go-live.md`](secret-rotator-pre-go-live.md) is done, its last section's list
included. From its counts on, nobody changes the seed until section 6 is done.

The `iac` image that srviac pulls carries SecretRotator's `prd`:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
git -C /work/SecretRotator ls-remote --heads origin prd main
srviac 'command -v secret-rotator; "$py" -c "from secret_rotator import provenance; print(provenance.source())"'
```

**Reading:** two lines with the same commit. Then `/usr/local/bin/secret-rotator`, and `commit
<sha>`, the one the image has, which is that commit again. Two commits in the first two lines: a
build of SecretRotator is running or red. Read `IaC/SecretRotator` first. Another commit in the
image: read `IaC/IaC Docker Image`, which that build starts.

## 1 — The `rotator` AppRole and `kv/iac/rotator-approle`

**Done on 2027-01-01.** The leaf is at version 1, and the AppRole has one secret_id. Don't run the
first two commands again: each run without `--check` mints one more.

The `openbao` converge declares the AppRole `rotator` and its policy, and mints the AppRole's first
secret_id. It mints for `rotator` alone. The files it stages the credentials in go to tmpfs. Check
first:

```sh
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml -e openbao_rotate_secret_ids=true -e '{"openbao_rotate_secret_id_roles": ["rotator"]}' -e openbao_credential_staging_dir=/dev/shm/openbao-credentials --check
```

**Reading:** `failed=0`. The check reports the `rotator` policy write, the `rotator` AppRole write
and the approle mount's tuning, each where it isn't there yet, and `A real run would mint a fresh
secret_id for rotator`. A change it reports for any other AppRole or policy: stop.

Then the same command without `--check`, then a plain converge:

```sh
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml -e openbao_rotate_secret_ids=true -e '{"openbao_rotate_secret_id_roles": ["rotator"]}' -e openbao_credential_staging_dir=/dev/shm/openbao-credentials
cd /work/Ansible/ansible && cexec iac poetry run ansible-playbook playbooks/site-openbao.yml
```

**Reading.**

- The first run reads `failed=0`. Its closing message names `/dev/shm/openbao-credentials/` with
  `rotator → kv/iac/rotator-approle (keys role_id / secret_id)`, and no other AppRole.
- The second run's recap reads `changed=0` on every host.
- The check and both runs print `kv/rotator/oidc-auth-client holds no client_secret (HTTP 404)` and
  `OIDC provisioning skipped; the OIDC config is left untouched`. That is expected until
  [`keycloak-client`](secret-rotator-kinds.md#keycloak-client)'s preparation stores the secret.
  OpenBao's OIDC login keeps the config it has.

Capture the credentials into their leaf, then wipe the staging files:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
s=/dev/shm/openbao-credentials
[ -s $s/rotator-role-id ] && [ -s $s/rotator-secret-id ] \
  && bao kv put -mount=kv iac/rotator-approle role_id=@$s/rotator-role-id secret_id=@$s/rotator-secret-id </dev/null \
  && rm -r $s
```

**Reading:** the `kv put` answers with `version 1`, and `/dev/shm/openbao-credentials` is gone.

**Settles:** slice 045's V32, the AppRole and policy created, its first secret_id minted alone, and a
second run that changes nothing.

## 2 — The ServiceAccount and `kv/iac/rotator-k8s-token`

**Done on 2027-01-01.** The Secret is `secret-rotator-token-92cjn`, and the leaf is at version 1. Don't
run the block again: it makes one more token Secret.

SecretRotator's `k8s/cluster-identity.yaml` declares the `secret-rotator` ServiceAccount, its binding
to `cluster-admin`, and the Secret holding its long-lived token. Nothing reconciles it, so it is
created once, by hand. The Secret has a `generateName` in place of a name, which `apply` refuses: the
`k8s-sa-token` kind replaces it yearly with one named the same way. So it is created with `create`,
and the token is read from the Secret the create names:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
s=$(k create -f /work/SecretRotator/k8s/cluster-identity.yaml -o name | tee /dev/stderr | grep '^secret/')
[ -n "$s" ] && for i in 1 2 3 4 5; do t=$(k -n kube-system get "$s" -o jsonpath='{.data.token}' | base64 -d); [ -n "$t" ] && break; sleep 5; done
echo "${#t} bytes"
[ -n "$t" ] && printf %s "$t" | bao kv put -mount=kv iac/rotator-k8s-token token=-; unset t
```

**Reading.**

- `serviceaccount/secret-rotator`, `clusterrolebinding.rbac.authorization.k8s.io/secret-rotator-admin`
  and `secret/secret-rotator-token-<5 characters>`.
- The token's length, not `0 bytes`. `0 bytes` means the token controller has not filled the Secret:
  read the Secret's events before you try again.
- The `kv put` answers with `version 1`.
- `AlreadyExists` on the ServiceAccount and the binding means that this section ran before. The
  create has still made one more token Secret, which the block has written to the leaf as its next
  version. Delete the account's other token Secrets, `<name>` the one the create named:

  ```sh
  cd /work/Ansible && . scripts/rotator-agent.sh
  s=secret/<name>
  k -n kube-system get "$s" -o name && for o in $(k -n kube-system get secret -o name | grep '^secret/secret-rotator-token' | grep -vxF "$s"); do k -n kube-system delete "$o"; done
  ```

## 3 — srviac's `secrets.yaml` entries

**Done on 2027-01-01.** An `iac` container starts with the three entries. The first audit ended
`528 finding(s) on 133 of 133 leaf(s); blocked: 1 leaf(s), 242 key(s); 0 key(s) never rotate`: 243
`missing`, 284 `stale`, and the orphan below.

Sections 1 and 2 come first: a `!bao` reference to a leaf that does not exist fails every `iac`
container on srviac at its start, and every `IaC/*` job with it. So run this while no `IaC/*` build
runs. It adds three entries under `env:`, as `support/iac-agent/etc/iac/secrets.example.yaml` gives
them. The file holds secrets, so a script edits it and prints names only. It parses the file before
and after, keeps the old one in `/run`, which is tmpfs, and replaces the file in one move:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl "/computer/IaC%20Agent/api/json?tree=idle,offline" | jq -c '{idle, offline}'
cat > /dev/shm/add-entries.py <<'EOF'
import os, re, sys, tempfile, yaml
FILE, BEFORE = "/etc/iac/secrets.yaml", "/run/iac-secrets.before"
ENTRIES = {"SECRET_ROTATOR_ROLE_ID": "kv/iac/rotator-approle#role_id",
           "SECRET_ROTATOR_SECRET_ID": "kv/iac/rotator-approle#secret_id",
           "SECRET_ROTATOR_K8S_TOKEN": "kv/iac/rotator-k8s-token#token"}
class Loader(yaml.SafeLoader): pass
Loader.add_constructor("!bao", lambda loader, node: ("!bao", loader.construct_scalar(node)))
def parse(text):
    doc = yaml.load(text, Loader)
    return doc, {e["name"]: e["value"] for e in doc.pop("env")}
try:  # an error can quote the file, so only its type is printed
    old = open(FILE, encoding="utf-8").read()
    rest, have = parse(old)
    want = {name: ("!bao", ref) for name, ref in ENTRIES.items()}
    if any(have.get(name, value) != value for name, value in want.items()):
        sys.exit("stop: an entry is there with another value")
    todo = [name for name in ENTRIES if name not in have]
    if not todo:
        sys.exit(print("unchanged"))
    at = re.search(r"(?m)^env:[ \t]*\n", old).end()
    pad = re.search(r"(?m)^( *)- name:", old[at:])[1]
    new = old[:at] + "".join(f"{pad}- name: {n}\n{pad}  value: !bao {ENTRIES[n]}\n" for n in todo) + old[at:]
    if parse(new) != (rest, have | want):
        sys.exit("stop: more than the entries would change")
    if "--write" not in sys.argv:
        sys.exit(print("would add", *todo))
    with os.fdopen(os.open(BEFORE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(old)
    owner = os.stat(FILE)
    fd, new_file = tempfile.mkstemp(dir=os.path.dirname(FILE))  # mode 0600
    with os.fdopen(fd, "w") as f:
        f.write(new)
        os.fchown(fd, owner.st_uid, owner.st_gid)
    os.replace(new_file, FILE)
    print("added", *todo)
except Exception as e:
    sys.exit(f"stop: {type(e).__name__}, nothing replaced")
EOF
on_srviac 'sudo python3 -I -' < /dev/shm/add-entries.py
```

**Reading:** `{"idle":true,"offline":false}`, then `would add` and the three names. Then the write, and
the proof that an `iac` container still starts:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
on_srviac 'sudo python3 -I - --write' < /dev/shm/add-entries.py
srviac 'compgen -e | grep -c ^SECRET_ROTATOR_'
```

**Reading:** `added` and the three names, then `3`. An error in place of the `3` means that no `iac`
container starts now. Put the old file back at once, then read the error:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
on_srviac 'sudo test -s /run/iac-secrets.before && sudo install -m 0600 -o root -g root /run/iac-secrets.before /etc/iac/secrets.yaml' </dev/null
```

Once it reads `3`, clean up and run the first audit:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rm /dev/shm/add-entries.py; on_srviac 'sudo rm /run/iac-secrets.before' </dev/null
srviac 'secret-rotator audit' > /tmp/audit.txt; tail -n 1 /tmp/audit.txt
grep -c ': missing$' /tmp/audit.txt; grep -vE ': (missing|stale: .*)$' /tmp/audit.txt | head -n 20
```

**Reading.**

- The audit runs to its end and exits 1, which is expected until section 6: no key has its entry yet.
  Each data key reads `<leaf>: rotation_<key>: missing`, the keys of the leaves of sections 1 and 2
  among them. Each old-layout key that starts with `rotation_` reads `<leaf>: rotation_<name>: stale:
  the leaf has no key '<name>'`, which blocks nothing. One line is neither, and is expected until
  section 6 too: `eso/prd/youtrack/prd/webhook-token: (consumers): an orphan: no ExternalSecret references
  it or a leaf it is copied into`. Its copies are what is read, and no entry names them as copies yet.
  The summary line ends `0 key(s) never rotate`.
- Its login proves the AppRole from srviac's address, and its orphan check proves the ServiceAccount
  token.
- An error from OpenBao or from the cluster instead of findings: stop and read it.

## 4 — The Telegram bot and its chat

**Done on 2027-01-01.** The chat's id is in SecretRotator since `9208eb9`. Its build, `IaC/SecretRotator`
#80, published the dashboard, and the `iac` image has had the id since 18:47 UTC.

The bot exists since 2026-12-31, is in the Homelab Alerts group, which Telegram shows as `Alerts`, and
its token is in `rotator/telegram`. Check it:

```sh
cd /work/Ansible && scripts/rotator-token.py --check telegram
```

**Reading:** `kv/rotator/telegram, version <n>`, the bot's name, `it is in the group Alerts`, `OK`.
Otherwise it is **the operator's:** at BotFather they take a new token of the bot, or they add the bot
to the group. They store the token with `scripts/rotator-token.py telegram` and report `DONE`.

**Can't be undone, the operator is asked first:** SecretRotator is a public repository, so this commit
publishes the group's chat id for good. The id alone lets nobody read or post: that takes the token of
a bot in the group.

Alertmanager posts in the same group, so its settings hold the chat's id: `chat_id` of the receiver
`telegram-direct` in PlatformAddOnsDeploy's `prometheus/config/prd/values.yaml`, a private
repository. The check above took it from there too. It goes into the switches as `telegram_chat_id`.
This edit shows nothing of it:

```sh
git -C /work/PlatformAddOnsDeploy pull -q --ff-only
id=$(yq -r '.alertmanager.config.receivers[] | select(.name == "telegram-direct") | .telegram_configs[0].chat_id' \
  /work/PlatformAddOnsDeploy/prometheus/config/prd/values.yaml)
cd /work/SecretRotator && git pull -q --ff-only && [[ $id =~ ^-[0-9]+$ ]] \
  && sed -i "s/^telegram_chat_id: .*/telegram_chat_id: $id/" src/secret_rotator/switches.yaml \
  && sed -i "/^def test_the_packaged_switches/,/^    )/s/telegram_chat_id=.*,/telegram_chat_id=$id,/" tests/test_switches.py
git diff --stat
```

**Reading:** two files, one line each. Commit and follow it as [a switch commit](#a-switch-commit).
Until its image is built, a run has no chat id and posts nothing to Telegram. It prints its messages
after `telegram: no telegram_chat_id is committed, so this is not sent:`.

The build's last stage publishes the rotator's dashboard, with Jenkins' Grafana token of
`kv/jenkins/grafana-api`. Read it in the build, then in Grafana:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl /job/IaC/job/SecretRotator/lastBuild/consoleText | grep -o 'published dashboards/.*'
gapi() { bao kv get -mount=kv -field=token jenkins/grafana-api </dev/null | sed 's/^/Authorization: Bearer /' | curl -sS -H @- "http://grafana.home$1"; }
gapi /api/dashboards/uid/secret-rotation | jq -c '{title: .dashboard.title, folder: .meta.folderTitle, message}'
```

**Reading:** `published dashboards/secret-rotation.json into 'Secret rotation'`, then
`{"title":"Secret rotation","folder":"Secret rotation","message":null}`.

**Settles:** slice 046's V03 and V13, the dashboard published by SecretRotator's own build with Jenkins'
Grafana token, and that build green through its last stage.

## 5 — The other hand-made tokens

**Done on 2027-01-01:** all seven read `OK`, and the three GitHub tokens end on the day below.

All seven hand-made tokens are stored since 2026-12-31. This checks them, section 4's again among them:

```sh
cd /work/Ansible && scripts/rotator-token.py --check all
```

**Reading:** seven blocks, each with its leaf and version and `OK`, and exit 0:

| Name | Leaf | What it reads |
| --- | --- | --- |
| `telegram` | `rotator/telegram` | section 4's |
| `jenkins` | `rotator/jenkins` | `logged in as admin`, and its token `does not expire` |
| `youtrack-jeeves` | `rotator/youtrack` | `a token of jeeves`, then `it sees the project ANS and the tag Rotator Standing Card` |
| `youtrack-admin` | `rotator/youtrack-token/credentials` | `it may list the tokens of every account` |
| `github-webhooks` | `rotator/github` | `which ends: <date>`, then `it can read and change the hook on Fieldnotes` |
| `github-deploy` | `rotator/terraform/credentials` | `which ends: <date>`, `it is limited to no list`, `it has none of the other permissions that GitHub shows` |
| `github-ansible` | `rotator/ssh-key/credentials` | `which ends: <date>`, then `it can write to Ansible` |

Each GitHub token ends at `2027-12-30 23:00:00 UTC`, and section 6 stamps it with 2027-12-30. One
that was made again since ends on another day: note it. The script tests `github-deploy` on
`Fieldnotes`, because that is private and no deploy repo.

The run finds its standing card, and tags a new one, only through tags its token sees. `Rotator
Standing Card` is shared with all users. Where Jeeves no longer sees it, every run fails with
`YouTrack shows its token no tag Rotator Standing Card`. The tag marks that one card and no other: a run
takes the oldest open `ANS` card that carries it as the standing card, and rewrites its description.

**A token that is refused is the operator's:** they make it again on the site's page, store it with
`scripts/rotator-token.py <name>`, which asks for it without showing it, and report `DONE`.

- **Jenkins:** logged in as `admin`, the account behind the emergency login
  ([`cold-boot.md`](cold-boot.md)), at `https://jenkins.webathome.org/user/admin/security/`: an API
  token named `Secret Rotator`, with **No Expiration**. The form proposes 30 days.
- **YouTrack, Jeeves's:** as the administrator, Administration → Access Management → Users → Jeeves →
  Account Security → New token, with the service YouTrack alone.
- **YouTrack, the administrator's own:** on their Account Security page, scope YouTrack
  Administration.
- **GitHub:** Settings → Developer settings → Personal access tokens → Fine-grained tokens, resource
  owner `pvginkel`, an expiration a year out. Each has one permission, read and write, beside the
  read-only Metadata that GitHub adds. A wrong access or permission is corrected with Edit on the
  token's page, never with Regenerate, which ends the value.

  | Token | Repositories | Permission |
  | --- | --- | --- |
  | `secret-rotator` | `Fieldnotes`, which has the hook, and not `FieldnotesApp` | Webhooks |
  | `secret-rotator-terraform` | **All repositories**, so that a new deploy repo changes nothing (ruling R134) | Contents |
  | `secret-rotator-ssh-key` | `Ansible` | Contents |

## W1 — jenkins-mcp's header becomes a template

**Done on 2027-01-01.** The merge is HomelabAppsDeploy `403f198`, and its branch is gone from GitHub. The
leaf is at version 3, without the stored header. The Secret is built from `user` and `token`, byte for
byte what it was, and Jenkins takes it as `admin`. Jenkins and jenkins-mcp didn't restart. None of the
blocks below is run again.

This goes before section 6. The seed has no entry for the header that jenkins-mcp's leaf stores as
`authorization`, so section 6 would give it the leaf's kind, `random`. That kind is already on, and its
first live night would replace the header jenkins-mcp sends to Jenkins.

The header is `Basic <base64(user:token)>`, with the admin account's API token "Claude". HomelabAppsDeploy's
branch `secret-rotator-jenkins` has `jenkins/`'s ExternalSecret build it from the leaf's `user` and
`token`, which the leaf does not hold yet. So the keys come first, then the merge, and the stored header
goes last. The header jenkins-mcp sends stays the same throughout.

**The keys.** Split the stored header. `jq` writes them only when they rebuild it:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao read -format=json kv/subkeys/eso/prd/jenkins-mcp/prd/config </dev/null | jq -c '.data.subkeys | keys'
v=$(bao kv get -mount=kv -format=json eso/prd/jenkins-mcp/prd/config </dev/null | jq -c '.data.data.authorization as $h
  | ($h | ltrimstr("Basic ") | @base64d | index(":") as $i | {user: .[:$i], token: .[$i+1:]})
  | if $h == "Basic " + ("\(.user):\(.token)" | @base64) then . else error("the keys do not rebuild the header") end')
[ -n "$v" ] && printf %s "$v" | bao kv patch -mount=kv eso/prd/jenkins-mcp/prd/config -; unset v
bao read -format=json kv/subkeys/eso/prd/jenkins-mcp/prd/config </dev/null | jq -c '.data.subkeys | keys'
```

**Reading:** `["authorization","bearer-token"]`, the patch's new version, then
`["authorization","bearer-token","token","user"]`. An error from `jq` wrote nothing: stop.

**The merge.** It waits for the keys: on `main` before them, the change breaks jenkins-mcp. Merge the
branch, don't pick its commits:

```sh
cd /work/HomelabAppsDeploy && git fetch -q && git switch -q main && git pull -q --ff-only \
  && git merge --no-ff origin/secret-rotator-jenkins -m "Merge secret-rotator-jenkins: jenkins-mcp's header is built from its leaf's user and token" \
  && kc project test jenkins && git push origin main && git log -1 --format=%H
```

Wait for `jenkins-prd` as [§ How an agent runs a step](#how-an-agent-runs-a-step) has it for an old
branch, and follow `AaC/HomelabAppsDeploy`, which the push starts, with `track_build.py --hash`. Then:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n argocd-prd get application jenkins-prd -o jsonpath='{.status.sync.revision} {.status.sync.status} {.status.health.status}{"\n"}'
k -n jenkins-prd get externalsecret jenkins-mcp-secrets -o json \
  | jq -r '(.spec.target.template.data | keys | join(" ")), (.status.conditions[] | select(.type == "Ready") | .reason)'
```

**Reading:** the pushed commit or a later one and `Synced Healthy`, then `authorization bearer-token`
and `SecretSynced`.

**Can't be undone, the operator is asked first:** the stored header goes. OpenBao keeps the leaf's
earlier versions for a while only, and from here on jenkins-mcp depends on the two keys. A forced sync
then shows the Secret built without it:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao kv patch -mount=kv -remove-data=authorization eso/prd/jenkins-mcp/prd/config </dev/null
bao read -format=json kv/subkeys/eso/prd/jenkins-mcp/prd/config </dev/null | jq -c '.data.subkeys | keys'
date -u +%FT%TZ; k -n jenkins-prd annotate externalsecret jenkins-mcp-secrets force-sync="$(date +%s)" --overwrite; sleep 10
k -n jenkins-prd get externalsecret jenkins-mcp-secrets -o jsonpath='{.status.refreshTime} {.status.conditions[?(@.type=="Ready")].reason}{"\n"}'
k -n jenkins-prd get secret jenkins-mcp-secrets -o jsonpath='{.data.authorization}' | base64 -d | sed 's/^/Authorization: /' \
  | curl -sS -H @- https://jenkins.webathome.org/whoAmI/api/json | jq -r '.name, .authenticated'
```

**Reading.**

- `["bearer-token","token","user"]`.
- A refresh time after the date, and `SecretSynced`.
- `admin` and `true`: Jenkins takes the header the Secret holds now. `anonymous` or another reason:
  stop and read it. The leaf's version before the last still holds `authorization`.

The leaf's `token` carries "Claude" over. It stays unstamped, so it falls due at once when
[`jenkins-token`](secret-rotator-kinds.md#jenkins-token) goes on. That first rotation leaves "Claude"
alive. It is revoked after the go-live.

**Settles:** slice 047's V08, jenkins-mcp's ExternalSecret builds `authorization` from the leaf's `user`
and `token`.

## 6 — The annotations, and the first stamps

**Done on 2027-01-01.** The apply of 18:48 UTC patched 172 leaves, 40 of them new marker leaves, and the
dry run after it had 0 to patch. All 16 stamps are written. The audit had one finding left, the missing
entry of `jenkins/kubecoder-test-bot`, which [the new leaves' apply](#the-annotations-of-the-new-leaves)
wrote later that day. What the apply removed is in `dry-run.txt`, and as JSON in
`metadata-before.json`, both in `~/.pilot-xfer/secret-rotation/annotate`, in the home that every
environment shares. Keep them. None of the blocks below is run again, but for the apply on its own, when
the seed has changed.

The seed is the one SecretRotator's `prd` carries, transcribed from the catalog. Its apply makes each
seed leaf's custom metadata exactly the layout of design §5: one `rotation_<key>` entry per data key,
and nothing else. It also creates the 40 marker leaves: `rotator/approle/*` and `rotator/bootstrap/*`,
six each, and the 28 `rotator/terraform/*` of [`terraform`](secret-rotator-kinds.md#terraform).

The counts of this section are those of the seed at SecretRotator b0c8bcb: 174 leaves, 40 of them
marker leaves. Check that `prd` still carries that seed:

```sh
git -C /work/SecretRotator fetch -q && git -C /work/SecretRotator log -1 --format=%h origin/prd -- src/secret_rotator/seed.yaml
```

**Reading:** `b0c8bcb`. Another hash is a seed change since: stop, and have
[the pre-go-live runbook's
counts](secret-rotator-pre-go-live.md#5-the-counts-and-lists-and-the-seed-kept-still) made first. They set this hash.

**The dry run.** Keep its output: it is the only record of what the apply removes.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
keep=~/.pilot-xfer/secret-rotation/annotate; mkdir -p "$keep"
srviac 'secret-rotator annotate' > "$keep/dry-run.txt"; echo "exit $?"; tail -n 1 "$keep/dry-run.txt"
grep -oE '^  (create|add|change|remove|set) ' "$keep/dry-run.txt" | sort | uniq -c
sed -nE 's/^  remove  ([^=]*)=.*/\1/p' "$keep/dry-run.txt" | sed -E 's/^(key|interval)_.*/\1_<key>/' | sort | uniq -c
grep -E '^(absent from|its keys|no kind|named in|takes the|not in the seed|cannot write)' "$keep/dry-run.txt"
```

It lists each leaf it would write, then under it one line per write:

- `  create  marker leaf, data key <key>`, on a marker leaf.
- `  add     rotation_<key>=<json>`, one per data key: the key's `kind`, then its `interval`, `args`,
  `activate`, `expires_at` and `notes` where it has them.
- `  remove  <name>=<value>`, one per other key the leaf's metadata holds.
- `  set     max_versions=20  (was <n>)`, on an automatic leaf: one with a key whose kind is neither
  `manual` nor `none`.

**Reading.**

- No line is a `change`: no entry exists before the first apply.
- The `remove` lines name only what follows. A `remove` of any other name is metadata the apply would
  delete: stop and read it.
  - The old layout: `rotation_mechanism`, `rotation_interval`, `rotation_activate`, `rotation_args`,
    `key_<key>` and `interval_<key>`.
  - The sweep's trust class: `rotation`, with the value `coordinated`, `external` or `unrestricted`.
  - Every leaf `notes`. A note the seed keeps for a key is now in that key's entry, as `"notes":"…"`.
    The rest go: the "Transcript-migrated" provenance and the sweep's "at slice close" plans, those of
    `eso/prd/filebeat/prd/elastic-credentials` and `eso/prd/iot/prd/elastic-credentials` among them.
- `set     max_versions=20  (was 0)` on the automatic leaves, the 40 marker leaves among them: the
  `rotator/approle/*` markers are `approle`, the `rotator/bootstrap/*` markers `external` and the
  `rotator/terraform/*` markers `terraform`.
- Each `rotator/terraform/*` marker reads `create  marker leaf, data key <key>`, then `add
  rotation_<key>={"kind":"terraform","interval":"14d","args":{"repo":"pvginkel/<Repo>",
  "path":"<path>","app":"<app>","keeper":"<keeper>","secret":"<app>/<Secret>"},"activate":"none"}`,
  on one line, `<Repo>` and `<path>` those of the kind's table. The apply leaves the markers
  unstamped: the kind's stagger stamps them later. Five read `"interval":"never"` instead, and their
  entry ends in `"notes":"…"`: `3dhouse-prd/readonly`, `iot-prd/readonly` and the three of `pilot-dev`.
  The stagger leaves them out.
- The last line reads `would patch (dry run; --apply writes) 171 leaf(s), 40 of them new marker leaves; 0
  unchanged, 3 absent from the store, 0 live leaf(s) not in the seed`, on one line: every leaf of the
  seed's 174 but the three absent ones, since none holds an entry yet. Two things can change it. If the
  operator has entered their password already, it is 172 to patch and 2 absent. If
  `jenkins/kubecoder-test-bot` is in the store, 1 live leaf isn't in the seed. Both were so on
  2027-01-01, when a dry run after W1's merge ended `would patch (dry run; --apply writes) 172 leaf(s),
  40 of them new marker leaves; 0 unchanged, 2 absent from the store, 1 live leaf(s) not in the seed`.
- `absent from the store` names a seed leaf the store lacks. Three are expected, stored in the dry-run
  week: `eso/prd/infra-statistics/prd/jenkins`, by [`jenkins-token`](secret-rotator-kinds.md#jenkins-token)'s
  preparation, `rotator/oidc-auth-client`, by [`keycloak-client`](secret-rotator-kinds.md#keycloak-client)'s,
  and `rotator/operator-password`, which the operator enters
  ([`operator-password`](secret-rotator-kinds.md#operator-password)). If they entered it already, it isn't
  absent, and this section's apply writes its entry. A leaf of sections 1 to 5 among them: finish that
  section first.
- `not in the seed` names a leaf the seed does not cover. The apply leaves it whole, old keys included,
  and the audit reports it until the seed covers it ([`openbao.md`](openbao.md#a-new-leaf)). One is
  expected, if any: `jenkins/kubecoder-test-bot`, the token of the bot that KubeCoder's install test uses,
  which the operator stores by hand. Leave it: its entry joins the seed after this section, with an apply
  of its own, and nothing waits for it. Any other is a leaf that somebody added since the counts were
  made. It waits in the same way, by [the pre-go-live runbook's
  rule](secret-rotator-pre-go-live.md#the-rule): name it in the report.
- `no kind in the seed, no entry: <leaf>#<key>` or `named in the seed, not held by the leaf:
  <leaf>#<key>` names a key on which the seed and the leaf disagree: fix the seed first. The first is a
  key the apply writes no entry for, which the audit then reports as `missing`. The second is a seed key
  the leaf lacks, which gets no entry.
- `takes the leaf's default <kind>: <leaf>#<key>` names a key without an entry of its own in the seed,
  which the apply gives its leaf's kind. Seven keys are meant to have it, and every later `annotate`
  names them again, with `--apply` too: [`openbao.md`](openbao.md#a-new-leaf) lists them. Up to three
  more can have it for a while, all three `manual`: the Terraform states' public key, below. Another key
  needs its entry in the seed before the apply: with the kind `random`, the nightly run would overwrite
  its value.
- W1 is not done when jenkins-mcp's leaf reads `takes the leaf's default random:
  eso/prd/jenkins-mcp/prd/config#authorization` or `named in the seed, not held by the leaf:
  eso/prd/jenkins-mcp/prd/config#token` and `…#user`. Do it, then run the dry run again. After it the
  leaf reads `add     rotation_token=…`, of the kind `jenkins-token`, and `add
  rotation_user={"kind":"none"}`.
- No `cannot write:` line. With one, the dry run ends `nothing written` and exits 1.

**Can't be undone, the operator is asked first:** the apply removes the old annotations and notes. A
leaf's custom metadata has no versions, so what goes is only in the dry run's output from here on.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
keep=~/.pilot-xfer/secret-rotation/annotate
srviac 'secret-rotator annotate --apply' > "$keep/apply.txt"; echo "exit $?"
grep -E '^(patching|stopped at|cannot write)' "$keep/apply.txt"; grep -cE '^(created and )?patched ' "$keep/apply.txt"
srviac 'secret-rotator annotate' | tail -n 1
```

**Reading.**

- `exit 0`, and `patching <n> leaf(s), 40 of them new marker leaves; …`, `<n>` the dry run's count. Then
  as many `patched <leaf>` or `created and patched <leaf>` lines.
- The dry run after it reads `would patch (dry run; --apply writes) 0 leaf(s), 0 of them new marker
  leaves; <n> unchanged, …`.
- `stopped at <leaf>: …` ends the apply partway, with exit 1. The leaves before it are written. Run the
  apply again once its cause is gone: those leaves then read unchanged.

**The Terraform states' public key.** The public half of the key that every Terraform state is encrypted
to is no secret, and the seed doesn't have it. OpenBao holds it in three places until a promotion of
KubeCoder has given production's Terraform service the key in its settings. Until then every `annotate`
has these lines, after the apply too:

```
takes the leaf's default manual: eso/prd/kubecoder/dev/catalog#tf-backend-age-public-key
takes the leaf's default manual: eso/prd/kubecoder/prd/catalog#tf-backend-age-public-key
takes the leaf's default manual: iac/tf-backend#age_public_key
```

- **They are harmless, and nothing of the go-live waits for them.** They are `manual`, so no night renews
  them, and the audit has no finding on them. The one of the dev catalog is due every 14 days, the other
  two every 365, and none has a note.
- **Nobody renews them.** Once `manual` is on, the card, Telegram and the operator's screen have them among
  the manual rotations that are due. Leave those lines alone: production's KubeCoder encrypts the states
  with its copy until that promotion, and a state encrypted to another key can't be read back.
- **Once they are out of OpenBao, the apply runs once more.** Until it has, the audit reports the
  entry of each as `stale`. It removes `rotation_age_public_key` from the one leaf and
  `rotation_tf-backend-age-public-key` from the other two, and the lines above are gone. How they
  are taken out, and what is looked at first, is the first action of slice 063's close-out report.
  It settles that slice's V14.

**The stamps.** A key without a stamp is due at once. Stamp every key that sections 1 to 5 and the
operator's sitting wrote, each with the date of its value, so that none is due on the day it was made. A
stamp goes into the rotator's state leaf, `kv/rotator/state`, which the first one creates:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
stamp iac/rotator-approle secret_id
stamp iac/rotator-k8s-token token
for l in telegram jenkins youtrack youtrack-token/credentials github terraform/credentials ssh-key/credentials; do stamp rotator/$l token; done
for r in homelab homelab-dev; do stamp rotator/keycloak-client/$r client_secret; done
stamp shared/wifi-iot password
srviac 'secret-rotator stamp eso/prd/kubecoder/prd/catalog ssh-key-pve --rotated-at 2026-12-30'
```

- The three GitHub tokens end on 2027-12-30, at 23:00 UTC. The stamp takes that day, in UTC, and
  their keys fall due 7 days before it:

  ```sh
  cd /work/Ansible && . scripts/rotator-agent.sh
  for l in github terraform/credentials ssh-key/credentials; do srviac "secret-rotator stamp rotator/$l token --expires-at 2027-12-30"; done
  ```

  A token that was made again since ends on another day. Leave it out of the loop, and stamp it
  alone with the day that section 5 read.

- `shared/wifi-iot` and `ssh-key-pve`, root's key for the PVE nodes and the router, were renewed by hand
  on 2026-12-30. The second's date is written out, since that leaf's version moves with
  each of the catalog's other keys. A key of the kinds `manual` and `external` that was renewed by hand
  since gets its stamp here too, with its day.

**Reading.**

- Each prints `<leaf>#<key>: rotation stamp <date>, was none`, with the day of its value. The three of
  `--expires-at` print `<leaf>#token: expires_at <date>, was none`.
- `error: no leaf <leaf>` or `error: no key <key> in the current version of <leaf>` means that stamp
  wrote nothing.
- Each stamp then pushes the run state to the Pushgateway and says nothing when the push lands. `metrics:
  the state group is not pushed: <error>` is a push that failed. The stamp is written all the same, and
  the next stamp or run pushes the state again.

**The audit after it:**

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator audit' > /tmp/audit.txt; tail -n 1 /tmp/audit.txt
grep -E '^(rotator/|iac/rotator-|eso/prd/(filebeat|iot)/prd/elastic-credentials|eso/prd/jenkins-notifications-bridge/prd/config|eso/prd/prometheus/prd/notifications)' /tmp/audit.txt
for l in eso/prd/{filebeat,iot}/prd/elastic-credentials eso/prd/jenkins-notifications-bridge/prd/config eso/prd/prometheus/prd/notifications; do
  bao kv metadata get -mount=kv -format=json $l </dev/null | jq -r --arg l $l '"\($l): \(.data.custom_metadata | keys | join(" "))"'; done
srviac 'secret-rotator plan iac/rotator-approle' | grep 'plan of'
```

**Reading.**

- The `grep` over the audit prints nothing: no finding names one of these leaves. The nightly run puts
  any other finding on the standing card. The audit prints findings alone, so a leaf it doesn't name is
  right, and it exits 1 on any finding anywhere.
- Each of the four leaves lists `rotation_<key>` for its keys and no `notes`, `rotation` or
  `rotation_mechanism`.
- `approle plan of secret_id · due <date>`, 14 days after its stamp.

**Settles:**

- slice 054's V12: the stale sweep notes on the two elastic leaves are gone, and the sweep's other "at
  slice close" notes with them;
- slice 066's V25: the keys of `eso/prd/jenkins-notifications-bridge/prd/config` are annotated. Its
  second half, the Jenkins Telegram keys of the registrations leaf as primaries, has no key left to
  check: they left the store and the seed on 2026-11-06. Say so in the rationale;
- slice 067's V15: the `token` of `eso/prd/prometheus/prd/notifications` carries the entry the seed gives
  it.

From here the seed may change again.

## 7 — `IaC/Scheduled Secret Rotation`

**Done on 2027-01-01,** the operator's opening of the first file, below, included. Build #1, a dry run, was
`SUCCESS` at 18:56 UTC, with both backups on Drive. It made the standing card, and its digest had 25
rotations that it would have done. The job's trigger is 05:30 UTC, and the silence on
`SecretRotatorStale` is expired. The job exists: don't create it again.

Last, once the sections before it are done: the job's first build runs the rotator, and every run ends
with a backup. So backup-server has to have the two scopes it goes to, `openbao` and `srviac-secrets`:

```sh
cd /work/Ansible/terraform/prd && cexec iac terraform init -input=false >/dev/null && cexec iac terraform state list | grep backup_credential
```

**Reading:** `homelab_backup_credential.openbao` and `homelab_backup_credential.srviac_secrets`. Without
the second, `terraform/prd` has to be applied first.

The job is created through the Jenkins API by the pipeline guide's recipe
([`new-repo.md`](../../../JenkinsPipelineUtils/docs/pages/guide/new-repo.md)). It is started on a
schedule, so its `config.xml` carries no push trigger (`<properties/>`):

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
cat > /tmp/config.xml <<'EOF'
<?xml version='1.1' encoding='UTF-8'?>
<flow-definition plugin="workflow-job">
  <actions/>
  <description></description>
  <keepDependencies>false</keepDependencies>
  <properties/>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition" plugin="workflow-cps">
    <scm class="hudson.plugins.git.GitSCM" plugin="git">
      <configVersion>2</configVersion>
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>https://github.com/pvginkel/Ansible.git</url>
          <credentialsId>5f6fbd66-b41c-405f-b107-85ba6fd97f10</credentialsId>
        </hudson.plugins.git.UserRemoteConfig>
      </userRemoteConfigs>
      <branches>
        <hudson.plugins.git.BranchSpec>
          <name>*/main</name>
        </hudson.plugins.git.BranchSpec>
      </branches>
      <doGenerateSubmoduleConfigurations>false</doGenerateSubmoduleConfigurations>
      <submoduleCfg class="empty-list"/>
      <extensions/>
    </scm>
    <scriptPath>Jenkinsfile.iac-scheduled-secret-rotation</scriptPath>
    <lightweight>true</lightweight>
  </definition>
  <triggers/>
  <disabled>false</disabled>
</flow-definition>
EOF
jcurl "/job/IaC/createItem?name=Scheduled%20Secret%20Rotation" -X POST -H 'Content-Type: application/xml' --data-binary @/tmp/config.xml
jcurl "/job/IaC/job/Scheduled%20Secret%20Rotation/build" -X POST
```

The first build puts the file's cron on the job, and runs the rotator once, a dry run. It shares the IaC
agent's single executor with the other `IaC/*` jobs, so it may queue. Follow it with `track_build.py
"IaC/Scheduled Secret Rotation" --buildnr 1`. Then read the night as [§ Reading a night](#reading-a-night)
gives it, and the trigger:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl "/job/IaC/job/Scheduled%20Secret%20Rotation/config.xml" | grep -A1 TimerTrigger
```

**Reading.**

- `SUCCESS`, the commit `prd` held, then `secret-rotator run, <date> (dry run): kinds random, at most 10
  rotation(s)`.
- The trigger's spec reads `30 5 * * *`, which is UTC.
- `metrics: pushed state, audit, nightly`. `metrics: the <group> group is not pushed: <error>` is a push
  that failed. It changes nothing in the run, but stop and read it: while the `nightly` group never
  lands, `SecretRotatorStale` keeps firing.
- An open `ANS` card tagged `Rotator Standing Card` exists, marked as a dry run. The console has no
  `error: a Telegram message was not sent`, so Homelab Alerts has the rotator's digest, marked as a dry
  run too.
- `backup: the OpenBao snapshot is uploaded by <node> (snapshot <n> bytes, bundle <n> bytes)` and
  `backup: the rendered secrets.yaml is uploaded as srviac-secrets/<time>_secrets.yaml.age`. `backup: …
  is not uploaded: <why>` is a part that failed: mend it, and start the job again. What the reasons mean
  is in [`backup-freshness.md`](backup-freshness.md#1--backupoverdue-fires), § 1.

**The two backups.** Both files on Drive, and the watch on them, a few minutes after the run:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for s in openbao srviac-secrets; do k -n storage-prd exec deploy/backup-server -- rclone lsl "gdrive-pieter:Homelab Backups/$s/" --include '*.age' | sort -k2,3 | tail -n 2; done
curl -s http://prometheus.home/api/v1/query --data-urlencode 'query=(backup_server_stream_valid_until_timestamp_seconds{scope=~"openbao|srviac-secrets"} - time()) / 3600' | jq -r '.data.result[] | "\(.metric.scope)/\(.metric.filename) \(.value[1][:4]) h left"'
```

**Reading.**

- The last line of each folder is from the minutes of the run: `<time>_openbao-backup.tgz.age`, and
  `<time>_secrets.yaml.age`, the one that the console names. `srviac-secrets` has this one alone.
- Both streams have nearly 52 hours left. From now on two nights without a backup raise `BackupOverdue`.

**`iac` starts from such a file.** The rotator renders it once more with its own login, in the memory of
one container on srviac, and uploads nothing. `iac-impl` then starts on it there. `env -i` hands it none
of the values the container has already:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
secret-rotator render; stat -c '%a %U %n' /dev/shm/secrets.yaml
grep -c '^[^#]*!bao ' /dev/shm/secrets.yaml
env -i PATH="$PATH" HOME="$HOME" SECRETS_FILE=/dev/shm/secrets.yaml WORK="$(mktemp -d)" \
  iac-impl -v -c 'bash -c "compgen -e" | grep -c ^SECRET_ROTATOR_'
echo "exit $?"
EOF
```

**Reading.**

- `600 root /dev/shm/secrets.yaml`, then `0`: no reference is left in it.
- `iac-impl: ready`, and no line `resolving !bao references against OpenBao`. `another pid already
  running` is the container's own state backend, which serves this start too.
- `3`, the rotator's three entries, which only the file can have given, and `exit 0`.

**The first file, opened with the real key. The operator's,** and done on 2027-01-01: they opened a
file of `srviac-secrets` with their own age key and read `24 entries`, the number it must have. A cold
boot rests on that. The steps stay for a later time, such as after a change of the age key. First read
how many entries the file must have. Each night adds a file, and the number changes only with srviac's
own. This prints the number alone:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
on_srviac "sudo grep -cE '^ *- (name|path):' /etc/iac/secrets.yaml" </dev/null
```

The operator then does [step 1 of the cold boot](iac-cold-boot.md#1--decrypt-the-newest-backup), in
a bash shell on wrkdev or in an Ansible environment, up to its first **Reading** and no further. It
touches nothing on srviac:

1. They download the newest `<UTC time>_secrets.yaml.age` from `Homelab Backups/srviac-secrets` on
   Google Drive to that machine, in an environment under `/work/scratch`, where the shell gets that
   step's `age` function too.
2. They set `file=` to it, paste the block, and paste the line `AGE-SECRET-KEY-1…` from RoboForm at
   its prompt, which shows nothing of it.
3. They read `<n> entries`, the number above. `no identity matched any of the recipients`: the key
   in RoboForm is not the backups' key. That goes before everything else, since no backup opens
   then.
4. They run `unset age_key; rm "$file"`, and report the number or the error.

**The alert.** `SecretRotatorStale` has a silence since before the go-live, because no nightly run had
pushed yet. Left in place, it hides the one alert that says the nightly job stopped. A few minutes after
the run, once Prometheus has scraped its push, expire it and read the alert:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
am() { k -n prometheus-prd exec prometheus-prd-alertmanager-0 -c alertmanager -- amtool --alertmanager.url=http://localhost:9093 "$@"; }
for id in $(am silence query -q alertname=SecretRotatorStale); do am silence expire "$id"; done
sleep 60; am silence query alertname=SecretRotatorStale; am alert query alertname=SecretRotatorStale
```

**Reading:** both queries list nothing below their heading. An alert listed: the run's push did not land,
or Prometheus did not scrape it.

**The series and the dashboard:**

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k get --raw '/api/v1/namespaces/prometheus-prd/services/prometheus-prd-prometheus-pushgateway:9091/proxy/metrics' | grep -oE '^secret_rotat(or|ion)_[a-z_]+' | sort | uniq -c
gapi() { bao kv get -mount=kv -field=token jenkins/grafana-api </dev/null | sed 's/^/Authorization: Bearer /' | curl -sS -G -H @- "http://grafana.home$1" "${@:2}"; }
uid=$(gapi /api/datasources | jq -r '.[] | select(.type == "prometheus" and .isDefault) | .uid'); echo "datasource $uid"
gapi /api/dashboards/uid/secret-rotation | jq -r '.dashboard.panels[] | .targets[]?.expr' | while IFS= read -r q; do
  gapi "/api/datasources/proxy/uid/$uid/api/v1/query" --data-urlencode "query=$q" </dev/null | jq -r --arg q "$q" '"\(.status) \(.data.result | length) \($q[:90])"'; done
```

**Reading.**

- Each series of the groups `state`, `audit` and `nightly`, counted. `secret_rotation_status` isn't
  among them before the first live night: a dry run gives no leaf a status.
- One Prometheus datasource, the only one the dashboard's variable `datasource` can take. Then one
  `success` per query of the dashboard. A query with `0` results is a panel without data. In dry run
  that is right for the two on `secret_rotation_status`, and for the audit's findings when there are
  none. The keys' last rotation has the stamps of section 6.

**Settles:**

- slice 064's V15: the first run backed up both parts, from its minutes and named in its output,
  `BackupOverdue` watches the new stream, and `iac-impl` starts from a file that the rotator rendered with
  its own login;
- slice 046's V02, the run's series in the Pushgateway, pushed from srviac; and V11, the dashboard
  under its uid in its folder, its datasource variable on prd's Prometheus. V01, the dashboard shows
  when each key last rotated, which is due and which failed, waits for the first live night, when
  `Leaf statuses` lists the leaves that rotated;
- slice 045's V09: from srviac's `iac` container the rotator logged in to OpenBao with its AppRole, read
  the prd cluster with its token, and posted to YouTrack and Telegram.

## The dry-run week

The job runs every night at 05:30 UTC in dry run. Seven nights in a row that raised nothing unexplained
come before the first live one. No alert on the rotations fires in dry run but `SecretRotatorStale`. A dry
run takes the backup too, so `BackupOverdue` does.

**The seven haven't begun yet.** The first of them is 2027-01-03 at the earliest, and the last 2027-01-09.
The night of 2027-01-02 wasn't clean: it reported `the OpenBao snapshot is not uploaded`, and nothing else
was wrong with it. The snapshot was on Drive all the same. An upgrade of srvvault1 had cut off the
rotator's wait for it, four seconds before it landed. Since that day the rotator waits for the job's own
end and waits out a gap of a few seconds in OpenBao ([§ Reading a night](#reading-a-night)), and srviac and the OpenBao nodes install their updates between 23:00 and 00:30 local time, away from
the nightly run.

**Each morning:** [§ Reading a night](#reading-a-night). In dry run each due plan prints its steps in place
of `rotated`, and the digest reads `Would rotate`. A finding on the card is fixed in the seed or in the
store ([`openbao.md`](openbao.md) §5). One that reads `activate: the prd cluster has no <workload>` stops
every rotation of its key until the catalog and the seed name a workload that exists. A night that raised
something unexplained starts the seven again, once it is explained.

**Settles,** after the first run that the timer started: slice 045's V37, the job runs nightly in dry run
with its card and digest marked so, and no finding on the rotator's own leaves under `rotator/` and
`iac/rotator-`. On 2027-01-02 all of it was seen but the digest's mark: the message in Telegram of 05:30
UTC should begin with `Dry run.`, and no agent can read it there.

**Beside it, the preparations of the kinds,** in this order. Each is the "Prepare" and the "Plan and
check" of the kind's section in [`secret-rotator-kinds.md`](secret-rotator-kinds.md):

1. [`ssh-key`](secret-rotator-kinds.md#ssh-key), the first kind to go on after `random`: done on
   2027-01-01.
2. [`jenkins-token`](secret-rotator-kinds.md#jenkins-token): infra-statistics' own token leaf. Done on
   2027-01-01.
3. [`keycloak-client`](secret-rotator-kinds.md#keycloak-client): its two logins, and OpenBao's OIDC client
   secret. Done on 2027-01-01.
4. [`operator-password`](secret-rotator-kinds.md#operator-password): done on 2027-01-01, before the week:
   the operator's entry of their present password, its annotation, the plan, and the check on the 13
   hosts. [The renewal](secret-rotator-kinds.md#the-renewal-by-hand) came the same day.
5. [The annotations of the new leaves](#the-annotations-of-the-new-leaves), below: done on 2027-01-01.
6. Every other kind of [§ The order](#the-order), top to bottom: its plan and its check. Done on
   2027-01-01, from `approle` to `step-ca-password`. Every plan and every check reads as its section
   says. The checks on dev of `approle` and `k8s-sa-token` held once SecretRotator took the certificate of
   dev's apiserver, the same evening. `terraform`'s own came last, that evening too, once the ten
   markers of slice 078 were in OpenBao.
7. [The Ceph kinds](secret-rotator-kinds.md#the-ceph-checks), prd's checks, then dev's with srvk8sdev up:
   done on 2027-01-01. Every plan and every check of both kinds holds on both clusters.

A check that fails is mended in this week, or its kind doesn't go on when its turn comes.

### The annotations of the new leaves

**Done on 2027-01-01, 19:42 UTC.** The apply wrote the entries of the three leaves below, the test bot's
token has its stamp, and the audit after it has no finding on any of the 175 leaves.

Preparations 2 and 3 store `eso/prd/infra-statistics/prd/jenkins` and `rotator/oidc-auth-client`. The
third is `jenkins/kubecoder-test-bot`, the token of the bot that KubeCoder's install test uses: the
operator stored it on 2027-01-01, and its entry joined the seed after section 6. Until this apply, the
audit and the nightly card report their keys as `rotation_<key>: missing`, which touches no enabled kind.
Until it, the first two have no plan either.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator annotate' > /tmp/annotate.txt; grep -vE '^  ' /tmp/annotate.txt; grep -E '^  (change|remove|create)' /tmp/annotate.txt
```

**Reading.**

- The three leaves alone, each with an `add` per key, and no `change`, `remove` or `create`. The first
  two have `set     max_versions=20  (was 0)` too. The test bot's hasn't: its one key is `manual`. Another
  leaf is one whose entry in the seed changed or was added since section 6: read what changed before you
  apply it.
- No `cannot write:`, `no kind in the seed` or `named in the seed, not held by the leaf` line, and of
  `takes the leaf's default` only section 6's: the seven, and the Terraform states' public key where it is
  still in OpenBao.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator annotate --apply' | grep -E '^(patching|patched|created|stopped|cannot)'
srviac 'secret-rotator annotate' | tail -n 1
stamp jenkins/kubecoder-test-bot token
srviac 'secret-rotator audit' > /tmp/audit.txt; tail -n 1 /tmp/audit.txt
grep -E '^(rotator/|iac/rotator-|eso/prd/infra-statistics/prd/jenkins|jenkins/kubecoder-test-bot)' /tmp/audit.txt
```

**Reading:** one `patched <leaf>` line per leaf. The dry run after it reads `would patch (dry run; --apply
writes) 0 leaf(s), …`. Then `jenkins/kubecoder-test-bot#token: rotation stamp 2027-01-01, was none`. The
audit names none of these leaves.

- **The test bot's token has a stamp,** the day it was made, because it is the value that stays.
- **The other two have none.** Each carries an existing credential over, so it falls due at once when its
  kind goes on, and its first rotation replaces the credential.

## Going live

### A switch commit

The switches are SecretRotator's `src/secret_rotator/switches.yaml`, changed by a commit to its `main`. The
suite holds them to the values committed in `tests/test_switches.py`, so the two change together: a commit
to the switches alone turns the build red, and `prd` does not move.

```sh
cd /work/SecretRotator && git pull -q --ff-only
# edit src/secret_rotator/switches.yaml, and the same values in
# test_the_packaged_switches_ship_inside_the_package_and_start_in_dry_run
kc project lint && kc project test && git diff
git commit -m "switches: <what goes on, and after which night>" -- src/secret_rotator/switches.yaml tests/test_switches.py
git push origin main && track_build.py IaC/SecretRotator --hash "$(git rev-parse HEAD)"
```

It takes effect once its build (`IaC/SecretRotator`), green at its lint and tests, has reset `prd` and
`IaC/IaC Docker Image` has rebuilt the image: some ten minutes, which `track_build.py` waits out. The next
run's first line names the commit it runs. So a switch is pushed on the day before its night, and never
while a night runs.

### The order

One kind goes on per commit and per night, each after a clean night, by design ruling R10.

| Night | What goes on | Asked first | |
| --- | --- | --- | --- |
| 1 to 7 | nothing: dry run | | [§ The dry-run week](#the-dry-run-week) |
| 3 nights | `dry_run: false`, with `kinds_enabled: [random]` and `max_rotations_per_run: 10` as committed | | [`random`](secret-rotator-kinds.md#random) |
| next | `ssh-key` | yes | [`ssh-key`](secret-rotator-kinds.md#ssh-key) |
| next | `manual` and `external`, together | | [`manual` and `external`](secret-rotator-kinds.md#manual-and-external) |
| next | `approle` | | [`approle`](secret-rotator-kinds.md#approle) |
| 5 nights | `keycloak-client`, `cnpg-role`, `jenkins-token`, `jenkins-job-token`, `grafana-admin` | | a section each, from [`keycloak-client`](secret-rotator-kinds.md#keycloak-client) |
| 7 nights | `youtrack-token`, `github-webhook-secret`, `home-assistant-token`, `google-sa-key`, `elastic-user`, `kubecoder-client`, `k8s-sa-token` | `kubecoder-client` | a section each, from [`youtrack-token`](secret-rotator-kinds.md#youtrack-token) |
| 4 nights | `pve-root-password`, `samba-user`, `operator-password`, `step-ca-password` | | a section each, from [`pve-root-password`](secret-rotator-kinds.md#pve-root-password) |
| next | `terraform` | yes | [`terraform`](secret-rotator-kinds.md#terraform) |
| 2 nights | `rgw-admin`, `cephx` | both | [`rgw-admin`](secret-rotator-kinds.md#rgw-admin), [`cephx`](secret-rotator-kinds.md#cephx) |

- **`ssh-key` right after `random`** is the operator's ruling:
  https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D3.
- **The five that are asked first,** and what the answer on the others covers:
  https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D4.
- **Two kinds wait for something** beside a clean night, and so does one marker of a third. Each one's
  section has how it is read:
  - `ssh-key`: the newest `IaC/Scheduled Drift` is `SUCCESS`, or `UNSTABLE` with no description, as it is
    while srvk8sdev is off.
  - `jenkins-job-token`: IoTSupport's architecture trigger is mended, by its card in YouTrack's
    project `IS`.
  - `terraform` itself waits for nothing: its markers are in OpenBao, and its plan and check read as
    they should. `claude-home`'s marker alone needs a promotion of KubeCoder before its own first turn,
    on the kind's fourteenth night. Where none has come by then, that marker is stamped for a later
    turn ([`claude-home`'s keeper file](secret-rotator-kinds.md#claude-homes-keeper-file)).
- **A kind that can't go on yet** is passed over, and the next one takes the night. Within a group the
  order is free.
- `kinds_enabled` gates the nightly run alone. `secret-rotator run <leaf>` and the UI run a kind's plan
  whatever the switches hold. Run none by hand before the kind's plan and check read as they should.
- A key without a stamp is due at once when its kind goes on. The cap of 10 rotations a night holds for
  all kinds together, so a larger first pass takes the nights after.

**The day before a night:** the night before was clean, the kind's "Plan and check" and "Before the commit"
hold, the operator has said yes where they are asked, and nothing else is planned for 05:30 UTC the next
morning that a restart would cut off. Then [the switch commit](#a-switch-commit).

### Reading a night

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl "/job/IaC/job/Scheduled%20Secret%20Rotation/lastBuild/api/json?tree=number,result,timestamp" | jq -c '{number, result, at: (.timestamp / 1000 | todate)}'
night > /tmp/night.txt; grep -m 2 '^secret-rotator run, ' /tmp/night.txt
grep -E '^(── |due: |error: |tried again: |the lock |backup: |card: |telegram: |metrics: |[0-9]+ (finding|plan)\(s\))' /tmp/night.txt
grep -E '^    (rotated|skipped|not started|not retried|cannot be built|error|✗|srvk8sdev|wrk)' /tmp/night.txt | sort | uniq -c
k -n argocd-prd get applications -o json | jq -r '.items[] | select(.status.sync.status != "Synced" or .status.health.status != "Healthy") | "\(.metadata.name) \(.status.sync.status) \(.status.health.status)"'
k -n prometheus-prd exec prometheus-prd-alertmanager-0 -c alertmanager -- amtool --alertmanager.url=http://localhost:9093 alert query 'alertname=~SecretRot.*'
```

Then the standing card, by its tag, through the YouTrack tools: `project: ANS tag: {Rotator Standing Card}
#Unresolved`.

**A night is clean when all of this holds:**

- `SUCCESS`, at 05:30 UTC of today. The first line names the commit whose switches were meant, and the
  second the kinds that are on.
- Each `── <kind> plan of <leaf> (<keys>)` ends in `rotated`. A plan with an operator step reads `not
  started: it has an operator step, so the leaf is manual-due`, and one past the cap `not started: past
  the cap of 10`. Both are as they should be.
- No `✗`, `error:`, `cannot be built:`, `not retried:` or `the lock is held`.
- Two `backup:` lines, `the OpenBao snapshot is uploaded by …` and `the rendered secrets.yaml is
  uploaded as …`. `is not uploaded: <why>` is a part that failed.
- `metrics: pushed state, audit, nightly`.
- The card's sections hold nothing but findings and manual rotations that are known. No rotation alert
  fires, and no Application is out of sync or unhealthy that wasn't the day before.
- The kind's own reading under "First night" holds.

`skipped: <why>` is a plan that never started, because what it acts on didn't answer or wasn't healthy. It
changed nothing and is due again the next night. The night can be clean with one, once the reason is known.
A kind whose plans were all skipped has not proved itself, so the next kind waits.

**`tried again: <the request and why it failed first>: answered after <n> s, at try <n>`** is a gap of a
few seconds in OpenBao, or at a host's sshd, that the run waited out. A night with such a line is clean
when the rest holds: the `transport error:` in it is the gap's, and not an `error:` of the run. One move of
OpenBao's address can give two such lines, since it leaves the node and comes back. Lines on several nights
are worth a look at what restarts at 05:30 UTC. `given up after <n> s` in place of `answered` is a system
that was away for longer than 15 seconds. What failed by it has its own `✗`, `error:` or `is not uploaded`,
and the night isn't clean.

**VMs left up** on the card names a VM that a plan started and could not shut down again. The rotation
itself stands, and every nightly run tries again. Shut it down by hand to have it sooner
([`openbao.md`](openbao.md) §5).

**The environments.** A plan that renews a key of KubeCoder's catalog, or the bearer of its MCP
server, restarts its stage's controller. Since 2026-12-31 the controller then restarts the running
environments that hold a value which has changed, at once, and leaves the others alone. After such a
night, read [which environments restarted](secret-rotator-kinds.md#which-environments-restarted).

**One known gap after a night:** an environment that starts just after a renewal can get the old value from
a node that lags. KubeCoder then counts it as up to date. It shows as a refused token in that one
environment, and a restart of that environment by hand mends it. KubeCoder's
`controller/docs/kubernetes/secret-checksums.md` names the limit.

### After a night that isn't clean

**No kind goes on.** Then, in this order:

1. **Decide whether the next night can do harm.** It can where the cause is not understood, where a plan
   rolled back only in part, where a consumer stayed down, or where the same fault would hit the plans of
   other leaves. Then stop the job now, [§ The stops](#the-stops), and commit `paused: true` for as long as
   it takes.
2. **Read what the run left.** The console has a `✗` line with the error under it, and after it a
   line `undo: <step>` for each step that was rolled back. How the plan stands now is on the
   standing card, under **Rotations**, and in the operator's Telegram:
   - The card: `failed, rolled back, due again`. Telegram: `The run rolls it back; the leaf is due
     again.` The old credential stands, and the next night tries again. After three failed nights in
     a row the leaf waits until the standing card is closed.
   - The card: `its <kind> plan of <keys> is failed at <step>, stopped`, and no `undo:` line in the
     console. Telegram: `It is not rolled back: <why>.` The plan is in flight, and no later night
     touches the leaf. Mend the cause, then take it up as [a plan run by
     hand](#how-an-agent-runs-a-step).
   - The same line on the card, its error starting with `rollback: `, and in the console `✗ undo:
     <step>` or `✗ again: <step>`. Telegram: `It stays stopped part-way`. Old and new are mixed.
     This one goes first. Mend the cause, then the same command continues the rollback.
   - `failed-activation` in place of `failed`: the step that failed was a sync or a restart.
   - The console: `the lock is held: <holder> holds it since <time> for the <plan>`. Without a `── `
     line before it nothing ran, else no plan after it did. The holder is a plan left waiting by
     hand, a build that died, or a run that found OpenBao away for more than 15 seconds when it released
     the lock. A shorter gap leaves no lock held. Finish or break it with `secret-rotator run <leaf>` of
     the plan it names.
   - `backup: <part> is not uploaded: <why>`, on the card under **Backup** and in Telegram as `The backup
     failed, and the next run takes it again:`. What the night rotated stands, and the newest backup misses
     it until the next run. Mend the cause before that
     ([`backup-freshness.md`](backup-freshness.md#1--backupoverdue-fires)).
   - No `backup:` line at all: the run was cut off before its backup, and no message says that it is
     missing. The newest backup misses what the run rotated, in the same way.
3. **The operator gets a notice** that says what failed, what stands now, and what is being done.
4. **Go on after a clean night.** The kind that failed stays on when its cause is mended. Otherwise it comes
   out of `kinds_enabled` by a switch commit, and the next kind waits all the same.

What each kind's plans do when they fail is in its section.

### The stops

**At once:** disable the job. `enable` in place of `disable` reverses it. A night that is already running
goes on: let it end, since an abort leaves its lock held and its plan stopped, and takes no backup.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl "/job/IaC/job/Scheduled%20Secret%20Rotation/disable" -X POST
jcurl "/job/IaC/job/Scheduled%20Secret%20Rotation/api/json?tree=buildable" | jq .buildable
```

**Reading:** `false`.

**For longer:** `paused: true`, by [a switch commit](#a-switch-commit), stops every run before it does
anything, once its image is built. A paused night still pushes its run health, with
`secret_rotator_paused` 1, so `SecretRotatorStale` stays quiet. A disabled job pushes nothing, and
`SecretRotatorStale` fires once its last run is 48 h old.

**Two nights without a run raise `BackupOverdue`,** critical, for `srviac-secrets`, 52 hours after its
last file. That holds for a disabled job and for a paused one: neither takes a backup. The alert is
right, since a cold boot would start from that old file, and it clears with the next backup. A plan run
by hand takes one too. `openbao` stays quiet: its timer at 02:00 goes on.

### After the last kind

A clean night after the last kind of [the order](#the-order) ends the go-live. What comes next is
[`secret-rotator-post-go-live.md`](secret-rotator-post-go-live.md).
