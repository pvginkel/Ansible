# SecretRotator after the go-live

What is left once [`secret-rotator-go-live.md`](secret-rotator-go-live.md) has switched the kinds
on: the first rounds are read, the last secrets join, what the rotations made unneeded goes, and the
operator accepts the rotator.

| Section | Waits on |
| --- | --- |
| [1 — What the first rotations leave to check](#1--what-the-first-rotations-leave-to-check) | `terraform` on; `cephx` on, then a node update round that reboots the nodes |
| [2 — The secrets of production's Pilot](#2--the-secrets-of-productions-pilot) | every kind on, production's Pilot no longer held down |
| [3 — The hand-made Jenkins tokens](#3--the-hand-made-jenkins-tokens) | the first rotation of each `jenkins-token` leaf, and a day after it |
| [4 — The Jenkins credentials nothing reads](#4--the-jenkins-credentials-nothing-reads) | nothing |
| [5 — The first session in the rotator's screen, and the mock repository](#5--the-first-session-in-the-rotators-screen-and-the-mock-repository) | `manual` and `external` on |
| [6 — The Android signing keys](#6--the-android-signing-keys) | nothing |
| [7 — The operator's acceptance](#7--the-operators-acceptance) | sections 1 to 6, and every slice of the rotation |

Section 1 runs beside the last switches of the go-live. Section 2 closes the go-live: production's
Pilot is touched last. Sections 3 to 6 stand alone, in any order. Section 7 is the last action.

**Who runs it.** Agents run these steps in the project secret-rotation, by the operator's ruling
https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D1. Ansible's `CLAUDE.md` keeps its
own rules for everything else. The helpers (`bao`, `k`, `srviac`, `iacsh`, `jcurl`, `night`,
`stamp`, `rstart` and its siblings), the marks at the steps and the rules on secrets are in
[`secret-rotator-go-live.md` § How an agent runs a
step](secret-rotator-go-live.md#how-an-agent-runs-a-step).

## 1 — What the first rotations leave to check

### The first round of `terraform`

Waits on the kind's commit, as [`secret-rotator-kinds.md` §
`terraform`](secret-rotator-kinds.md#terraform) gives it. That section staggers the markers, so the
first round takes 14 nights. Each morning after one of them, read that night here, the first night
included.

What a night does:

- One marker a night, two on each of the first ten nights and on each fourteenth night after one of
  them, then each one 14 days after its rotation. A plan that fails before its commit is rolled back
  and due again the next night, beside that night's own marker.
- The commit, `rotate <keeper> (secret-rotator)`, lands on the deploy repo's `main`. Its push starts
  the Application's auto-sync, whose PreSync hook re-mints the credential. Where no sync of the
  commit has started within a minute, the `argocd.sync` step requests one itself, of the head of the
  branch that the Application follows. It waits at most 15 minutes for the sync.
- `claude-home`'s, on the fourteenth night, is the one that goes to `prd`: `kubecoder-prd` follows that
  branch, which otherwise only a promotion moves. Its commit is made over what production runs. `main`
  gets it first, and then `prd` moves to it. Nothing else that waits on `main` goes along
  (secret-rotation R183, [`design.md`](../../../AnsibleSpecs/secret-rotation/design.md) §3.7).
- From the hook's re-mint until the restart is Ready, the app's new connections to its database
  fail, for an S3 key its requests, and for a Keycloak client secret its sign-in (slice 048's ruling
  D1). No rotation has timed that window yet: the readings below do.
- The S3 reader and the three backup tokens restart nothing: the CronJob that reads each Secret takes the
  new credential at its next run. A backup token's scope holds no token between the hook's `DELETE`
  and its `PUT`. A `PUT` that fails errors `credential "<scope>" was deleted but not re-created`,
  and the sync fails with it.

**On the day before the fourteenth night,** see that a promotion of KubeCoder has brought `claude-home`'s
keeper file to `prd`, and stamp its marker anew where none has: [`claude-home`'s keeper
file](secret-rotator-kinds.md#claude-homes-keeper-file).

**1. Read the night's console.** It names the night's marker.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /^── terraform plan of/} p'
```

**Reading:** `terraform plan of rotator/terraform/<app>/<keeper> (<key>)`, then these `✓` lines,
then `rotated`:

- `commit a new <keeper> keeper to pvginkel/<Repo> · <sha7>: <keeper> = <UTC time> in <keeper
  file>`, the file its `tfwatch` line below names. `claude-home`'s ends on `on prd, and in main`;
- `sync Argo CD Application <app> · <sha7> synced by auto-sync: Synced`, or `Synced, Healthy` where
  nothing restarts. `by secret-rotator` is a sync the step requested itself, and the first one is
  the proof that Argo CD takes the step's request;
- `prove Terraform re-minted Secret <app>/<Secret> · Secret <app>/<Secret> changed`;
- the `kv.write` of the marker, then one `roll out <app>/deployment/<name> · Ready, Application
  <app> Healthy` per restart.

A consumer that did not come back is on the card. No `terraform` plan, or one that failed: [how a
plan fails](#how-a-terraform-plan-fails).

**2. Read the rotation from outside.** `tfwatch` takes the Application, the keeper, the repo, the
keeper file, the credential's resource in the hook's Terraform, and the workload the plan restarts.
Run the definition and the line of the night's marker in one call:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
tfwatch() { local app=$1 keeper=$2 repo=$3 file=$4 resource=$5 restart=$6 branch sha b
  branch=$(k -n argocd-prd get application "$app" -o json | jq -r '(.spec.source // first(.spec.sources[] | select(any(.helm.parameters[]?; .name == "hook.stage")))).targetRevision')
  sha=$(gh api "repos/pvginkel/$repo/commits?path=$file&sha=$branch&per_page=1" --jq '.[0].sha')
  gh api "repos/pvginkel/$repo/commits/$sha" \
    --jq '"\(.sha[:7]) \(.commit.committer.date) \(.commit.message | split("\n")[0])"'
  [ "$branch" = main ] || {
    gh api "repos/pvginkel/$repo/commits/$sha" --jq '"over \(.parents | map(.sha[:7]) | join(" ")), changes \(.files | map(.filename) | join(" "))"'
    k -n argocd-prd get application "$app" -o json | jq -r '.status.history[-2:][] | "synced \(.deployedAt) \(.revision[:7])"'
    gh api "repos/pvginkel/$repo/compare/main...$branch" --jq '"main lacks \(.ahead_by) commits of '"$branch"'"'
    for b in "$branch" main; do echo "$b:" $(gh api -H 'Accept: application/vnd.github.raw' "repos/pvginkel/$repo/contents/$file?ref=$b" | grep "\"$keeper\""); done; }
  k -n argocd-prd get application "$app" -o jsonpath='{.status.sync.revision}{.status.sync.revisions} {.status.sync.status} {.status.health.status}{"\n"}'
  k -n argocd-hooks get job "tf-presync-$app" -o jsonpath='{.status.completionTime}{"\n"}'
  k -n argocd-hooks logs "job/tf-presync-$app" | sed 's/\x1b\[[0-9;]*m//g' \
    | grep -E "tfvars file|rotation\.tfvars|$resource|Apply complete|No changes"
  [ -z "$restart" ] || { k -n "$app" get "$restart" -o jsonpath='{.spec.template.metadata.annotations.kubectl\.kubernetes\.io/restartedAt}{"\n"}'
    k -n "$app" get pods -o custom-columns='NAME:.metadata.name,READY:.status.conditions[?(@.type=="Ready")].lastTransitionTime'; }
  srviac "secret-rotator plan rotator/terraform/$app/$keeper" | grep 'plan of'; }
```

The lines, in the order of the nights. The last ten share the first ten nights. The fourteen markers at
`never` get no night and have no line here; Pilot's twelve are in [section
2](#2--the-secrets-of-productions-pilot).

```sh
tfwatch electronics-inventory-prd db ElectronicsInventoryDeploy config/prd/rotation.tfvars module.db.random_password.this deployment/electronics-inventory
tfwatch iot-prd db IotDeploy config/prd/rotation.tfvars module.db.random_password.this deployment/iotsupport
tfwatch keycloak-dev db HomelabAppsDeploy keycloak/config/dev/rotation.tfvars module.db.random_password.this deployment/keycloak
tfwatch guacamole-prd db HomelabAppsDeploy guacamole/config/prd/rotation.tfvars module.db.random_password.this deployment/guacamole
tfwatch keycloak-prd db HomelabAppsDeploy keycloak/config/prd/rotation.tfvars module.db.random_password.this deployment/keycloak
tfwatch 3dhouse-prd db 3DHouseDeploy config/prd/rotation.tfvars module.db.random_password.this deployment/3dhouse
tfwatch electronics-inventory-prd s3 ElectronicsInventoryDeploy config/prd/rotation.tfvars module.s3.homelab_s3_storage.this deployment/electronics-inventory
tfwatch iot-prd s3 IotDeploy config/prd/rotation.tfvars module.s3.homelab_s3_storage.this deployment/iotsupport
tfwatch 3dhouse-prd s3 3DHouseDeploy config/prd/rotation.tfvars module.s3.homelab_s3_storage.this deployment/3dhouse
tfwatch storage-prd backup_reader HomelabAppsDeploy storage/config/prd/rotation.tfvars homelab_s3_reader.backup_reader
tfwatch pgadmin-prd keycloak_client HomelabAppsDeploy pgadmin/config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/pgadmin
tfwatch youtrack-prd backups HomelabAppsDeploy youtrack/config/prd/rotation.tfvars homelab_backup_credential.backups
tfwatch postgres-pas-prd backups HomelabAppsDeploy postgres-pas/config/prd/rotation.tfvars homelab_backup_credential.backups
tfwatch kubecoder-prd claude_home KubeCoderDeploy config/prd/rotation.tfvars homelab_backup_credential.claude_home
tfwatch iot-prd keycloak_client IotDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/iotsupport
tfwatch dnsmasq-prd keycloak_client DnsmasqDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/dhcp-app
tfwatch electronics-inventory-prd keycloak_client ElectronicsInventoryDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/electronics-inventory
tfwatch fieldnotes-prd keycloak_client FieldnotesDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/fieldnotes
tfwatch zigbee2mqtt-prd keycloak_client Zigbee2mqttDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/zigbee-control
tfwatch iot-prd keycloak_client_admin IotDeploy config/prd/rotation.tfvars module.keycloak_client_admin.keycloak_openid_client.this deployment/iotsupport
tfwatch grafana-prd keycloak_client PlatformAddOnsDeploy grafana/config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/grafana
tfwatch 3dhouse-prd keycloak_client 3DHouseDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/3dhouse
tfwatch filexfer-prd keycloak_client HomelabAppsDeploy filexfer/config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/filebrowser
tfwatch recipe-import-prd keycloak_client RecipeImportDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/recipe-import
```

**Reading,** line by line of the output:

- The newest commit to the keeper file: the console's `<sha7>`, its time, then `rotate <keeper>
  (secret-rotator)`. Another commit names another writer of the file: read it.
- For `claude-home`, six more lines, which prove that its commit went to production alone:
  - `over <sha7>, changes config/prd/rotation.tfvars`: one parent, and no other file;
  - `synced <time> <sha7>` twice. The last is the commit, and the one before it is that parent, the
    commit production ran until then. Where a promotion or another renewal came since, look for the two
    further back in the Application's history;
  - `main lacks 0 commits of prd`;
  - `prd:` and `main:`, each with the keeper at the console's time. A later time on `main` is a keeper
    somebody set there by hand: it waits for a promotion.
- The Application: the commit or a later head of the branch it follows, then `Synced Healthy`.
  `grafana-prd` has several sources and prints a list of commits: the last one counts.
- The hook Job's completion time, then its log:
  - `with <n> tfvars file(s)`, and the `terraform … apply` line with a `-var-file` ending in the
    keeper file;
  - the resource's `Refreshing state...` line, its plan line, `# <resource> must be replaced` for a
    `random_password` or `# <resource> will be updated in-place` for the provider's resources, then
    its apply lines;
  - `Apply complete! Resources: …`. `No changes.` is a sync whose Terraform re-minted nothing, and
    the plan's proof then failed.

  The Job holds its latest run alone: a sync after the night's, an image-pin commit's, replaces it.
  Read the night's run then in Kibana or through the API
  ([`argocd.md`](argocd.md#a-replaced-hooks-log-kibana-or-the-api)).
- Where the plan restarts: the workload's `restartedAt`, the rotator's restart, after the hook Job's
  completion time, then the namespace's pods, each with its Ready time. The new pod's Ready time
  less the hook Job's completion time is about the window above: put it in the report.
- `terraform plan of <key> · due <date>`, 14 days after the night: the stamp.

**3. Read the CronJob consumers.** For the S3 reader and the three backup tokens, the proof is the
CronJob's next run after the rotation. Read it once that run is over:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for c in storage-prd/s3-mirror youtrack-prd/youtrack-backup postgres-pas-prd/postgres-backup kubecoder-prd/claude-home-backup; do
  k -n "${c%/*}" get cronjob "${c#*/}" -o jsonpath='{.metadata.name} {.status.lastScheduleTime} {.status.lastSuccessfulTime}{"\n"}'; done
```

**Reading:** for the night's marker, its CronJob's `lastSuccessfulTime` after its
`lastScheduleTime`, both after the rotation. A `lastSuccessfulTime` before its `lastScheduleTime` is
a run that failed: read its Job's log. `claude-home-backup` starts at 00:30 Dutch time, so it is read on
the morning after the next night.

**4. No environment of KubeCoder's restarted,** for `claude-home`'s night alone. The running environments
restart only when their controller does:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n kubecoder-prd get pods -l app.kubernetes.io/name=kubecoder-controller -o custom-columns='NAME:.metadata.name,STARTED:.status.startTime'
```

**Reading:** one pod, started before the night. One that started in the night: read [which environments
restarted](secret-rotator-kinds.md#which-environments-restarted), and what started it. The same night
can have renewed a key of KubeCoder's catalog, which restarts the controller too.

**Settles:**

- slice 048's V16, in AnsibleSpecs
  `slices/completed/048_rotation_terraform_kind/verification.json`: the first live rotation of each of
  the slice's ten markers, the five database passwords, the three S3 keys and the two backup tokens.
  3DHouse's two and `claude-home`'s came later and aren't among them. The ten rotate on nights 1 to 5,
  7, 8, 10, 12 and 13. Settle it when the thirteenth has read as above, its CronJob's run included;
- slice 078's V10, in AnsibleSpecs
  `slices/completed/078_rotation_of_a_stage_reached_by_promotion/verification.json`: the first renewal
  of `claude-home`'s upload token. Settle it when its night, the fourteenth or the later one it was
  stamped for, has read as above, its six lines, its CronJob's run and the controller's start included.

#### How a `terraform` plan fails

- **Before its commit,** its Telegram line ends `The run rolls it back; the leaf is due again.`
  Nothing changed. Find the cause by the error:
  - `pvginkel/<Repo> has no <keeper file> on main, or the token in rotator/terraform/credentials lacks
    the repository`: the check in [`secret-rotator-kinds.md` §
    `terraform`](secret-rotator-kinds.md#terraform) tells the two apart.
  - `pvginkel/<Repo> has no config/prd/rotation.tfvars on prd: no promotion has brought the keeper's
    wiring there yet`: [`claude-home`'s keeper
    file](secret-rotator-kinds.md#claude-homes-keeper-file).
  - `pvginkel/<Repo>: main lacks what prd has: <sha7> <subject>, …`: somebody committed to `prd` by
    hand. The rotator doesn't bring another's commit into `main`. Read what it is, and merge it into
    `main` by [`oidc-client.md`](oidc-client.md#add-an-oidc-client-to-an-app)'s rule on what is planned
    first.
  - `Argo Application <app> tracks <branch>, not main or prd`: the stage follows a third branch since.
- **After its commit,** its line says that it is not rolled back and stays stopped for
  `secret-rotator run <leaf>`. A keeper mints a new credential, so nothing undoes the commit. The
  nightly run leaves the plan alone: `not started: the leaf has its terraform plan in flight, on the
  card`. Find the cause by the failed step:
  - `pvginkel/<Repo>: main has the commit <sha7>, which prd was not seen to take: <why>`, for a stage
    that follows `prd`. Production still runs the old secret, unless GitHub moved `prd` and only its
    answer was lost. But the commit is in `main`, so the next promotion would take it along and renew the
    secret then, with no restart of what reads it. So take the plan up before anybody promotes, and
    tell the operator where it is KubeCoder's. It commits afresh over what production then runs. The
    commit that `main` already has stays there and does no harm.
  - `the sync of <app> at <sha7> ended Failed: …`, or no sync within 15 minutes: the hook's log, as
    above, and [`argocd.md`](argocd.md). A backup token's `was deleted but not re-created` is mended
    by the next sync, which creates the token again.
  - `Secret <app>/<Secret> did not change: the sync of <sha7> took <keeper> = <value> in
    pvginkel/<Repo> <keeper file>, and its Terraform re-minted nothing`: the `terraform/` beside the
    keeper file's `config/`, on the branch that the stage follows, does not pass
    `lookup(var.rotation_epoch, "<keeper>", null)` to the credential's resource, in `main.tf`, in
    `backup.tf` for `claude-home`'s or, for a Keycloak client of IotDeploy's, PilotDeploy's or
    RecipeImportDeploy's, in `keycloak.tf`.
  - A `roll out` that did not come Ready: the workload's pods and events.

  Once the cause is gone, take the plan up where it stopped, and answer `r` to retry:

  ```sh
  cd /work/Ansible && . scripts/rotator-agent.sh
  rstart rotator/terraform/<app>/<keeper>; rwait 60; rsee
  rsend r; rwait; rsee
  ```

  **Reading:** `Done: <key> of rotator/terraform/<app>/<keeper> rotated.`, then `rend`. Where it
  stopped before its proof passed, the proof commits a fresh keeper and waits for that commit's sync
  before the plan can stamp: the credential is re-minted once more.

### The second rotation of the Ceph keys

`client.k8s`'s key on prd came from the migration whose transcript exposed it. The first `cephx`
rotation moved the leaf to `client.k8s-b` and left that key valid, for every volume mounted before.
The second rotation re-keys `client.k8s`, and the exposed key ends there. It restarts nothing.

Waits on `cephx`'s first night, and then on a node update round that reboots the nodes. Mounts move
to `client.k8s-b` as their pods restart, and all of them move at such a round. `IaC/Scheduled
Update` runs weekly, and drains and reboots a node only when its update requires it.

**1. Has every mount moved?** After a round that rebooted nodes, run the monitors' sessions check of
[`secret-rotator-kinds.md` § `cephx`](secret-rotator-kinds.md#cephx), on prd.

**Reading:** `client.k8s: [] []`, and `client.k8s-b:` listing the k8s nodes. A node still listed for
`client.k8s`: restart the Ceph-backed pods on it, or wait for the next round that reboots it.

**2. Rotate.** **Can't be undone:** the old key of `client.k8s` ends, and Ceph keeps no copy. The
operator's answer that let `cephx` go on covers it
(https://pilot.ginbov.nl/projects/secret-rotation/project/blocks/D4), so it is not asked again. Only
the reading of step 1 stands before it.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart shared/prd/ceph-csi; rwait 60; rsee
```

**Reading:** `ASKS: Start it? [y/N]`, and the plan `cephx plan of user_id, user_key`. Then:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rsend y; rwait; rsee
bao kv get -mount=kv -field=user_id shared/prd/ceph-csi </dev/null
```

**Reading.**

- The mint reads `client.k8s re-keyed with client.k8s-b's caps`, every step is done, and then comes
  `Done: user_id, user_key of shared/prd/ceph-csi rotated.`, with the two `backup:` lines after it.
  Close it with `rend`.
- `user_id` reads `k8s` again. The user name is not a secret. The exposed key is gone.
- Too early, the mint refuses before any change: `the monitors list Ceph clients of client.k8s,
  which the plan would re-key, on <nodes>: restart the Ceph-backed pods there, or let the next
  update round that reboots them move them`. Answer `a`, then `y` to `Abort?`. It prints `Cancelled:
  nothing was changed.`, and takes its backup all the same. Close it with `rend` after `ENDED`, and
  go back to step 1.

**3. The shells that hold the old key.** A shell that sourced `scripts/setup-env.sh` before the
first rotation holds `client.k8s` and the exposed key in its `HOMELAB_CEPH_*`, which Ceph now
refuses. Source it again there.

**4. Dev,** if its old key should go sooner than its next rotation. Dev's `client.k8s` keeps its key
until then. To retire it now, after dev's first rotation and with srvk8sdev off, run step 2 with
`shared/dev/ceph-csi`. Dev then boots with every Secret on `client.k8s-b`, so its check finds no
client on `client.k8s`.

A rotation blocked later, on any night, is in [`openbao.md`](openbao.md) §5.

## 2 — The secrets of production's Pilot

These entries stand at `interval: never`, and each one's note in SecretRotator's
`src/secret_rotator/seed.yaml` opens on `On hold:` and says until when:

| Entry | Kind | What its rotation restarts | Goes back to |
| --- | --- | --- | --- |
| `eso/prd/youtrack/prd/webhook-token` | `random` | Fieldnotes, production's Pilot | 14 d |
| `eso/prd/pilot/prd/sync` | `random` | production's Pilot, production's KubeCoder controller | 14 d |
| `eso/prd/pilot/projects-token` | `random` | production's Pilot, Pilot dev, both KubeCoder controllers | 14 d |
| `eso/prd/pilot/prd/kubecoder` | `kubecoder-client` | production's Pilot | 365 d |
| `eso/prd/pilot/prd/vapid` | `external` | production's Pilot | 365 d, by hand |
| `eso/prd/kubecoder/prd/catalog#pilot-prd-db-readonly-password` | `external` | nothing | yearly |
| `eso/prd/pilot/dev/sync` | `random` | Pilot dev, dev's KubeCoder controller | 14 d |
| `eso/prd/pilot/dev/kubecoder` | `external` | Pilot dev | stays by hand |
| `rotator/terraform/pilot-prd/db` | `terraform` | production's Pilot | 14 d |
| `rotator/terraform/pilot-prd/keycloak_client` | `terraform` | production's Pilot, and its Core once promoted | 14 d |
| `rotator/terraform/pilot-prd/keycloak_client_service` | `terraform` | production's Pilot, and its tools once promoted | 14 d |
| `rotator/terraform/pilot-prd/keycloak_client_status_matrix` | `terraform` | production's status-matrix glue | 14 d |
| `rotator/terraform/pilot-prd/core_db` | `terraform` | production's Core, once promoted | 14 d, from the promotion that brings it |
| `rotator/terraform/pilot-prd/keycloak_client_projects` | `terraform` | production's Pilot and its Core, once promoted | 14 d, from the promotion that brings it |
| `rotator/terraform/pilot-prd/readonly` | `terraform` | nothing | stays by hand until the kind also writes its copy, then 14 d |
| `rotator/terraform/pilot-dev/core_db` | `terraform` | Pilot dev's Core | 14 d |
| `rotator/terraform/pilot-dev/db` | `terraform` | Pilot dev | 14 d |
| `rotator/terraform/pilot-dev/keycloak_client` | `terraform` | Pilot dev, its Core | 14 d |
| `rotator/terraform/pilot-dev/keycloak_client_projects` | `terraform` | Pilot dev, its Core | 14 d |
| `rotator/terraform/pilot-dev/keycloak_client_service` | `terraform` | Pilot dev, its tools | 14 d |

**No renewal here needs a promotion.** `pilot-prd` follows PilotDeploy's `prd`, and the rotator makes a
renewal's commit over what production runs, brings it into `main` and moves `prd` to it, with nothing
else of `main` (secret-rotation R183, the operator's answer D1;
[`design.md`](../../../AnsibleSpecs/secret-rotation/design.md) §3.7). What a promotion still has to bring
is two keepers that `prd` lacks, `core_db` and `keycloak_client_projects`, with their Secrets.

A restart of a KubeCoder controller restarts the running environments that hold the renewed value.

### 1. Is it time?

Production's waits on two things. Pilot dev's, step 4, waits on step 2 and on a quiet moment
alone.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
git -C /work/PilotDeploy fetch -q; git -C /work/PilotDeploy show origin/main:config/prd/values.yaml | grep -n '^heldDown' || echo 'not held'
git -C /work/PilotDeploy show origin/prd:config/prd/values.yaml | grep -n '^heldDown' || echo 'not held'
k -n argocd-prd get application pilot-prd -o jsonpath='{.status.sync.status} {.status.health.status}{"\n"}'
git -C /work/SecretRotator fetch -q; git -C /work/SecretRotator show origin/prd:src/secret_rotator/switches.yaml | grep -A 30 '^kinds_enabled'
```

**Reading.**

- `not held` twice, then `Synced Healthy`. `10:heldDown: true`: a promotion of PilotDeploy would
  take production's Pilot down, and it stays down. Stop: nothing of this section touches production,
  and nobody promotes PilotDeploy for it. The project that moves Pilot's data takes the line out,
  with its own promotion (https://pilot.ginbov.nl/projects/separate-apps/plan/t8).
- `kinds_enabled` holds every kind of the go-live's order.

### 2. PilotDeploy's test, first

`tests/terraform-test.py` in PilotDeploy fails when a Keycloak client has a keeper: `<stage> sets a
keeper on [...], which would re-mint its secret`. The rotator commits exactly that keeper at the
first renewal, so from then on the repo's `kc project test` is red. Nothing deployed breaks.

Mend the check: a client's keeper is the value `config/<stage>/rotation.tfvars` holds for it, or
none where it holds none. Then prove both cases. Put a keeper in `config/dev/rotation.tfvars` for
the second run, and take it out again:

```sh
cd /work/PilotDeploy && cexec iac tf-check && cexec iac tests/terraform-test.py
sed -i 's/^rotation_epoch = {}$/rotation_epoch = { keycloak_client = "2027-01-01T05:30:00Z" }/' config/dev/rotation.tfvars
cexec iac tests/terraform-test.py; git checkout -q config/dev/rotation.tfvars && git status -s
```

**Reading:** both runs print `ok: prd plans …`, `ok: dev plans …` and no `FAIL:` line, and `git
status` names the test alone. Commit it and push it to `main`: a commit that changes no Terraform
and no `.tfvars` lands with no plan Job
([`oidc-client.md`](oidc-client.md#add-an-oidc-client-to-an-app)). Pilot dev syncs all the same, as
at every push to `main`. `track_build.py --deploy` doesn't wait for that sync, since a test is on
none of the Application's paths, so read it:

```sh
k -n argocd-prd get application pilot-dev -o jsonpath='{.status.sync.status} {.status.operationState.phase} {.status.sync.revision}{"\n"}'
```

**Reading:** `Synced Succeeded <sha>`, within a few minutes. The hook's apply changes nothing, and
no pod restarts.

### 3. Production's four go back to their interval

A key at `never` has no stamp, so with an interval it would be due at once, and one night would
restart production's Pilot four times. Stamp the four so that they fall due on four nights, in the
order of the table, then give them their interval on the same day.

`eso/prd/pilot/projects-token` restarts Pilot dev too, every 14 days at 05:30 UTC. Give it its interval only once step 4 has set a quiet time for Pilot dev, or the
operator has agreed to that restart. Without either, leave it out of this step.

**a. The seed.** For each of the four: in SecretRotator's `seed.yaml`, the interval of the table,
and the `On hold:` note away; in `tests/test_seed.py`, the entry out of `ON_HOLD`; in AnsibleSpecs'
`secret-rotation/catalog.md`, the same in its row. `kc project test` in SecretRotator is green. Push
both. The build resets `prd` and rebuilds the `iac` image, as at every switch ([Going
live](secret-rotator-go-live.md#going-live)).

`eso/prd/pilot/prd/vapid#private_key` goes back to 365 d in the same commit. It keeps its note,
without `On hold:` and the sentences on the hold. In `tests/test_seed.py` its key moves from
`ON_HOLD` to `want` in `test_the_keys_rotated_outside_the_tool_are_external_at_365_days`. It is
`external`, so no night rotates it: stamped with the day its value was written, it asks for a new
key a year after.

**b. The stamps,** on the day the image is there, with `first` the coming night:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
first=<YYYY-MM-DD>
iacsh <<EOF
secret-rotator stamp eso/prd/youtrack/prd/webhook-token token --rotated-at $(date -d "$first -14 days" +%F)
secret-rotator stamp eso/prd/pilot/prd/sync token --rotated-at $(date -d "$first -13 days" +%F)
secret-rotator stamp eso/prd/pilot/projects-token token --rotated-at $(date -d "$first -12 days" +%F)
secret-rotator stamp eso/prd/pilot/prd/kubecoder token --rotated-at $(date -d "$first -362 days" +%F)
EOF
stamp eso/prd/pilot/prd/vapid private_key
srviac 'secret-rotator annotate'
```

**Reading:** four `<leaf>#token: rotation stamp <date>, was none` lines, and one of
`eso/prd/pilot/prd/vapid#private_key`. Then `annotate` lists `  change  rotation_<key>=…  (was …)` on
those five leaves, and nothing on another leaf. A line on another leaf: stop and read it, since the
apply would write it too.

**c. The entries:**

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
secret-rotator annotate --apply
for l in eso/prd/youtrack/prd/webhook-token eso/prd/pilot/prd/sync eso/prd/pilot/projects-token eso/prd/pilot/prd/kubecoder; do
  secret-rotator plan $l | grep 'plan of'; done
EOF
```

**Reading:** five `patched <leaf>` lines, then `random plan of token · due <date>` three times and
`kubecoder-client plan of token · due <date>`, on `first` and the three nights after it.

**d. Each morning,** read the night as [Going live](secret-rotator-go-live.md#going-live) gives it,
and Pilot:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
night | awk '/^(── |card: )/ {p = /plan of eso\/prd\/(pilot|youtrack)/} p'
k -n pilot-prd get pods -o custom-columns='NAME:.metadata.name,READY:.status.conditions[?(@.type=="Ready")].status,SINCE:.status.conditions[?(@.type=="Ready")].lastTransitionTime'
```

**Reading:** `rotated`, and Pilot's pods `True`, the restarted one since the night. After a night
that isn't clean, set `paused: true` where the next one could do harm.

- **`webhook-token`:** the Jenkins job `YouTrack/YouTrackConfiguration` sets the new token in
  YouTrack before Fieldnotes and Pilot restart. They refuse YouTrack's events in between.
- **`pilot/prd/sync` and `projects-token`:** an environment that holds the token is refused from
  Pilot's restart until its own.
- **`pilot/prd/kubecoder`:** the mint ends the old credential and has no undo. The operator's answer
  on `kubecoder-client` covers it. When the mint's answer is lost, mint by hand as
  [`secret-rotator-kinds.md` § `kubecoder-client`](secret-rotator-kinds.md#kubecoder-client) gives,
  for the client `pilot` and this leaf.

### 4. Pilot dev's seven, at a quiet moment

Pilot dev is in use day and night, so each of these runs by hand. Ask the operator for the moment,
and ask two more things in the same question:

- whether 05:30 UTC is a time at which Pilot dev is quiet. If so, the six with an interval in the
  table get it afterwards, as step 3 gives it, and the nightly run takes them from then on. In the
  test, its five markers leave `HELD`, and their notes go, with the test that holds each note to the
  Deployments it names;
- the act below that can't be undone.

**a. The six the rotator runs.** One at a time, the next one only after `Done`:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart eso/prd/pilot/dev/sync; rwait 60; rsee
rsend y; rwait; rsee
```

**Reading:** `Start it? [y/N]`, then `Done: token of eso/prd/pilot/dev/sync rotated.` Then `rend`,
and the same with the five markers under `rotator/terraform/pilot-dev/`: `db`, `core_db`,
`keycloak_client`, `keycloak_client_projects` and `keycloak_client_service`. Each of the five commits to
PilotDeploy's `main` and waits for Pilot dev's sync. Read each with `tfwatch` of
[section 1](#the-first-round-of-terraform). Their lines are these:

```sh
tfwatch pilot-dev db PilotDeploy config/dev/rotation.tfvars module.db.random_password.this deployment/pilot
tfwatch pilot-dev core_db PilotDeploy config/dev/rotation.tfvars module.core_db.random_password.this deployment/pilot-core
tfwatch pilot-dev keycloak_client PilotDeploy config/dev/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/pilot
tfwatch pilot-dev keycloak_client_projects PilotDeploy config/dev/rotation.tfvars module.keycloak_client_projects.keycloak_openid_client.this deployment/pilot
tfwatch pilot-dev keycloak_client_service PilotDeploy config/dev/rotation.tfvars module.keycloak_client_service.keycloak_openid_client.this deployment/pilot
```

Two things read otherwise than there. Each client secret restarts a second Deployment, `pilot-core` for
the first two and `pilot-tools` for the third, whose new pod is in the list of pods. And the last line
reads `never due: rotated by hand only` in place of a date, while the marker stands at `never`.

A failed one is taken up as [How a `terraform` plan fails](#how-a-terraform-plan-fails) gives.

**b. `eso/prd/pilot/dev/kubecoder`,** which no kind can renew yet: `kubecoder-client` reaches
production's controller alone. **Can't be undone, the operator is asked first:** the mint ends Pilot
dev's present credential at kubecoder-dev at once, and KubeCoder keeps no copy.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
new=$(bao kv get -mount=kv -field=token eso/prd/kubecoder/dev/client-token-bot </dev/null | tr -d '\n' | sed 's/^/Authorization: Bearer /' \
  | curl -fsS -H @- -H 'Content-Type: application/json' --data '{"name":"pilot"}' https://kubecoder-dev.home/clients | jq -j '.credential // empty')
[ -n "$new" ] && printf %s "$new" | bao kv patch -mount=kv eso/prd/pilot/dev/kubecoder token=- \
  && printf %s "$new" | bao kv patch -mount=kv eso/prd/kubecoder/prd/catalog pilot-kubecoder-dev-token=-
unset new
k -n pilot-dev annotate externalsecret pilot-kubecoder force-sync="$(date +%s)" --overwrite
k -n kubecoder-prd annotate externalsecret kubecoder-secret-catalog force-sync="$(date +%s)" --overwrite
```

**Reading:** a new `version` for each of the two leaves, and `annotated` twice. No `version`: the
mint failed or its answer was lost. Run the block again. It logs in as another client, `bot`, so a
lost answer does not lock it out.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n pilot-dev get externalsecret pilot-kubecoder -o jsonpath='{.status.refreshTime}{"\n"}'
k -n kubecoder-prd get externalsecret kubecoder-secret-catalog -o jsonpath='{.status.refreshTime}{"\n"}'
k -n pilot-dev rollout restart deployment/pilot && k -n pilot-dev rollout status deployment/pilot --timeout=10m
bao kv get -mount=kv -field=token eso/prd/pilot/dev/kubecoder </dev/null | tr -d '\n' | sed 's/^/Authorization: Bearer /' \
  | curl -sS -o /dev/null -w '%{http_code}\n' -H @- https://kubecoder-dev.home/clients
stamp eso/prd/pilot/dev/kubecoder token
```

**Reading:** two times after the block before it, `successfully rolled out`, `200`, and
`eso/prd/pilot/dev/kubecoder#token: rotation stamp <today>, was …`.

A running environment that holds the copy keeps the ended credential until production's KubeCoder
controller next starts. When that can't wait, restart it at a moment at which little runs:
`k -n kubecoder-prd rollout restart deployment/kubecoder-controller`.

### 5. The password of production's Pilot database, once

The password of the role `pilot_prd_db` is older than the mask that keeps it out of the log of the
backend's `migrate` init container. So it is renewed once by hand, as soon as step 1 holds, and every 14
days after that. It needs no promotion: nobody starts `PilotApp/Promote-PRD` for it.

**a. What must hold before it.** Step 1's reading, and this, on the day itself:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan rotator/terraform/pilot-prd/db'
git -C /work/PilotDeploy fetch -q; git -C /work/PilotDeploy log --oneline origin/main..origin/prd | wc -l
git -C /work/PilotDeploy show origin/prd:config/prd/values.yaml | grep '^  pilot:'
k -n pilot-prd logs deploy/pilot -c migrate | grep -oE '://[^:@/ ]+:[^@ ]+@' | sed -E 's/:\*\*\*@$/ masked/; t; s/.*/IN CLEAR/' | sort | uniq -c
```

**Reading.**

- `terraform plan of password · never due: rotated by hand only`, and a description that ends on `The
  commit goes to prd, the branch production runs, and into main: no promotion is needed, and nothing
  else of main goes along.` Then the steps of [`secret-rotator-kinds.md` §
  `terraform`](secret-rotator-kinds.md#terraform), with `roll out pilot-prd/deployment/pilot` and no
  `you` line.
- `0`: `main` has every commit that `prd` has. Another number is a commit that somebody made on `prd` by
  hand, and the plan would stop before its own ([how a plan fails](#how-a-terraform-plan-fails)).
- `:prd-51` or later, the first image with the mask, as `:prd-359` on 2027-01-01.
- `1 ://pilot_prd_db masked`, or another count of it, and no `IN CLEAR`. The block prints no password.
  `IN CLEAR`, or no line at all: stop, since the restarted pod would log the new password.

**b. Can't be undone, the operator is asked first:** the old password ends at the hook's re-mint, and a
keeper has no undo. From there until the restart is Ready, production's Pilot can't reach its database;
the first round's readings say for how long. Ask for their yes and for a moment, and for
[`readonly`](#6-pilots-other-terraform-made-secrets) in the same question.

**c. Renew it.** The plan runs on srviac, so it goes on while Pilot restarts.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart rotator/terraform/pilot-prd/db; rwait 60; rsee
```

**Reading:** `ASKS: Start it? [y/N]`, and the plan of a. Then:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rsend y; rwait; rsee
```

**Reading:** the `✓` lines of [section 1](#the-first-round-of-terraform), of which the first ends on `in
config/prd/rotation.tfvars on prd, and in main`, then `Done: password of rotator/terraform/pilot-prd/db
rotated.` Close it with `rend`. A failed one is taken up as [How a `terraform` plan
fails](#how-a-terraform-plan-fails) gives.

**d. Read it on `prd` and on `main`,** with `tfwatch` of [section 1](#the-first-round-of-terraform):

```sh
tfwatch pilot-prd db PilotDeploy config/prd/rotation.tfvars module.db.random_password.this deployment/pilot
```

**Reading:** as there, with the six lines that `claude-home`'s has: one commit over what production ran
until then, `main lacks 0 commits of prd`, and the same time behind `prd:` and `main:`. The last line
still reads `never due: rotated by hand only`. Then run the last command of a again: it must read `masked`
alone.

**e. Its 14 days** come with step 6's b, in the same commit. Where those wait, they come alone, in the
same way. The renewal has stamped it, so it takes no stamp, and falls due 14 days after it.

### 6. Pilot's other Terraform-made secrets

Each of these stands at `never` until its own hold is over. Their renewals need no promotion either.

| Marker under `rotator/terraform/` | Secret | What takes it off hold |
| --- | --- | --- |
| `pilot-prd/keycloak_client` | `keycloak-client` | step 1 |
| `pilot-prd/keycloak_client_service` | `keycloak-client-service` | step 1 |
| `pilot-prd/keycloak_client_status_matrix` | `keycloak-client-status-matrix` | step 1 |
| `pilot-prd/core_db` | `pilot-core-db` | step 1, and the promotion that ends the hold has run: production has neither the keeper nor the Secret before it |
| `pilot-prd/keycloak_client_projects` | `keycloak-client-projects` | the same |
| `pilot-prd/readonly` | `pilot-db-readonly` | step 1 lets it be renewed by hand, with c. It gets its 14 days once the kind also writes the copy in KubeCoder's production catalog |
| `pilot-dev/db` | `pilot-db` | a time is set at which Pilot dev is quiet. Until then it is renewed by hand, in [step 4](#4-pilot-devs-seven-at-a-quiet-moment) |
| `pilot-dev/core_db` | `pilot-core-db` | the same |

**a. Has the promotion brought the two?**

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
git -C /work/PilotDeploy fetch -q; git -C /work/PilotDeploy grep -hoE 'rotation_epoch, "[a-z_]+"' origin/prd -- terraform | sort
k -n pilot-prd get secret pilot-core-db keycloak-client-projects -o name
```

**Reading:** seven keepers, `core_db` and `keycloak_client_projects` among them, and both Secrets. Five
keepers and two times `NotFound`, as on 2027-01-01: the promotion hasn't run, and those two stay at
`never`. The first three of the table don't wait for it.

**b. The five get their 14 days,** with `pilot-prd/db` of step 5, as [step
3](#3-productions-four-go-back-to-their-interval) gives it: the interval in `seed.yaml` and the note away,
the marker out of `HELD` in `tests/test_seed.py`, the same in the catalog's row, then the push and the
build. In the same work, correct what calls them held: the paragraph **Every keeper is on hold** in
PilotDeploy's README, and the table of the fourteen in [`secret-rotator-kinds.md` §
`terraform`](secret-rotator-kinds.md#terraform).

Each restarts a part of production's Pilot, so they get five nights, as step 3's do. `first` is the
first of them. Choose it so that none of the five is a night of step 3's entries or of `pilot-prd/db`:
those come back every 14 days. Leave out of both blocks what a has left at `never`.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
first=<YYYY-MM-DD>
iacsh <<EOF
secret-rotator stamp rotator/terraform/pilot-prd/keycloak_client client_secret --rotated-at $(date -d "$first -14 days" +%F)
secret-rotator stamp rotator/terraform/pilot-prd/keycloak_client_service client_secret --rotated-at $(date -d "$first -13 days" +%F)
secret-rotator stamp rotator/terraform/pilot-prd/keycloak_client_status_matrix client_secret --rotated-at $(date -d "$first -12 days" +%F)
secret-rotator stamp rotator/terraform/pilot-prd/core_db password --rotated-at $(date -d "$first -11 days" +%F)
secret-rotator stamp rotator/terraform/pilot-prd/keycloak_client_projects client_secret --rotated-at $(date -d "$first -10 days" +%F)
EOF
srviac 'secret-rotator annotate'
```

**Reading:** five `<leaf>#<key>: rotation stamp <date>, was none` lines. Then `annotate` lists `  change
rotation_<key>=…  (was …)` on those five leaves, on `pilot-prd/db` and, for c's copy, on KubeCoder's
catalog, and nothing on another leaf. Apply it as step 3's c does, and read the plans of the six:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
iacsh <<'EOF'
secret-rotator annotate --apply
for l in db core_db keycloak_client{,_projects,_service,_status_matrix}; do secret-rotator plan rotator/terraform/pilot-prd/$l | grep 'plan of'; done
EOF
```

**Reading:** a `patched <leaf>` line per leaf, then six lines `terraform plan of <key> · due <date>`: the
five on `first` and the four nights after it, `pilot-prd/db` 14 days after step 5. Each morning, read the
night with `tfwatch`, as step 5's d:

```sh
tfwatch pilot-prd keycloak_client PilotDeploy config/prd/rotation.tfvars module.keycloak_client.keycloak_openid_client.this deployment/pilot
tfwatch pilot-prd keycloak_client_service PilotDeploy config/prd/rotation.tfvars module.keycloak_client_service.keycloak_openid_client.this deployment/pilot
tfwatch pilot-prd keycloak_client_status_matrix PilotDeploy config/prd/rotation.tfvars 'module.keycloak_client_status_matrix.*keycloak_openid_client.this' deployment/pilot-status-matrix
tfwatch pilot-prd core_db PilotDeploy config/prd/rotation.tfvars module.core_db.random_password.this deployment/pilot-core
tfwatch pilot-prd keycloak_client_projects PilotDeploy config/prd/rotation.tfvars module.keycloak_client_projects.keycloak_openid_client.this deployment/pilot
```

Once promoted, the first and the last restart `pilot-core` too, and the second `pilot-tools`.

**c. `readonly`, by hand, with its copy.** No pod reads the Secret. PilotApp's environments read a copy of
the password, `eso/prd/kubecoder/prd/catalog#pilot-prd-db-readonly-password`, which no kind writes yet. So
the two are renewed together, once now and then once a year, when the copy's entry falls due.

**Can't be undone, the operator is asked first:** the old password ends at once, and an environment that
holds the copy can't read production's database until the controller's restart restarts that environment
too. Step 5's question asks for it as well.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart rotator/terraform/pilot-prd/readonly; rwait 60; rsee
rsend y; rwait; rsee
```

**Reading:** `Done: password of rotator/terraform/pilot-prd/readonly rotated.` Then `rend`, and the copy,
at once:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
new=$(k -n pilot-prd get secret pilot-db-readonly -o jsonpath='{.data.password}' | base64 -d)
[ -n "$new" ] && printf %s "$new" | bao kv patch -mount=kv eso/prd/kubecoder/prd/catalog pilot-prd-db-readonly-password=- \
  && stamp eso/prd/kubecoder/prd/catalog pilot-prd-db-readonly-password
unset new
k -n kubecoder-prd annotate externalsecret kubecoder-secret-catalog force-sync="$(date +%s)" --overwrite
```

**Reading:** a new `version`, `eso/prd/kubecoder/prd/catalog#pilot-prd-db-readonly-password: rotation stamp
<today>, was …` and `annotated`. No `version`: nothing was written, so run the block again.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k -n kubecoder-prd get externalsecret kubecoder-secret-catalog -o jsonpath='{.status.refreshTime}{"\n"}'
k -n kubecoder-prd rollout restart deployment/kubecoder-controller && k -n kubecoder-prd rollout status deployment/kubecoder-controller --timeout=10m
```

**Reading:** a time after the block before it, then `successfully rolled out`. Run the restart only once
the time is a new one. [Which environments restarted](secret-rotator-kinds.md#which-environments-restarted)
reads what followed, with `renewed=kubecoder-secret-catalog/pilot-prd-db-readonly-password`. Then read the
keeper's commit, as step 5's d:

```sh
tfwatch pilot-prd readonly PilotDeploy config/prd/rotation.tfvars 'module.readonly.*random_password.this'
```

**The copy's entry goes to 365 days** with b's commit: in `seed.yaml` its `interval: never` goes, and from
its note `On hold:` with what it says of the hold. In `tests/test_seed.py` its key moves from `ON_HOLD` to
`want` in `test_the_keys_rotated_outside_the_tool_are_external_at_365_days`, and in the catalog its row
says the same.

## 3 — The hand-made Jenkins tokens

A `jenkins-token` leaf's first rotation mints a token named `<leaf>#<key>`, beside the token the
leaf held before. It revokes no token that was made by hand. Those go here, each once its leaf has
rotated and nothing uses it any more. All are tokens of the account `admin`:

| Token | The leaf whose first rotation replaces it |
| --- | --- |
| OpenBao | `eso/prd/infra-statistics/prd/jenkins#token` |
| Claude | `eso/prd/jenkins-mcp/prd/config#token` |
| JenkinsTelegramBot | `eso/prd/jenkins-notifications-bridge/prd/config#jenkins-token` |
| wrkdev | `eso/prd/kubecoder/prd/catalog#jenkins-token` |
| VersionPoller | `eso/prd/version-poller/prd/jenkins#token` |
| Secret Rotator | `rotator/jenkins#token`: [later](#secret-rotator-later) |

**1. List the tokens.** Jenkins' JSON API shows nothing of them. The account's security page does,
by id, name, use count and last use. The environment's `JENKINS_USER` is `admin`, so an agent can
read it:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
tokens() { jcurl /user/admin/security/ | tr '\n' ' ' | sed 's/<div id="/\n&/g' \
  | sed -nE 's/^<div id="([0-9a-f-]{36})" class="token-card.*class="token-name">([^<]+)<.*tooltip="([^"]*)"[^>]*>Last used.*token-use-counter">([0-9]+)<.*/\1 | \2 | \4 uses | last \3/p'; }
date; tokens
iacsh <<'EOF'
for l in eso/prd/infra-statistics/prd/jenkins eso/prd/jenkins-mcp/prd/config eso/prd/jenkins-notifications-bridge/prd/config \
    eso/prd/kubecoder/prd/catalog eso/prd/version-poller/prd/jenkins rotator/jenkins; do echo "$l"; secret-rotator plan $l | grep 'jenkins-token plan of'; done
EOF
```

**Reading.**

- A line for each hand-made token, and one named `<leaf>#<key>` for each leaf that has rotated. The
  page's times are Dutch time. A token that was never used is not in the list.
- `jenkins-token plan of <key> · due <date>`: the leaf has rotated. `due: never rotated`: it has
  not, and its token stays.

**2. Run it again a full day later.** VersionPoller's CronJob runs once a day, so a shorter wait
proves nothing for it.

**Reading:** the token's count is the same as the day before. A count that rose means something
still uses the token. Find it before you revoke:

- `wrkdev`, one more use for each `jcurl` of yours: your own environment still holds the old token.
  Restart it with `kc env restart`, after `queue_resume_nudge`, and take the day again.
- Else a consumer that did not take the new token: its ExternalSecret, then the start of its pods.

**3. Revoke.** **Can't be undone, the operator is asked first,** once for all the tokens that are
ready: Jenkins never shows a token again, and a consumer that was missed fails its login from then
on. With the id from the list, for one token at a time:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
jcurl /user/admin/descriptorByName/jenkins.security.ApiTokenProperty/revoke \
  --data-urlencode 'tokenUuid=<id>' -o /dev/null -w '%{http_code}\n'
```

**Reading:** `200`, and step 1's list no longer has the token. The list is the check: Jenkins
answers `200` for an id it doesn't hold too.

Slice 047's V09 and V19 say that a leaf's first rotation revokes the old token. The slice's close-out,
D1, changed that: this step does it, and neither criterion waits for it.

**4. `shared/jenkins/admin-password` goes,** after OpenBao is revoked. The leaf holds that token and
no password. **Can't be undone, the operator is asked first,** in the question of step 3: a metadata
delete takes every version.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
k get externalsecrets.external-secrets.io -A -o json \
  | jq -r '.items[] | select(any(.spec.data[]?; .remoteRef.key == "shared/jenkins/admin-password")) | .metadata.namespace + "/" + .metadata.name'
```

**Reading:** nothing. `infra-statistics-prd/infra-statistics-secrets`: infra-statistics still reads
it, so its own token leaf ([`jenkins-token`, Prepare](secret-rotator-kinds.md#jenkins-token)) is not
merged or not synced. Stop. Else:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao kv metadata delete -mount=kv shared/jenkins/admin-password </dev/null
```

**Reading:** `Success! Data deleted (if it existed)`.

**5. The leaf leaves the seed,** in one commit to SecretRotator: `seed.yaml`, `store-keys.json`, and
the tests that name it (`grep -rn shared/jenkins/admin-password src tests`). In AnsibleSpecs'
`secret-rotation/catalog.md`, its row says when it was deleted. `kc project test` is green. Push
both. Once the image is rebuilt:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator annotate'
```

**Reading:** no `absent from the store, skipped: shared/jenkins/admin-password`, which stood there
from the delete until now.

### Secret Rotator, later

`Secret Rotator` is the token the rotator itself logs in with. Its leaf, `rotator/jenkins`, rotates
once a year, so its first rotation comes a year after its stamp of the go-live. The nightly run does
that by itself and asks nobody, so nothing reminds of the old token.

[Section 7](#7--the-operators-acceptance) rotates every leaf by hand, this one too. Revoke the token
after that, by steps 1 to 3. When the operator leaves this leaf out of section 7, set a timer for a
week after the day it falls due, and say so in the report:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan rotator/jenkins' | grep 'plan of'
kc timer create --title 'Revoke the Jenkins token Secret Rotator' --at <YYYY-MM-DD>T09:00:00+01:00 --prompt-file - <<'EOF'
Work "Secret Rotator, later" of docs/runbooks/secret-rotator-post-go-live.md, section 3: check that
rotator/jenkins has rotated, ask the operator, and revoke the token Secret Rotator.
EOF
kc timer list
```

## 4 — The Jenkins credentials nothing reads

Twenty-five credentials in Jenkins' own store were left behind when the pipelines moved to OpenBao, and
no pipeline takes one from there. The pipelines read `kv/jenkins/`, or need the value no more. Step 1
has their ids. On 2026-12-31 `OPENAI_API_KEY` was gone already.

**1. Which are there, and does anything use them?**

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
ids='OPENAI_API_KEY_DESIGN_ASSISTANT_UAT|OPENAI_API_KEY|gmail-credentials|CALENDAR_BEARER_TOKEN|MQTT_PASSWORD|WIFI_PASSWORD'
ids+='|MyDownloadsClient_keystore_secret|ScanToPdfClient_keystore_secret|OPENAI_API_KEY_CI_CD'
ids+='|IOTSUPPORT_CLIENT_ID|IOTSUPPORT_CLIENT_SECRET|S3_ENDPOINT_URL|S3_ACCESS_KEY_ID|S3_SECRET_ACCESS_KEY'
ids+='|ELASTICSEARCH_CLUSTER_URL|ELASTICSEARCH_USERNAME|ELASTICSEARCH_PASSWORD'
ids+='|KEYCLOAK_TEST_BASE_URL|KEYCLOAK_TEST_REALM|KEYCLOAK_TEST_OIDC_TOKEN_URL|KEYCLOAK_KENSHO_TEST_REALM'
ids+='|KEYCLOAK_TEST_IOTSUPPORT_ADMIN_CLIENT_ID|KEYCLOAK_TEST_IOTSUPPORT_ADMIN_CLIENT_SECRET'
ids+='|KEYCLOAK_TEST_DESIGN_ASSISTANT_ADMIN_CLIENT_ID|KEYCLOAK_TEST_DESIGN_ASSISTANT_ADMIN_CLIENT_SECRET'
jcurl '/credentials/store/system/domain/_/api/json?tree=credentials[id,typeName,fingerprint[usage[name]]]' \
  | jq -r --arg ids "^($ids)$" '.credentials[] | select(.id | test($ids))
    | "\(.id) | \(.typeName) | used by: \([.fingerprint.usage[]?.name] | join(", "))"'
jobs=$(jcurl '/api/json?tree=jobs[_class,url,jobs[_class,url,jobs[_class,url]]]' \
  | jq -r '.. | objects | select(.url? and (._class | test("Folder") | not)) | .url' | sort -u)
for u in $jobs; do jcurl "${u#"$JENKINS_URL"}config.xml" \
  | grep -owE "$ids" | sort -u | sed "s|^|$u |"; done; echo swept
for p in configure configureSecurity/ configureTools/ cloud/Kubernetes/configure; do
  jcurl "/manage/$p" | grep -oE "value=\"($ids)\"" | sort -u | sed "s|^|$p |"; done; echo 'settings read'
```

Then search each id in Gitblit (`mcp__gitblit__file_search`), which holds every repository's default
branch.

**Reading.**

- `<id> | <type> | used by: ` with nothing behind it, for each that is still there. A job named
  there is a build that took the credential.
- `swept` alone: no job's configuration names one.
- `settings read`, after a line for each that Jenkins' own settings name. Jenkins itself uses such a
  credential, and it stays. On 2027-01-01 there was one, `configure value="gmail-credentials"`: the
  login of the Extended E-mail plugin's mail account at smtp.gmail.com, with which no job sends mail.
- No Jenkinsfile and no shared library in Gitblit takes one from Jenkins' store. Text about Gmail in an
  app's own code is no use of the credential. Nor is an environment variable of the same name, such as
  `MQTT_PASSWORD` or `S3_ACCESS_KEY_ID`, which apps, charts and Jenkinsfiles fill from OpenBao or with a
  value of their own. A Jenkinsfile that takes one has its id as a `credentialsId`, or in a `credentials()`.
- Any use by a pipeline: that credential stays, and the pipeline moves to OpenBao first: the value under
  a leaf of `kv/jenkins/`, with its entry in the seed ([`openbao.md`](openbao.md#a-new-leaf)), and
  `withVault` in the Jenkinsfile.

**2. Delete.** **Can't be undone, the operator is asked first,** once for all that are left: Jenkins
never gives a credential's value back. It takes the copy out of Jenkins and ends nothing where the
credential opens something, such as at OpenAI or on the MQTT broker. Whether a key should end there too
belongs in the same question.

`gmail-credentials` is not in the block, since Jenkins' mail account logs in with it. The same question
asks whether Jenkins needs that account at all. Where it doesn't, the account's credentials are emptied
first, under Manage Jenkins → System → Extended E-mail Notification, and then it is deleted as the
others are.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
for id in OPENAI_API_KEY_DESIGN_ASSISTANT_UAT CALENDAR_BEARER_TOKEN MQTT_PASSWORD WIFI_PASSWORD \
  MyDownloadsClient_keystore_secret ScanToPdfClient_keystore_secret OPENAI_API_KEY_CI_CD \
  IOTSUPPORT_CLIENT_ID IOTSUPPORT_CLIENT_SECRET S3_ENDPOINT_URL S3_ACCESS_KEY_ID S3_SECRET_ACCESS_KEY \
  ELASTICSEARCH_CLUSTER_URL ELASTICSEARCH_USERNAME ELASTICSEARCH_PASSWORD \
  KEYCLOAK_TEST_BASE_URL KEYCLOAK_TEST_REALM KEYCLOAK_TEST_OIDC_TOKEN_URL KEYCLOAK_KENSHO_TEST_REALM \
  KEYCLOAK_TEST_IOTSUPPORT_ADMIN_CLIENT_ID KEYCLOAK_TEST_IOTSUPPORT_ADMIN_CLIENT_SECRET \
  KEYCLOAK_TEST_DESIGN_ASSISTANT_ADMIN_CLIENT_ID KEYCLOAK_TEST_DESIGN_ASSISTANT_ADMIN_CLIENT_SECRET; do
  jcurl "/credentials/store/system/domain/_/credential/$id/config.xml" -X DELETE -o /dev/null -w "$id %{http_code}\n"; done
```

**Reading:** `200` for each, and step 1's list no longer has them. A pipeline that later fails for
want of one gets a new value in OpenBao, as above.

**What stays,** whatever a list of unused credentials says: the GitHub login that every pipeline
checks out with, the Vault AppRole, the Kubernetes service account tokens, the controller's SSH key,
and what the GitHub plugin made for itself. The Vault AppRole shows no use either: the plugin that
reads it records none.

## 5 — The first session in the rotator's screen, and the mock repository

**1. The first session.** Waits on `manual` and `external`, which give the screen its due keys. It
may have happened during the go-live already, which hands the operator work there. Then ask only for
the report.

**The operator's:** run the VS Code task **secret-rotator ui (srviac)**, open one box that is due,
and work it to its end. For a first one, an `external` key whose procedure is done, with **Done**,
is enough. Then `q`, which closes the screen once the backup after the plan has ended. They report:
the list came up, which key they worked, and that its box read `done`.

An agent then checks that the session reached the store:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator plan <leaf>' | grep 'plan of'
```

**Reading:** the key's plan is due one interval from the day of the session.

**Settles:** slice 051's V05, in AnsibleSpecs
`slices/completed/051_secret_rotator_ui/verification.json`: the UI runs on srviac under the
rotator's AppRole, from the `iac` image, and the VS Code task is the way in.

**2. The mock repository goes.** `pvginkel/SecretRotatorMock` was the screen's design in code. The
shipped UI replaced it. **Can't be undone, the operator is asked first.** GitHub can restore a
deleted repository for up to 90 days, from the owner's settings, and not after that.

The environment's own GitHub token may not delete a repository. The login of `gh` in the home folder
has the scope for it, so the question names that login. When the operator would rather not have it
used, the delete is **the operator's:** the repository's Settings → General → Delete this
repository, and they report that it is gone.

```sh
GH_TOKEN= gh auth status 2>&1 | grep -E 'Logged in|scopes'
GH_TOKEN= gh repo view pvginkel/SecretRotatorMock --json name,visibility,pushedAt
```

**Reading:** a login whose scopes hold `'delete_repo'`, and `"pushedAt":"2026-10-05…"`. A later push
is work that nobody expected: stop and ask. Then:

```sh
GH_TOKEN= gh repo delete pvginkel/SecretRotatorMock --yes
gh api repos/pvginkel/SecretRotatorMock --jq .name
for d in /work/scratch/secret-rotator-tui /work/scratch/secret-rotator-tui-1; do [ -d "$d" ] && git -C "$d" status -s; ls -d "$d"; done
```

**Reading:** nothing from the delete, which prints no line without a terminal, then `HTTP 404`. The
clones are only in the environment that made them: `No such file or directory` is no fault. One that
is there and prints no change goes with `rm -r`. Gitblit's mirror of the repository is not checked
here: look whether it still lists it, and raise it when it does.

**Settles:** slice 051's V16, in the same file: the repository and its clones are deleted.

## 6 — The Android signing keys

The release builds of MyDownloadsClient and ScanToPdfClient sign with the `keystore.jks` at the root
of each repository. Both have a password that was typed by hand and is not theirs alone. Each gets a
generated one. The signing key inside stays the same, so a new build still installs over the current
app.

| | MyDownloads | ScanToPdf |
| --- | --- | --- |
| `repo` | `MyDownloadsClient` | `ScanToPdfClient` |
| `app` | `mydownloads` | `scantopdf` |
| Job | `MyDownloads/MyDownloadsClient` | `ScanToPdf/ScanToPdfClient` |
| Leaf | `jenkins/mydownloads-android-keystore#password` | `jenkins/scantopdf-android-keystore#password` |

Work one app to its end before the other. `keytool` is in the tool container `java`.

**1. Get the repository, and look at the store's form:**

```sh
r=<repo>; d=/work/scratch/$r
[ -d $d ] || git clone -q https://github.com/pvginkel/$r $d; git -C $d pull -q --ff-only
head -c 4 $d/keystore.jks | xxd -p; xxd -s 8 -l 4 -p $d/keystore.jks; git -C $d status -s
```

**Reading:** `feedfeed`, the JKS form, then the number of entries in it, and no change. On
2026-12-31 MyDownloadsClient's held one entry and ScanToPdfClient's two. A JKS store has a password
of its own and one for each key, and the build passes the same value as both. So the block below
changes each of them. `3082…` is PKCS12, which has one password for all: leave the `keytool
-keypasswd` out.

**2. The new password, the leaf and the commit, in one call.** From the leaf's write until the push,
a build can't sign. The passwords go in on stdin and into `keytool` as variables of that one
process:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
r=<repo> leaf=jenkins/<app>-android-keystore
cd /work/scratch/$r && new=$(openssl rand -base64 24)
{ bao kv get -mount=kv -field=password "$leaf" </dev/null | tr -d '\n'; printf '\n%s\n' "$new"; } | cexec java sh -c '
  cd "$1" && IFS= read -r OLD && IFS= read -r NEW && export OLD NEW && cp keystore.jks keystore.new || exit 1
  keys() { keytool -list -v -keystore "$1" -storepass:env "$2" 2>/dev/null | grep -E "^(Alias name|Entry type)|SHA256:"; }
  keys keystore.jks OLD
  keytool -storepasswd -keystore keystore.new -storepass:env OLD -new:env NEW 2>/dev/null || exit 1
  for a in $(keytool -list -keystore keystore.new -storepass:env NEW 2>/dev/null | sed -n "s/, .*PrivateKeyEntry.*//p"); do
    keytool -keypasswd -alias "$a" -keystore keystore.new -storepass:env NEW -keypass:env OLD -new:env NEW 2>/dev/null &&
    keytool -certreq -alias "$a" -keystore keystore.new -storepass:env NEW -keypass:env NEW >/dev/null 2>&1 &&
    echo "$a: new password" || { echo "$a: not changed"; exit 1; }
  done
  [ "$(keys keystore.jks OLD)" = "$(keys keystore.new NEW)" ] && echo "same keys"' sh "$PWD" \
  && printf %s "$new" | bao kv patch -mount=kv "$leaf" password=- \
  && mv keystore.new keystore.jks \
  && git commit -qm 'keystore.jks: a generated password in place of the old one; the signing key is the same' -- keystore.jks \
  && git push -q && git log -1 --format='pushed %h'
unset new; git status -s
```

**Reading.**

- Each entry's alias, its type and the SHA-256 of its certificate, `mydownloads` among them in both
  stores. Then `<alias>: new password` for each, and `same keys`.
- The leaf's new `version`, one higher than before. Note the old one for step 5.
- `pushed <sha7>`, and no change left.
- `<alias>: not changed`: that key has another password than the store. Nothing was written or
  pushed. Remove `keystore.new`. When the alias is not `mydownloads`, no build signs with it: ask
  the operator whether the entry can go.
- It stops after the `version`: the leaf is ahead of the repository. Finish the `mv`, the commit and
  the push by hand at once, or put the leaf back with `bao kv rollback -mount=kv -version=<old>
  <leaf>`.

**3. The build signs:**

```sh
cd /work/scratch/<repo> && track_build.py <job> --hash "$(git rev-parse HEAD)"
```

**Reading:** `SUCCESS`, and `app-release.apk` among the build's artifacts. The build starts the ones
that carry the APK to the app's own site. A failure in `apksigner sign` with a wrong password: put
the leaf back as above, `git revert` the commit, push, and read the console.

**4. The APK installs. The operator's:** on the phone, install the new build over the app that is
there. MyDownloads offers it itself. ScanToPdf's is at
`https://jenkins.webathome.org/job/ScanToPdf/job/ScanToPdfClient/lastSuccessfulBuild/artifact/app-release.apk`.
They report, for each app, that Android installed it as an update and that it opens with its
settings kept, or the words of the refusal. A refusal means that the signature is another one: stop.
Nobody removes the old app to get past it, since that deletes its data.

**5. The old password.** It still stands as the older version of each leaf, and it opens the older
`keystore.jks` in git's history and in Gitblit's mirror. Both repositories are private. The history
stays as it is.

**Can't be undone, the operator is asked first:** to destroy the leaf's old version, once both apps
are installed. After it, only the operator knows what opens the old files.

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao kv destroy -mount=kv -versions=<old> jenkins/<app>-android-keystore </dev/null
bao kv metadata get -mount=kv -format=json jenkins/<app>-android-keystore </dev/null | jq -c '.data.versions | map_values(.destroyed)'
```

**Reading:** `true` for the old version, `false` for the new one.

**6. The notes.** The notes of both leaves in SecretRotator's `seed.yaml`, and their row in
AnsibleSpecs' `secret-rotation/catalog.md`, still tell of the old password. Write what holds now: a
generated password of its own, for `keystore.jks` at the repository's root. Push both. Once the
image is rebuilt, `srviac 'secret-rotator annotate'` shows a `change` on these two leaves alone.
Then the same with `--apply`.

**What this leaves open.** The operator wants the keystores themselves in OpenBao, "a proper
approach". Where they live, how a build gets one, and whether their passwords then rotate or stay at
`never` is a design decision, for all four Android apps together. It is no step here. Until then the
keystores stay in their repositories, and the passwords at `never`.

## 7 — The operator's acceptance

The operator's own last look, and the end of the work. They want a full review as the last action
after all slices, together with one complete rotation started by hand, with the instructions
corrected on the way. Only after that first full run is it final. Three steps, in this order. Each
is **The operator's**, and an agent prepares it and works beside them.

Waits on sections 1 to 6, on every slice of the rotation, and on the kinds that had no code at the
go-live.

### 1. The review

**An agent prepares** the list of every rotation, by kind, with who works it and what it restarts,
and every note. It reads the seed and a snapshot of prd that holds no Secret:

```sh
mkdir -p /work/scratch/rotation-run && cd /work/scratch/rotation-run
cat > list.py <<'E'
"""Every rotation of the seed, a line each, then every note. Reads the seed and a snapshot of prd."""
import json, re, sys
from secret_rotator import annotate, cli

seed, names = annotate.load_seed(annotate.DEFAULT_SEED), json.loads(annotate.DEFAULT_KEYS.read_text())
rows, notes = [], []
for leaf in seed.leaves:
    lines = []
    cli.main(["plan", leaf, "--keys", str(annotate.DEFAULT_KEYS), "--snapshot", sys.argv[1]],
             out=lines.append, environ={})
    for line in lines[1:]:
        if m := re.match(r"  (\S+) plan of (.+?) · ([^·]+)", line):
            rows.append([m[1], leaf, m[2], "never" if m[3].startswith("never") else "", "tool", []])
        elif re.match(r"\s+\d+\s+you ", line):
            rows[-1][4] = "you"
        elif m := re.search(r"  roll out (\S+)", line):
            rows[-1][5].append(m[1])
        elif any(w in line for w in ("blocked:", "cannot be built", "has no plugin")):
            print("!", leaf, line.strip())
    for key, entry in annotate.expand(seed.leaves[leaf], names[leaf]).items():
        if entry.get("notes"):
            notes.append(f"{leaf}#{key} ({entry['kind']}, {entry.get('interval', '-')}): {entry['notes']}")
for *head, restarts in sorted(rows):
    print(" | ".join([*head, ", ".join(restarts)]))
print("\nNOTES", *notes, sep="\n")
E
cexec iac kubectl --context prd get externalsecrets.external-secrets.io,deployments.apps,statefulsets.apps,daemonsets.apps -A -o json </dev/null > prd.json
cexec iac sh -c 'cd /work/SecretRotator && poetry run python /work/scratch/rotation-run/list.py /work/scratch/rotation-run/prd.json' > list.txt
grep '^!' list.txt; ls /work/SecretRotator/src/secret_rotator/kinds/manual/types
```

**Reading:** `list.txt`, a line `<kind> | <leaf> | <keys> | <never> | <tool or you> | <restarts>`
per plan, then the notes. `you` is a plan with a step of the operator's. The restart of
`rotator/approle/eso-dev` is on the dev cluster, the others on prd. A `!` line is a plan that can't
be built: mend it before the review. One that reads `a kind this install has no plugin for yet` is a
key that nothing renews so far: it goes into the document as that.

From it, make one document for the operator, registered with Pilot and never committed here, since
the notes name accounts:

- the kinds, each with its leaves, interval, restarts and notes;
- the instructions of each type of `manual` credential, as the rotator shows them, from the folder
  the last line lists;
- what stands at `never`, each with its reason;
- a link to [`catalog.md`](../../../AnsibleSpecs/secret-rotation/catalog.md) and to
  [`design.md`](../../../AnsibleSpecs/secret-rotation/design.md).

**The operator's:** read it, and say what is wrong or missing: a leaf, an interval, a note, an
instruction. They report the corrections, or that it stands. An agent puts them in as
[step 3](#3-final) gives, before the run starts.

### 2. One complete rotation, by hand

Every leaf is rotated once. The order keeps a mistake small and the restarts together:

| Part | What | Why there |
| --- | --- | --- |
| a | The rotator's own: `iac/rotator-approle`, `iac/rotator-k8s-token`, and under `rotator/` all but `terraform/<app>`, `approle` and `bootstrap` | Every later plan logs in with them, so a fault shows at once. A session of the screen that was open before is closed and opened again. |
| b | What restarts nothing: lines without a restart | Harmless, and the operator gets used to the screen. |
| c | Apps with a restart of their own | One app at a time, Healthy before the next. |
| d | What many use: Keycloak, `keycloak-dev` before `keycloak-prd`; Elasticsearch; the registry; Argo CD; External Secrets; storage and media | At a moment at which little runs. |
| e | Every line with `kubecoder-controller` | Back to back, at a moment the operator gives: each restarts the running environments that hold the value. |
| f | The hosts: `ssh-key`, `pve-root-password`, `operator-password`, `step-ca-password`, the bootstrap tier, the Ceph kinds | The operator is there, with RoboForm. |
| g | Pilot: Pilot dev at its quiet moment, then production's | Production's Pilot is touched last. |

- A leaf with several plans can stand in several parts. A line that fits two parts goes into the
  later one.
- `cephx` on prd refuses while volumes are still mounted with the client it would re-key. After
  [the second rotation](#the-second-rotation-of-the-ceph-keys) that takes another update round that
  reboots the nodes. The operator says whether that second rotation counts as this run's.
- What stands at `never` is left out, unless the operator says otherwise. Show them those lines
  first.

**An agent prepares** a checklist of the lines in this order, in the same document, and ticks each
off with its date and what was corrected on it.

**What an agent can start.** Every line with `tool`, on the operator's word for the part:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
rstart <leaf>; rwait 60; rsee
```

**Reading:** `ASKS: Start it? [y/N]`, or `ASKS: Which plan? […]` on a leaf with several: `rsend` the
number of the plan first. Then `rsend y; rwait; rsee`, and the end `Done: <keys> of <leaf> rotated.`
Then `rend`.

- `Another plan runs: <holder>` asks whether to break its lock. Answer `n`: the operator is in a
  plan of theirs. One plan runs at a time, from the screen or from here.
- A plan of part e, or `ssh-key`, can restart the environment you work in. Call `queue_resume_nudge`
  first, and `rwait` again after the resume.
- A failed plan offers `[r]etry`, `[a]bort` and `[d]etails`. Read `d`, find the cause, and tell the
  operator before you retry or abort.
- A backup follows each plan. Until it has ended no other plan starts in the screen, and `q` doesn't
  close it yet. 100 are kept, and the run makes more than that, so at its end none from before it is
  left.
- A line with `tool` that the operator wants to start themselves: the VS Code task **secret-rotator
  run (srviac)**, or `ssh -t ansible@srviac secret-rotator-run <leaf>`. It has a tmux session of its
  own, one run at a time. Enter closes it after the run has ended, and the next leaf can start.

**The operator's:** every line with `you`, in the VS Code task **secret-rotator ui (srviac)**. They
do what the screen says, for a vendor's key on the vendor's page, and paste the value there. They
say what in the note or the instruction was wrong, unclear or missing, at the moment they meet it,
and that a part is done.

- Each rotation ends the credential before it. **Can't be undone, the operator is asked first:**
  their word for a part is that answer, so the question for each part names what ends in it.
- No plan stays open over 05:30 UTC. A nightly run that finds one running rotates nothing that
  night.
- A correction to a note goes in as [step 3](#3-final) gives, at the end of each sitting. The screen
  shows it after it is opened again.

**After the last part,** what was not rotated since the start:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
bao kv get -mount=kv -format=json rotator/state </dev/null \
  | jq -r --arg start <YYYY-MM-DD> '.data.data | to_entries[] | select(.key | startswith("vm:") | not) | .key as $leaf | (.value | fromjson | .stamps // {}) | to_entries[]
    | select(.value < $start) | "\($leaf)#\(.key) \(.value)"'
srviac 'secret-rotator audit' | tail -n 1
```

**Reading:** the first prints only what the operator left out. The run state holds dates and no
secret. The audit's last line starts with `0 finding(s)`. A key that never got a stamp is in
neither: every line of the checklist is ticked.

`rotator/jenkins` has rotated now, so [Secret Rotator](#secret-rotator-later) can go.

### 3. Final

**An agent prepares.** Each correction goes where its text lives, and all are pushed:

- a note, an interval or an entry: SecretRotator's `seed.yaml` with its tests, and the row in
  AnsibleSpecs' `secret-rotation/catalog.md`;
- a `manual` type's instructions: SecretRotator's `src/secret_rotator/kinds/manual/types/<type>.md`;
- a procedure: its runbook here, or its page in [`SOPs`](../../../SOPs/).

Once the image is rebuilt:

```sh
cd /work/Ansible && . scripts/rotator-agent.sh
srviac 'secret-rotator annotate'
```

**Reading:** `change` and `add` lines for the corrections alone. Then the same with `--apply`, and
`secret-rotator audit` ends on a line that starts with `0 finding(s)`. One clean night follows.

Give the operator what the run showed: each leaf with its date, each correction, what was left out
and why, and what is not solved, each with where it is written down.

**The operator's:** say that the rotator is accepted, or what must change first. Their yes is the
end of this runbook. Without the full run of step 2 it isn't asked.
