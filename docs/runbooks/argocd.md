# Argo CD operator runbook

Day-to-day operation of the Argo CD instance on the prd cluster: reading its
state, diagnosing a failed sync, webhooks, rotating its tokens,
upgrading it, getting in when SSO is broken, registering and removing an app,
planning a stage's Terraform, destroying what a retired stage left, giving an
app its own architecture producer, and rebuilding Argo from nothing.
Read this when a sync fails, a token or secret changes, or Argo itself needs an
upgrade or a bootstrap. Moving an app out of its own deploy repo into a deploy
monorepo is a page of its own: [`argocd-app-move.md`](argocd-app-move.md).

Design context: the `argo-cd/` document set in AnsibleSpecs —
[`brief.md`](../../../AnsibleSpecs/argo-cd/brief.md),
[`design.md`](../../../AnsibleSpecs/argo-cd/design.md),
[`decisions.md`](../../../AnsibleSpecs/argo-cd/decisions.md) (cited as `Dn`),
[`phases.md`](../../../AnsibleSpecs/argo-cd/phases.md). The bootstrap as it
actually ran and the Phase A proof drill are recorded in slice 009's
[`close-out.md`](../../../AnsibleSpecs/slices/completed/009_argocd_standup/close-out.md)
(A1–A3).

## Conventions

- The operator's keystroke applies: every sync, every bootstrap command, every
  `bao kv put`, every deletion. Claude prepares and reads. A slice's plan can
  give Claude a write where the operator rules so, and only as far as that
  ruling reaches; a later slice's steps are ruled on when it comes. The cases so
  far:
  - the deploy-repo consolidation's per-app move in slices 057 to 059
    ([`argocd-app-move.md`](argocd-app-move.md)): slice 057's ruling D1 gave
    Claude every step of it, its state move, plan Job, registry switch, sync
    and deletions included, and the operator answered its stops;
  - the Keycloak client adoptions ([`oidc-client.md`](oidc-client.md)): their
    rulings give the run each commit's plan Job, the fast-forward of `main` to
    the SHA the plan read, and the deletion of an app's old OpenBao leaf once a
    token request shows its new Secret authenticates. Pilot's adoption also
    gave it Pilot's two promotions to prd, `PilotApp/Promote-PRD` at each of
    its commits once prd's plan at that SHA read as ruled; KubeCoder's
    promotion stays the operator's.
- A prd KubeCoder environment reads Argo through the `argocd` CLI in its `iac`
  sidecar, as the read-only `kubecoder` account and with no login step
  ([Reading Argo with the CLI](#reading-argo-with-the-cli)). It writes nothing.
  Every write is the operator's keystroke, in the UI or through `kubectl` with
  the prd-write kubeconfig, but where a slice's ruling gives Claude one
  (above). The read-only default kubeconfig can list Applications,
  ApplicationSets and AppProjects, but not patch or annotate them. Shorthand
  used throughout:

  ```sh
  KC="--kubeconfig $HOME/.kube/config-prd-write --context prd"
  cexec iac kubectl $KC get applications.argoproj.io -A
  ```

- The webhook is the trigger (D6). A dropped delivery is picked up by the
  periodic refresh (`timeout.reconciliation: 30m`), which is also what brings
  an app's health up to date after a rollout: Argo CD 3.x ignores
  `/status`-only updates. The controller refreshes an app at a 30-minute tick
  only when its last reconcile is at least 30 minutes old, so an app that
  shows Progressing past its rollout catches up within the hour, or at once on
  a manual Refresh.
- Argo's own Application never auto-syncs (D3). Every Argo upgrade is a manual
  sync at a moment the operator picks.

## Facts

| Item | Value |
| --- | --- |
| Namespaces | `argocd-prd` (Argo, the webhook relay), `argocd-hooks` (PreSync Jobs, Destroy Stage Jobs, plan Jobs, the `tf-presync` ServiceAccount, `argocd-hook-credentials`) |
| Helm release, Application, AppProject | `argocd-prd`, `argocd-prd`, `releases` |
| UI | `https://argocd.home`, or the bare `https://argocd` — Keycloak SSO (realm `homelab`, client `argocd`) |
| Read-only account | `kubecoder`: API tokens only, no password, bound to `role:readonly`; its token is `ARGOCD_AUTH_TOKEN` in every prd KubeCoder environment |
| Deploy repo | `ArgoCDDeploy`: exact `argo-cd` pin in `chart/Chart.yaml`, stage values in `config/prd/values.yaml` |
| Registry | ArgoCDDeploy `releases/values.yaml`: one entry per app, one Application per stage (D63); `releases/values.schema.json` refuses a malformed entry |
| Registry Application | `releases`: syncs the registry chart `releases/` from ArgoCDDeploy `main`, automated without prune or self-heal |
| Webhook edge | `https://deploy-hooks.webathome.org/api/webhook` → relay (2 replicas) → argocd-server |
| Hook image | `registry:5000/argocd-hook:<n>` and `:latest` from ArgoCDTools; the sync's default pin is in the `homelab-shared` library chart, and the Destroy Stage Job and the plan Job run `:latest`. Its Terraform is pinned to the version the `iac` images carry (AnsibleSpecs `decisions.md`, "Terraform version") |
| Terraform state | `pvginkel/TerraformState`, `argocd/<repo>/<stage>/terraform.tfstate`, or `argocd/<repo>/<path>/<stage>/terraform.tfstate` for an app in a monorepo's directory; sops/age |
| Destroy Stage | Jenkins job `IaC/Destroy Stage`, ArgoCDTools `Jenkinsfile.destroy-stage`; the build runs as `jenkins-prd/destroy-stage`, its Job is `argocd-hooks/destroy-stage-<build#>` under `tf-presync` (D66) |
| Notifications | Alertmanager `prometheus-prd-alertmanager.prometheus-prd:9093`, delivered once through the notification bridge to the phone, under ntfy's `alerts` topic, where it stays until cleared by hand; `ArgoCDSyncFailed` (critical, with sound), `ArgoCDHealthDegraded` (warning, silent) |
| Standing alerts | PlatformAddOnsDeploy `prometheus/`'s rule group `argocd`, over the application controller's metrics (Service `argocd-prd-application-controller-metrics`); `ArgoCDSyncStillFailed` (critical), `ArgoCDHealthStillDegraded` and `ArgoCDAlertsBlind` (warning) |

Every credential arrives through ESO from OpenBao (`kv/` mount), refreshed hourly:

| ExternalSecret | Leaf and property | Reader |
| --- | --- | --- |
| `argocd-prd/argocd-repo-creds-github` | `eso/prd/argocd/prd/git#token` | Argo's own repo clones (classic PAT, `repo`) |
| `argocd-prd/argocd-webhook` | `eso/prd/argocd/prd/webhook#github_secret` | argocd-server and the relay; the same value GitHub holds on every hook |
| `argocd-prd/argocd-oidc` | `eso/prd/argocd/prd/oidc#client_secret` | SSO |
| `argocd-hooks/argocd-hook-credentials` | `eso/prd/argocd-hooks/git#token` plus eight more leaves, 27 keys with the literals — `webhook#github_secret` above among them, as `TF_VAR_github_webhook_secret`, and `eso/prd/argocd-hooks/keycloak/homelab#client_id` and `#client_secret`, the Keycloak admin client `argocd-hook`, as `TF_VAR_keycloak_homelab_client_id` and `_client_secret` beside the literal `TF_VAR_keycloak_homelab_url` | the PreSync hook: its clone, state pushes, provider credentials, the secret a deploy repo's webhook is signed with; the plan Job and the Destroy Stage Job, the same way |

The two PATs are deliberately separate and rotate independently. Regenerating a
classic PAT on GitHub invalidates its old value, so a PAT backing more than one
leaf has to be rewritten everywhere it lives.

## Reading Argo without the CLI

```sh
# Every Application, sync and health
cexec iac kubectl $KC get applications.argoproj.io -A
# The last operation: phase and message
cexec iac kubectl $KC get application -n argocd-prd <app> \
  -o jsonpath='{.status.operationState.phase}{"\n"}{.status.operationState.message}{"\n"}'
# The app's conditions: a SyncError says why Argo stopped auto-syncing it
cexec iac kubectl $KC get application -n argocd-prd <app> \
  -o jsonpath='{range .status.conditions[*]}{.type}: {.message}{"\n"}{end}'
# Per-resource results of that operation (hooks included)
cexec iac kubectl $KC get application -n argocd-prd <app> \
  -o jsonpath='{range .status.operationState.syncResult.resources[*]}{.kind}/{.name} {.hookPhase}{.status}: {.message}{"\n"}{end}'
# The hook Job and its logs: one per app, tf-presync-<app>-<stage>, holding its latest run
cexec iac kubectl $KC get jobs,pods -n argocd-hooks
cexec iac kubectl $KC logs -n argocd-hooks job/tf-presync-<app>-<stage>
# Controller, repo-server, notifications, relay
cexec iac kubectl $KC logs -n argocd-prd argocd-prd-application-controller-0 --since=15m | grep <app>
cexec iac kubectl $KC logs -n argocd-prd deploy/argocd-prd-repo-server --since=15m
cexec iac kubectl $KC logs -n argocd-prd deploy/argocd-prd-notifications-controller --since=15m | grep <app>
cexec iac kubectl $KC get pods -n argocd-prd -o name | grep webhook-relay   # then `logs` per pod
```

In the UI the apply error lives on the **operation**, not on the resource: click
the *Last Sync* tile at the top of the Application and read the *Result*
section. The resource tree only shows the refused object as *Missing*.

## Reading Argo with the CLI

In a prd KubeCoder environment, `iac` carries the `argocd` CLI, and the
environment carries `ARGOCD_SERVER=argocd.home`, `ARGOCD_OPTS=--grpc-web` and
the `kubecoder` account's token as `ARGOCD_AUTH_TOKEN`. The CLI reads with no
login step. These two reads answer what the UI's *App Diff* tab shows:

```sh
# Live state against the target revision's render; exits 1 when they differ
cexec iac argocd app diff <app>
# The target revision's rendered manifests (--source live for the live ones)
cexec iac argocd app manifests <app>
```

The account is ArgoCDDeploy's `accounts.kubecoder: apiKey`, and
`g, kubecoder, role:readonly` in `policy.csv` binds it to Argo's built-in
read-only role, which grants `get` on every resource type and nothing else.
`cexec iac argocd account can-i sync applications '*/*'` answers `no`.
ArgoCDDeploy's render test keeps it that way: it reads `policy.csv` and every
other `policy.*.csv` key of `argocd-rbac-cm`, which Argo enforces as one
policy, and fails on any binding of `kubecoder` but that one and on a rule
whose subject is `role:readonly`. Its token: [The `kubecoder` account's token](#the-kubecoder-accounts-token). The
dev deployment's environments carry none of this.

## Diagnosing a failed sync

1. **Operation `Failed`, the only failed result a `Job/tf-presync-…` with "Job
   has reached the specified backoff limit".** The hook failed and nothing was
   applied. Read the Job's log (`tf-presync-<app>-<stage>`, the same name for
   every run; a retry replaces it, see below). If the Job is gone, the log
   is only in Elasticsearch. Seen so far:
   - `remote: Invalid username or token` on the clone — the hook's PAT at
     `eso/prd/argocd-hooks/git` is no longer accepted. Rotate it (below).
   - `[terraform-backend-git]: non-fast-forward update`, then `Error loading
     state: Failed to get state: … giving up after 3 attempt(s)`, in `terraform
     init` — the hook ran the stock state backend beside another writer of
     TerraformState, such as another hook. Only `argocd-hook` 34 and later carry
     the patched backend, and homelab-shared pins it from 0.5.1, so the app's
     chart pins an older library or overrides `hook.imageTag`. Sync it again by
     hand: every run starts a backend of its own. The app's next library bump
     ends it.
   - `[terraform-backend-git]: object not found` on every `LOCK`, then `Error
     acquiring the state lock … giving up after 3 attempt(s)`, in `terraform
     apply` — an earlier run's lock is still held. The backend reports a held
     lock as a missing object, not as a lock. The lock is the branch
     `locks/<state path>` in TerraformState, the state path being the one the
     `Getting state from …//<path>` line names; its `terraform.tfstate.lock`
     names the run that took it, the hook pod, in `Who`. A run leaves it behind
     when its own unlock fails, logged as `Error releasing the state lock` with
     HTTP 428 after the backend's `was not locked`: on 2026-11-09 a GitHub
     degradation hid a just-pushed lock branch from the unlock five seconds
     later. Once that pod is gone and no hook of the app is running, delete the
     branch and sync again:

     ```sh
     gh api repos/pvginkel/TerraformState/git/matching-refs/heads/locks --jq '.[].ref'
     gh api -X DELETE repos/pvginkel/TerraformState/git/refs/heads/locks/<state path>
     ```
   - `Failed to install provider` or `could not query provider registry` for
     `integrations/github`, `keycloak/keycloak` or `cyrilgdn/postgresql`, with
     `504 Gateway Timeout returned from github.com` or `Client.Timeout
     exceeded`, in `terraform init` — GitHub is failing release downloads,
     often with its status page green (2026-11-08, 2026-11-09). The alert
     `GitHubReleaseDownloadsFailing` (PlatformAddOnsDeploy `prometheus/`) fires
     while it lasts, and its resolve is the signal to sync each failed app
     again by hand: Argo does not retry a failed revision. A sync after that
     which fails on the state lock is the entry below.
   - `Error: Resource precondition failed` or any other Terraform error — the
     app's own Terraform; the message names the file and line.
   - a Terraform error on a namespace, forbidden or "already exists" — the
     app's Terraform manages its namespace. It must not: Argo applies the chart's
     Namespace before the hook runs, and the hook's ClusterRole grants no
     `namespaces`.
2. **A resource marked `SyncFailed`.** The API server refused that object; its
   message is on the resource result. A sync-phase failure is **not atomic**:
   the valid objects in the same wave were applied anyway.
3. **`ComparisonError` or no manifests.** The repo-server. A `helm template`
   error reading "found in Chart.yaml, but missing in charts/ directory"
   followed by `helm repo add` and `helm dependency build` is Argo's normal
   first attempt, not a failure.
4. **The Application does not appear, or does not refresh after a push.** The
   webhook (below). A registry entry reaches its Application only through
   `releases`' sync, so read `releases`' last operation and conditions too.

Hook Jobs persist one per app, holding only the latest run (`backoffLimit: 0`,
so a failed hook is exactly one pod), and are removed with the Application. A
retry or the next sync replaces the Job under the same name, and the failed pod
goes with it; events keep no log. Within one operation only every other retry
runs the hook (argo-cd #14046, #20119). A retry that finds the previous
attempt's failed Job deletes it and at once reports that Job's "backoff limit"
again without creating a new one, and the retry after it, finding no Job, runs
one. The registry's `retry.limit: 6`, kept even for this, gives four real runs
(attempts 0, 2, 4 and 6, about 12 minutes of backoff between the first and the
last) and ends on a real run, so a failed operation's last Job stays readable.
The earlier attempts' logs are only in Elasticsearch.

### A replaced hook's log: Kibana or the API

Filebeat (`filebeat-prd`) ships every container log on prd to Elasticsearch,
kept 7 days, and each hook attempt is a pod of its own name, so a replaced
attempt's log stays there. Reading it takes the read-only Elasticsearch user
`reader`, which reads every index but the dot-prefixed system ones and changes
nothing. Its password is in OpenBao at
`kv/eso/prd/elasticsearch/prd/filebeat-reader` (property `password`). A
KubeCoder environment on prd gives it to an agent as
`ELASTIC_URL`/`ELASTIC_USER`/`ELASTIC_PASSWORD`.

**In Kibana**, at `http://kibana.home` (`https://kibana.home` lands on another
service), log in as `reader` and open Discover. Pick the saved data view
`filebeat-*`; prd holds it. Should it be gone, create one with index pattern
`filebeat-*` and timestamp field `@timestamp`, then choose **Use without
saving**: `reader` cannot save a data view. Set the time range to cover the attempt, then query:

```text
kubernetes.namespace:"argocd-hooks" and kubernetes.pod.name:tf-presync-<app>-<stage>-*
```

Each attempt shows as its own `kubernetes.pod.name` (the Job name plus a
five-character suffix); sort by `@timestamp`. Where the Kubernetes metadata is
missing, match on the file instead:
`log.file.path:*tf-presync-<app>-<stage>*`.

**Through the API**, at `http://elasticsearch.home` (`$ELASTIC_URL`), in two
steps. The same match spans every attempt in the 7 days, often thousands of
lines, so list the attempts first, newest first, each with its last line's time:

```bash
curl -s -u "$ELASTIC_USER:$ELASTIC_PASSWORD" "$ELASTIC_URL/filebeat-*/_search" \
  -H 'Content-Type: application/json' -d '{
  "size": 0,
  "query": {"bool": {"filter": [
    {"term": {"kubernetes.namespace": "argocd-hooks"}},
    {"wildcard": {"kubernetes.pod.name": "tf-presync-<app>-<stage>-*"}}
  ]}},
  "aggs": {"pods": {"terms": {"field": "kubernetes.pod.name", "size": 500,
    "order": {"last": "desc"}}, "aggs": {"last": {"max": {"field": "@timestamp"}}}}}
}' | jq -r '.aggregations.pods.buckets[] | "\(.last.value_as_string) \(.key)"'
```

Then read one attempt's lines in order:

```bash
curl -s -u "$ELASTIC_USER:$ELASTIC_PASSWORD" "$ELASTIC_URL/filebeat-*/_search" \
  -H 'Content-Type: application/json' -d '{
  "size": 10000,
  "sort": [{"@timestamp": "asc"}],
  "_source": ["@timestamp", "message"],
  "query": {"bool": {"filter": [
    {"term": {"kubernetes.namespace": "argocd-hooks"}},
    {"term": {"kubernetes.pod.name": "<pod>"}}
  ]}}
}' | jq -r '.hits.hits[]._source | "\(.["@timestamp"]) \(.message)"'
```

What is verified: Filebeat's own log shows it harvesting the hook pods' files,
`/var/log/containers/tf-presync-<app>-<stage>-<suffix>_argocd-hooks_terraform-*.log`,
before the pod is deleted. Both routes, made as `reader`, returned a current
Argo CD hook pod's lines: the two API queries above, as written, and Kibana's
search for a logged-in `reader`. The Discover page itself and the unsaved data
view were not driven.

## Webhooks

Each deploy monorepo, `PlatformAddOnsDeploy` and `HomelabAppsDeploy`, has one
relay hook for all its apps, made by hand once. No app directory's Terraform
manages it: every stage's tfvars there set `manage_webhook = false`, so the
`webhook.tf` a moved app carried over creates nothing, and destroying a stage
there removes no hook (D39 as amended).

A dedicated deploy repo whose Terraform carries D39's
`github_repository_webhook` gets its GitHub webhook from the first sync of the
one stage whose tfvars set `manage_webhook = true` — dev, for KubeCoderDeploy —
signed with the hook's `TF_VAR_github_webhook_secret`. Whether the hook's
classic PAT can create it is unconfirmed until that first apply (D41). Never add
one by hand to such a repo: the apply's create then fails on GitHub's
hook-already-exists.

A monorepo, and any other deploy repo without that resource, needs its webhook
made by hand: payload URL
`https://deploy-hooks.webathome.org/api/webhook`, content type
`application/json`, the shared secret from
`eso/prd/argocd/prd/webhook#github_secret`, just the push event. The pod's
GitHub token can list, create and delete hooks (`cexec iac gh api
repos/pvginkel/<repo>/hooks`). What a session lacks is the shared secret: it
reads that value only with the operator's permission for that path, and without
it the hook is made in the GitHub UI.

A delivery that worked leaves three traces: the relay logs `delivery <id>
event=push: all 1 receivers accepted`; argocd-server logs `Received push event
repo: … refreshing app from webhook`; the Application's `status.sync.revision`
moves within about ten seconds. In a monorepo the last two follow only for an
app whose directory the commit touches: the webhook refreshes no app whose path
the commit misses (D69), so check a monorepo's hook with a commit to an app's
directory and read that app. GitHub's *Recent Deliveries* shows the relay's
response, and a `502` means argocd-server refused it or was unreachable.

Without a webhook, refresh by hand — the UI's *Refresh* button, or:

```sh
cexec iac kubectl $KC annotate application -n argocd-prd <app> argocd.argoproj.io/refresh=hard --overwrite
```

A hard refresh takes a few seconds; reading `status.sync.revision` immediately
returns the previous value. For an app in a monorepo, a hard refresh re-renders
at the repo's HEAD and runs that app's hook, even when no commit since the
synced one touched its directory: HEAD's SHA changes `tf-presync-revision`, so
the app goes OutOfSync and an auto-synced stage syncs, its apply then a no-op
(D69).

## Rotating a token or secret

Argo's own credentials, the leaves in the table above. The hook's Keycloak leaf is regenerated in
Keycloak first and patched, not put: [`oidc-client.md`](oidc-client.md#the-hooks-credential).

1. Write the new value to its leaf, from stdin so it never lands in a history:

   ```sh
   printf %s "$VALUE" | bao kv put -mount=kv eso/prd/argocd-hooks/git token=-
   ```

2. ESO refreshes within the hour. To force it:

   ```sh
   cexec iac kubectl $KC annotate externalsecret -n <namespace> <name> force-sync=$(date +%s) --overwrite
   ```

   Each leaf's ExternalSecret is in the table above.
3. Argo reads its repo-creds Secret live; the hook reads its Secret at Job
   start, so the next sync uses the new value. To check a token without reading
   it, run a throwaway pod on the hook image with `envFrom` the Secret and print
   only the status code of `GET https://api.github.com/user` (401 vs 200), then
   let `--rm` delete it.

### The `kubecoder` account's token

Argo issues this token rather than reading it. The `kubecoder` account has no
password: an admin mints its API token, with no expiry, like KubeCoder's
Jenkins token. The token exists only in OpenBao, under `argocd-token` in
KubeCoder's prd catalog leaf `eso/prd/kubecoder/prd/catalog`. ESO extracts that
leaf whole into `kubecoder-secret-catalog` in `kubecoder-prd`, and
KubeCoderDeploy's prd values project the key onto every prd environment as
`ARGOCD_AUTH_TOKEN`, read at pod start. Once KubeCoderDeploy names the key,
every prd environment's start fails while the leaf lacks it.

One procedure mints the first token and rotates it after. It runs from a prd
environment as written, or without `cexec iac` from any machine with the CLI
and `bao`. The CLI takes `ARGOCD_AUTH_TOKEN` over a logged-in context, and
every prd environment carries it, so each admin step clears it with `env -u`.
Without that, the step acts as the read-only account and is refused.

1. Log in as the local `admin`, with the password from
   [Break-glass](#break-glass-the-local-admin-account-d9). SSO cannot log the
   CLI in: the Keycloak client `argocd` is confidential, and the CLI's login
   sends no client secret.

   ```sh
   cexec iac env -u ARGOCD_AUTH_TOKEN argocd login argocd.home --grpc-web --username admin
   ```

2. List the account's tokens and note their ids, which step 6 revokes. The
   first mint finds none.

   ```sh
   cexec iac env -u ARGOCD_AUTH_TOKEN argocd account get --account kubecoder
   ```

3. Mint a token and pipe it straight into the leaf, so it never reaches a
   terminal or a history. `generate-token` sets no expiry by default. `patch`,
   never `put`: the leaf holds every other catalog key, and `bao kv put`
   replaces a leaf whole. `tr` drops the newline the CLI prints after the
   token, which would otherwise become part of the variable.

   ```sh
   cexec iac env -u ARGOCD_AUTH_TOKEN argocd account generate-token --account kubecoder \
     | tr -d '\n' | cexec iac bao kv patch -mount=kv eso/prd/kubecoder/prd/catalog argocd-token=-
   ```

4. Log out. The saved context is an admin session, and the environment's home
   is shared with every container in the pod:

   ```sh
   cexec iac env -u ARGOCD_AUTH_TOKEN argocd logout argocd.home
   ```

5. ESO refreshes within the hour. To force it:

   ```sh
   cexec iac kubectl $KC annotate externalsecret -n kubecoder-prd kubecoder-secret-catalog force-sync=$(date +%s) --overwrite
   ```

   A stopped environment gets the new token when it next starts; a running
   one keeps the old token until it restarts. In an environment started after
   the refresh, `cexec iac argocd account get-user-info` checks the token
   without reading it: `Logged In: true`, `Username: kubecoder`.
6. Revoke the old tokens once every environment that was running when step
   5's refresh landed — at the force-sync, or up to an hour after step 3
   without one — has restarted or stopped: one that started before the
   refresh read the old token. An environment still holding a revoked token
   loses its read view until it restarts. Log in as in step 1, revoke each id
   noted in step 2, and log out as in step 4:

   ```sh
   cexec iac env -u ARGOCD_AUTH_TOKEN argocd account delete-token --account kubecoder <id>
   ```

## Upgrading Argo CD

1. In ArgoCDDeploy, bump the exact `argo-cd` version in `chart/Chart.yaml`,
   rebuild `Chart.lock`, run the repo's render gate, push.
2. ArgoCDDeploy's relay webhook delivers the push, and `argocd-prd` goes
   OutOfSync within seconds. Review the diff in the UI. The CRDs sync
   server-side (`ServerSideApply=true` on all three).

3. Sync by hand at a chosen moment (D3). The controller and repo-server restart
   mid-sync, and every Application pauses with them.
4. Verify: `argocd-prd` Synced and Healthy, every pod Running, the full
   Application list back, and a webhook delivery accepted by the relay's receiver. If
   the list does not come back, see item 4 of Diagnosing a failed sync.
5. Move the `argocd` CLI to the same version, in DockerImages'
   `kube-coder-iac-toolchain/Dockerfile`: `ARGOCD_VERSION` is the version
   `https://argocd.home/api/version` now reports, and `ARGOCD_SHA256` the
   `argocd-linux-amd64` line of that release's `cli_checksums.txt`. The new CLI
   reaches an environment when its `iac` sidecar next starts on the published
   image.

## Break-glass: the local admin account (D9)

For when Keycloak, the `argocd` client or the OIDC leaf is broken. `admin` is
enabled in `argocd-cm`; the chart minted its initial password into
`argocd-initial-admin-secret` at install. Reading it is a credential read and the
operator's:

```sh
cexec iac kubectl $KC -n argocd-prd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
```

Log in at `https://argocd.home` with the username/password form beneath the SSO
button. If the initial secret is gone or the password was changed, set a new
one the upstream way: a bcrypt hash into `argocd-secret` under `admin.password`
with `admin.passwordMtime` set to now. **Not yet exercised** — a Phase A.5 item
still open; try it once at a quiet moment.

The SSO side maps `preferred_username` `pvginkel@gmail.com` to `role:admin` in
`argocd-rbac-cm` (the realm uses email as username). The one other binding is
the `kubecoder` account's `role:readonly`, and `policy.default` is empty, so
any other identity gets nothing at all.

## Registering, undeploying and unregistering an app

The registry is ArgoCDDeploy's `releases/values.yaml` (D63). An app's entry sits
under `apps:`, and each of its stages becomes one Application, named and
namespaced `<app>-<stage>`:

```yaml
apps:
  <app>:
    repo: https://github.com/pvginkel/<DeployRepo>.git
    stages:
      prd: {}
```

An app whose chart comes from a Helm repository adds `upstream: {repo, chart}`,
and each of its stages pins the chart's `version`. A stage may set
`targetRevision` (default `main`), and `syncOptions` is app-level: every stage's
Application gets it (D62). The file's header comment names every key, and
`releases/values.schema.json` refuses anything else. Keep entries alphabetical.

An app in a directory of a monorepo, `PlatformAddOnsDeploy` or `HomelabAppsDeploy`
(D11 as revised), adds `path:`, the directory relative to the repo's root, named
after the app's registry key. Its Applications read `<path>/chart`, a local
app's chart and an upstream app's companion alike, and an upstream app's stage
values from `$values/<path>/config/<stage>/values.yaml`. The hook gets
`hook.path` as a fifth parameter, so it applies `<path>/terraform/` with
`<path>/config/<stage>/*.tfvars` against
`argocd/<repo>/<path>/<stage>/terraform.tfstate` (D32 as amended). Each of the
app's Applications carries `argocd.argoproj.io/manifest-generate-paths:
"/<path>"`, which tells Argo which of a commit's files concern the app (D69).
The schema refuses a `path` that is not plain segments
(`[A-Za-z0-9][A-Za-z0-9._-]*`) joined by `/`. An entry without `path:` is its
deploy repo's root. An app already deployed from a repo of its own gets there
by the per-app move ([`argocd-app-move.md`](argocd-app-move.md)).
`helm lint releases` checks an edit against the schema, and ArgoCDDeploy's
`kc project test` runs the render test. Push; the relay webhook refreshes
`releases`, whose sync creates the Application, and Argo then syncs it on its
own. A stage that takes over resources already running, as a migration's
cutover does, registers with `autoSync: false` instead: the Application is
created OutOfSync, its diff is reviewed, it is synced once by hand, and the
flag is then turned on (D5). A new app has nothing live to diff.

What a sync does, in order: Argo applies the chart's `sync-wave: "-1"` Namespace
during its dry-run pass; the PreSync Job runs in `argocd-hooks` (clone at the
synced SHA → terraform-backend-git → `terraform apply` with the stage tfvars →
PV reattach); then the Sync waves. The app's Terraform takes `var.namespace` as
given and never creates it.

A stage without `autoSync`, or with `autoSync: true`, gets `syncPolicy.automated`
(`prune: true`, `selfHeal: false`) and D5's retry block, and Argo syncs it on its
own; `autoSync: false` renders no policy. Either change reaches the Application
with `releases`' sync of the push.

Every push to the deploy repo changes the render, so an auto-synced stage syncs
it and its hook applies at that commit, a push touching only `terraform/` or
the stage tfvars included. In a monorepo that is every push touching the app's
directory: a push elsewhere in the repo leaves the app Synced on the render it
has, and its hook does not run (D69). What changes is the ConfigMap
`tf-presync-revision` in the app's namespace, which the homelab-shared hook
include (0.4.0 and later) renders as an ordinary object, not a hook, with the
synced SHA in `data.revision`. A deploy repo pinning an older version syncs only when its
chart or values render differently, and a Terraform-only push there waits for
the next push that does.

**Undeploy** a stage by deleting its entry. `releases` does not prune, so the
Application stays, shown as requiring pruning, until the operator syncs
`releases` with *Prune* ticked (D27 as amended). Then the resources finalizer
cascades: workloads, the `Prune=false` Namespace and the hook Jobs were all gone
within 45 seconds on 2026-09-13. What stays is what the stage's Terraform made
outside its namespace, since teardown never destroys (D29): its PVs and what
backs them, databases, buckets, the deploy repo's GitHub webhook if the stage
manages it. So do its state file in TerraformState and its `config/<stage>/` in
the deploy repo. One `IaC/Destroy Stage` build deletes them all
([Destroying a retired stage](#destroying-a-retired-stage), D66).
**Unregister** is deleting the app's whole entry, which undeploys each stage the
same way. A webhook made by hand ([Webhooks](#webhooks)) stays on the deploy
repo after that too. A monorepo's goes on serving the repo's other apps. Any
other keeps sending its pushes to the relay for a repo nothing deploys: no
stage's Terraform holds it, so no build deletes it, and removing it is a
separate act, by hand.

## Planning a stage's Terraform as its hook applies it

The PreSync hook applies; a sync has no plan step. The argocd-hook image's plan
mode, `python3 -m presync.plan`, takes the sync hook's arguments and does what
the hook does before its apply: the clone at the revision, `TF_VAR_stage` and
`TF_VAR_namespace`, the app's `[<path>/]terraform/` with
`[<path>/]config/<stage>/*.tfvars`, terraform-backend-git on the stage's state
key. Then it plans. It applies nothing, reattaches no volume, takes no state
lock and writes nothing to TerraformState, so it can run beside a sync of the
same stage and leaves no lock behind when it is killed. It runs as a one-off Job
in `argocd-hooks` under `tf-presync` with `argocd-hook-credentials`, the way
Destroy Stage runs the destroy mode: the hook's credentials stay in the cluster,
and none of them reaches the workspace. The image is `argocd-hook:latest`; every
build from IaC/ArgoCDTools #38 on carries the mode, and the library chart's
`:36` does not.

Outside a [per-app move](argocd-app-move.md), starting the Job is a write like
any other ([Conventions](#conventions)): the operator runs it, or says Claude
may.

```sh
# The deploy repo as GitHub spells it; the registry entry's path:, empty for a
# repo's root; the stage; hook.namespace, <app>-<stage>; the branch the stage
# tracks, its targetRevision (main unless the entry sets one); where the log goes.
REPO=PlatformAddOnsDeploy APP_PATH=headlamp STAGE=prd NS=headlamp-prd BRANCH=main LOG=plan-headlamp-prd.log
# The commit to plan, by its full SHA: the head of that branch.
REV=$(gh api repos/pvginkel/$REPO/commits/$BRANCH --jq .sha)
PLAN_JOB=tf-plan-$NS
ARGS="[\"https://github.com/pvginkel/$REPO.git\", \"$REV\", \"$STAGE\", \"$NS\"${APP_PATH:+, \"$APP_PATH\"}]"
cexec iac kubectl $KC delete job -n argocd-hooks $PLAN_JOB --ignore-not-found
cexec iac kubectl $KC create -f - <<EOF
apiVersion: batch/v1
kind: Job
metadata:
  name: $PLAN_JOB
  namespace: argocd-hooks
  labels:
    app.kubernetes.io/name: tf-plan
spec:
  backoffLimit: 0
  activeDeadlineSeconds: 1800
  template:
    spec:
      serviceAccountName: tf-presync
      restartPolicy: Never
      containers:
        - name: plan
          image: registry:5000/argocd-hook:latest
          imagePullPolicy: Always
          command: ["python3", "-m", "presync.plan"]
          args: $ARGS
          envFrom:
            - secretRef:
                name: argocd-hook-credentials
EOF
cexec iac kubectl $KC wait -n argocd-hooks job/$PLAN_JOB --for=jsonpath='{.status.conditions[-1:].type}' --timeout=35m
cexec iac kubectl $KC logs -n argocd-hooks job/$PLAN_JOB > $LOG
cexec iac kubectl $KC get pods -n argocd-hooks -l job-name=$PLAN_JOB \
  -o jsonpath='{.items[0].status.containerStatuses[0].state.terminated.exitCode}{"\n"}'
grep '^presync: ' $LOG | sed -n '/^presync: planning against /,$p'
cexec iac kubectl $KC delete job -n argocd-hooks $PLAN_JOB
```

`NS` is what Terraform gets as `var.namespace`, and resource names derive from
it (pgadmin's CephFS subvolume, `pgadmin-prd-data`): a wrong one plans creates
beside the live resources. The wait returns at the Job's first status
condition, which it gets when its run ends (`SuccessCriteriaMet` or
`FailureTarget`). The log reads, in order:

- terraform-backend-git's `Getting state from …//argocd/<REPO>/[<APP_PATH>/]<STAGE>/terraform.tfstate`,
  the key as the backend reads it, then Terraform's init;
- `presync: planning against argocd/<REPO>/[<APP_PATH>/]<STAGE>/terraform.tfstate:
  nothing is applied`, then Terraform's plan, refresh lines included;
- `presync: the plan carries no changes`, or `presync: the plan carries N
  change(s):` and one `presync:   <address>: <action>` line per change, the
  action `create`, `update`, `destroy`, `read`, `replace (destroy then
  create)` or `replace (create then destroy)` (in the order the apply would
  take them), `move from <address>` or `import`;
- last, `presync: plan only: nothing was applied and no volume was reattached`,
  with exit code `0`.

A plan that could not finish exits `1` instead, its last line `presync: …`
with Terraform's error above it. Refreshing a namespaced Kubernetes object needs
the app namespace's `tf-presync` RoleBinding, which the stage's last sync left
in place (`BeforeHookCreation`), so a stage whose namespace is gone fails there.
The sheet ran on 2026-10-10 for the moves of headlamp and pgadmin into their
monorepos ([`argocd-app-move.md`](argocd-app-move.md), step 4): at
`argocd/PlatformAddOnsDeploy/headlamp/prd/terraform.tfstate` and
`argocd/HomelabAppsDeploy/pgadmin/prd/terraform.tfstate`, each plan carried
the one change `github_repository_webhook.argocd[0]: destroy`, exit `0`.

## Destroying a retired stage

One build of
[`IaC/Destroy Stage`](https://jenkins.webathome.org/job/IaC/job/Destroy%20Stage/)
deletes what an undeployed stage left, for good: the resources in its Terraform
state, its `argocd/<repo>/<stage>/` in TerraformState and its `config/<stage>/`
in the deploy repo (D66). The build runs ArgoCDTools' `Jenkinsfile.destroy-stage`
as `jenkins-prd/destroy-stage`. The work is done by the argocd-hook image's
destroy mode (`python3 -m presync.destroy`, from `argocd-hook:latest`), run as
the Job `argocd-hooks/destroy-stage-<build#>` under `tf-presync` with
`argocd-hook-credentials`. The build shows the Job's log in its console and
deletes the Job when its stage ends.

The build cleans up after an undeploy and never undeploys. Undeploy the stage
first ([above](#registering-undeploying-and-unregistering-an-app)): delete its
registry entry, then sync `releases` with *Prune*, so that its Application goes
and its namespace with it.

*Build with Parameters* takes three:

- `REPO`: the deploy repo exactly as GitHub spells it, `FieldnotesDeploy` and
  not `fieldnotesdeploy`;
- `APP_PATH`: for an app in a monorepo, its directory, as its registry entry's
  `path:` named it, e.g. `grafana`. Leave it empty for a dedicated deploy repo,
  whose app is its root;
- `STAGE`: the retired stage, e.g. `dev`.

With `APP_PATH`, the build destroys that app's stage and leaves its neighbours'
alone. Read `argocd/<REPO>/<APP_PATH>/<STAGE>/` for every
`argocd/<REPO>/<STAGE>/` below, the lock branch included, and
`<APP_PATH>/config/<STAGE>/` for every `config/<STAGE>/`. The `input` step, the
guard's failure and the build's description name the app as
`<REPO>/<APP_PATH>`, and the state commit's subject ends `<STAGE> of
<REPO>/<APP_PATH> destroyed`.

Every build plans first and asks before it destroys. The yes is the operator's
keystroke.

1. **Plan.** The build runs `Checkout`, `Check stage is undeployed` and `Plan
   destroy`. Its first Job is a dry run: it writes nothing, no resource, no
   state, no commit anywhere. The Job's log reads, in order:
   - `presync: <file>.tf: keeps N declaration(s), drops …`, once per root
     `.tf`: the root reduced to its `terraform`, `provider` and `variable`
     blocks. With nothing else declared, every resource in state is planned
     for deletion, and `prevent_destroy` no longer binds;
   - `presync: the clone has no config/<stage>/: planning without its tfvars`,
     only when that folder is already gone;
   - `presync: an apply forgets N namespaced Kubernetes object(s), …`, one line
     per object with its namespace, or `… nothing to forget`
     ([below](#what-the-build-forgets-rather-than-destroys));
   - Terraform's plan: a `will be destroyed` per resource, and `Plan: 0 to add,
     0 to change, N to destroy.`;
   - `presync: an apply removes argocd/<REPO>/<STAGE>/ from the state
     repository`;
   - `presync: dry run: nothing was written`.

   The build's own line follows: `A destroy removes config/<STAGE>/ from
   pvginkel/<REPO>'s main.` Read the plan as the list of what a destroy
   deletes, with whatever data those resources hold. Nothing else stands in its
   way.
2. **Confirm.** `Plan destroy` then waits on an `input` step, `Destroy what the
   plan above shows for <STAGE> of pvginkel/<REPO>?`. *Abort* is the no: the
   build prints `Not confirmed: nothing was destroyed.` and ends `NOT_BUILT`,
   described `declined: <REPO> <STAGE>`, with no message from the abort
   marker. Stopping the build while it asks ends it the same way. The wait
   counts against the build's 60-minute timeout.
3. **Destroy** (*Destroy* at the input). The build runs `Destroy Terraform
   resources and state` and `Remove config folder`. Its second Job plans again,
   at the SHA of `main` this build resolved, and applies that plan; nothing
   compares it with the plan you confirmed, so read the second plan, above
   Terraform's apply output, if the stage could have changed in between. The
   Job's log reads:
   - `presync: forgetting N namespaced Kubernetes object(s), …` (or `… nothing
     to forget`), which `terraform state rm` then drops;
   - Terraform's plan and apply;
   - `presync: the state lists no resources`, checked before TerraformState is
     touched;
   - `presync: removed argocd/<REPO>/<STAGE>/ from the state repository`: a
     TerraformState commit `Remove argocd/<REPO>/<STAGE>/: <STAGE> of <REPO>
     destroyed` by `argocd-hook@<pod>`.

   Once the Job has succeeded, `Remove config folder` commits `Remove
   config/<STAGE>/: <STAGE> destroyed by IaC/Destroy Stage #<n>` to the deploy
   repo's `main` as `jenkins`, and prints `pvginkel/<REPO> <sha> removes
   config/<STAGE>/.` The build reads and edits `main` only, whatever branch the
   stage tracked (D34).

Do not abort a build once you have confirmed it, while its second Job runs
([A build that stopped halfway](#a-build-that-stopped-halfway)).

### What the guard refuses

`Check stage is undeployed` fails the build before any Job starts:

- while the stage is still deployed, by an entry in ArgoCDDeploy's
  `releases/values.yaml` on `main` that deploys `REPO`'s `STAGE` with `path:`
  equal to `APP_PATH`, or by a live Application in `argocd-prd` that sources
  `REPO` with the Helm parameter `hook.stage` set to `STAGE` and `hook.path`
  set to `APP_PATH`, single- or multi-source. An entry or Application without
  a path counts as the repo's root, so without `APP_PATH` only those refuse the
  build, and a neighbour app in the same monorepo that deploys the same stage
  never does. Repo URLs match ignoring case, `.git` and a trailing `/`;
  directories match exactly. The failure names both checks' findings:

  ```text
  prd of pvginkel/FieldnotesDeploy is still deployed, by the registry entry apps.fieldnotes.stages.prd in ArgoCDDeploy's releases/values.yaml on main and the live Application argocd-prd/fieldnotes-prd. This build cleans up after an undeployed stage: delete its registry entry and prune its Application first.
  ```

- when GitHub has no repo `REPO`: `GitHub has no repo pvginkel/FieldnotedDeploy:
  name the deploy repo as GitHub spells it, e.g. FieldnotesDeploy.`;
- when `REPO` is not spelled as GitHub spells it: `GitHub spells
  pvginkel/fieldnotesdeploy as FieldnotesDeploy, the spelling the stage's state
  is filed under: run with REPO=FieldnotesDeploy`. GitHub serves a repo under
  any case of its name, but TerraformState's paths are case-sensitive: another
  case finds no state, and a destroy would still remove `config/<stage>/`;
- when `REPO` or `STAGE` is empty or not a single path segment, or when
  `APP_PATH` is set and is not plain path segments joined by `/`. A build
  without parameters fails here on the empty `REPO` and changes nothing; that
  is how the job's first build registered its parameters.

A mistyped `APP_PATH` matches no entry and no Application, so the guard lets it
through; the plan's Job then fails on `the clone has no <APP_PATH>/terraform/
for the hook to apply`, having written nothing.

The guard does not check whether the stage's namespace is gone.

### What the build forgets rather than destroys

The prune took the stage's namespace with everything in it, the
`tf-presync-app` RoleBinding included. That RoleBinding is the Job's only grant
in a namespace (D33), so Terraform reading such an object now gets `403`. The
Job therefore drops every Kubernetes object in state that lives in a namespace
from the state, without deleting it: the plan's Job lists them as `an apply
forgets …`, the destroy's Job as `forgetting …`. Cluster-scoped objects such as
PVs, and everything outside Kubernetes (RBD images, ZFS datasets, databases,
buckets, the webhook), are destroyed for real. `tf-presync` gets no grant for
this.

A namespace that outlived its Application keeps those objects, its Secrets
among them: the build forgets them all the same, and they stay behind (D66's
accepted risk). Before the build, `cexec iac kubectl get namespace
<app>-<stage>` should answer `NotFound`. If it does not, removing that namespace
is a separate act, by hand.

### A build that stopped halfway

Run it again with the same parameters. Each step skips what is already done:

- an empty state skips the destroy (`presync: the state lists no resources to
  destroy`);
- a state that is already gone skips the destroy too (`presync: the backend
  holds no state at argocd/<REPO>/<STAGE>/terraform.tfstate: nothing to
  destroy`), and no run creates one;
- a folder already gone from TerraformState is skipped (`presync: the state
  repository has no argocd/<REPO>/<STAGE>/: nothing to remove`);
- once `config/<stage>/` is gone, the Job plans without its tfvars, and
  `Remove config folder` prints `pvginkel/<REPO> has no config/<STAGE>/ on main:
  nothing to remove.`

So a build whose `Remove config folder` failed is finished by a re-run whose Job
skips everything, and a Job that ended with `presync: the state still lists …:
its folder stays` is finished by a re-run that plans what is left.

The build deletes its Job however it ends, an abort included, and Terraform is
then killed where it stands, without a clean shutdown. A destroy cut off that way
can leave the state's lock held: the re-run then fails with Terraform's `Error
acquiring the state lock`. The lock is the branch
`locks/argocd/<REPO>/<STAGE>/terraform.tfstate` in TerraformState, and
force-unlocking means deleting that branch (AnsibleSpecs `decisions.md`,
"Concurrency control"). The Job's deadline, 30 minutes, kills it the same way,
and the build then fails in `waitForJobContainer` with no Job log in the
console. Its log stays in Elasticsearch for 7 days, as `kubernetes.namespace:"argocd-hooks"
and kubernetes.pod.name:destroy-stage-<build#>-*`
([A replaced hook's log](#a-replaced-hooks-log-kibana-or-the-api)).

### A build that fails at the plan

The Job inits and plans on the root's declarations alone. Its inputs are the
hook's credentials, `TF_VAR_stage` and, while `config/<stage>/` exists, the
stage's tfvars; the stage's namespace is not one of them. A root that needs more
fails the Job at `init` or `plan` and destroys nothing. The plan's Job writes
nothing either way, and neither does a failed `init`. A destroy's Job that fails
at its `plan` has already dropped the namespaced objects from the stage's stored state with
`terraform state rm` (its `forgetting …` lines); the re-run finds nothing left
to forget and plans the rest as before. The build's last line
is the Job's `presync: …`, and Terraform's error above it names the cause:

- `No value for required variable`: the root's declarations do not plan on
  their own, and the fix is in the deploy repo. KubeCoderDeploy's do not, as of
  2026-10-03: its `terraform/variables.tf` declares `namespace` with no default,
  and once `config/<stage>/` is gone, `zfs_dataset`, `zfs_quota`, `zfs_size` and
  `manage_webhook` have none either;
- anything else, from the state backend or from refreshing a resource still in
  state (Ceph, GitHub, the cluster), is the infrastructure, not the
  declarations.

A root `*.tf.json`, or a top level the reduction cannot read, fails the Job the
same way, naming the file and line.

### The webhook

A dedicated deploy repo's GitHub webhook belongs to the one stage whose tfvars
set `manage_webhook = true` ([Webhooks](#webhooks), D39). It is destroyed with
that stage, and destroying any other stage leaves it. A monorepo's belongs to no
stage, and no destroy removes it. FieldnotesDeploy's `dev` does not manage it. KubeCoderDeploy's `dev` does, and its `prd` sets `false`.
Destroying `dev` while `prd` stays deployed would delete the repo's only hook,
and the guard does not refuse that. `prd`'s pushes then reach Argo only through
the 30-minute refresh (D6). To give the surviving stage the hook, set
`manage_webhook = true` in its tfvars after the destroy, in a commit on `main`.
A stage that tracks another branch gets that commit through its promotion, as
it gets every change but a secret's renewal by SecretRotator (D35):
KubeCoderDeploy's `prd` through `KubeCoder/Promote-PRD`, never by a commit of
your own to `prd`, which `main` would lack. That job then refuses every
promotion, and SecretRotator every renewal there. Once the commit is on the
branch the stage tracks, refresh its Application by hand, since no hook delivers
that push. Its sync's apply creates the hook. Not before the destroy: while the
old hook exists, that create fails on GitHub's hook-already-exists.

## Giving an app its own architecture producer

An app appears in the federated architecture model only while a registered
producer publishes it, so every app on Argo carries a producer of its own in its
deploy repo. During the migration, HelmCharts' `helm-charts` producer published
each stage HelmCharts deployed, and each migrating app's producer took its stage
over at a handover. That producer is retired from Architecture's
`pipeline-producers.yaml` (slice 029), so an app that joins the model now has no
current producer and nothing to hand over from.

The generator is `gen-architecture`, from ArgoCDTools' `aac-tools` image. It
renders `chart/` with `config/<stage>/values.yaml` the way Argo renders it, reads
the judgment layer, and writes `docs/architecture/<producer>.yaml`. Its ids are
uuid5s of the same natural keys, under the same namespace constant, that
HelmCharts' generator used, so each migrated app kept its ids across its
handover.

A provider in another app resolves through the published set. The generator
publishes each Service it places on its workloads as an interface at its
in-cluster host, `<svc>.<ns>.svc`. It links every interface, exposed hosts
included, to the instances serving behind it (D55). A host the render cannot
place resolves to the instances that the published interfaces at that host
link. A host that resolves nowhere fails the build, and no artifact is written.
So a consumer builds only once its provider is published. Nothing re-runs the
consumer when the provider first publishes, so a new app whose provider is not
yet published is bootstrapped by hand.

The worked examples, to copy from:

| Deploy repo | Producer | Publishes | Case |
| --- | --- | --- | --- |
| `ArgoCDDeploy` | `argocd-deploy` | prd, from `main` | a new app: no current producer |
| `KubeCoderDeploy` | `kubecoder-deploy` | prd, from `prd` | a handover from `helm-charts`; dev is not published |
| `PipelinesDeploy` | `pipelines-deploy` | prd, from `main` | a new app: no current producer |

What the deploy repo carries:

- **`architecture.yaml`** at the root: the judgment layer. Its schema is what
  `gen-architecture --help` prints from the aac-tools toolchain (`cexec aac-tools
  gen-architecture --help`).
- **`Jenkinsfile.architecture`**: the Jenkins pipeline style guide's deploy-repo
  producer (<https://dev-guides.home/pipelines/types/deploy-architecture/>) with its
  header, stage and producer id changed. It declares its own push trigger and
  concurrency guard, and checks out the branch the job builds (`checkout scm`).
  Its stages call the library's `architectureProducer` steps
  (<https://dev-guides.home/pipelines/reference/architectureProducer/>):
  `generate(stage: '<stage>', producer: '<app>-deploy')` runs `gen-architecture`
  and `archive` archives `docs/architecture/*.yaml`, then `validate` runs
  `arch-validate docs/architecture/*.yaml` as the gate. `generate` and
  `validate` run in the `aac-tools` container, which the pod declares with
  `podYaml(templates: ['aac-tools'])`. The collector copies only `.yaml` files
  under an `architecture/` directory, from the job's last successful build, and
  `archive` refuses a pattern it would not copy.
- **`.architecturerc`**: see below.
- **`/docs/architecture/` in `.gitignore`**: the artifact is build output and is
  never committed.
- **`.kubecoder/project.yaml`**: `jenkins: AaC/<Repo>`. The last two `test`
  statements are the pipeline's two commands: `cexec aac-tools gen-architecture
  --stage <stage> --producer <app>-deploy` and `cexec aac-tools arch-validate
  docs/architecture/<app>-deploy.yaml`.

What a new producer would otherwise get wrong:

- **One pipeline publishes one stage, from one branch.** The artifact is
  attached to the pipeline, so a pipeline that built two stages would publish
  them alternately. The job builds the branch Argo syncs the stage from, and
  `Jenkinsfile.architecture` passes that stage to `--stage`, which is required
  and takes one value. That is the whole guard. The generator does not read the
  branch, and it has no rule about which stages an app publishes. KubeCoder
  publishes prd only. HomelabAppsDeploy's job publishes both of keycloak's
  stages from its one `main` build, as two producers with a file each
  ([An app in a monorepo](#an-app-in-a-monorepo)).
- **The annotation file states `introduced:`.** A deploy repo's history dates
  the repo, not the app, so the generator requires the key and has no fallback.
  A new app takes the date of the first commit that adds its deploy repo's
  `chart/`, as ArgoCDDeploy's does. An annotation file copied from HelmCharts'
  `charts/<app>/architecture.yaml` keeps HelmCharts' date, the first commit that
  adds `charts/<app>`. Every published element of the app carries that date:

  ```sh
  # HelmCharts is archived: git clone https://github.com/pvginkel/HelmCharts /work/scratch/HelmCharts
  git -C /work/scratch/HelmCharts log --diff-filter=A --reverse --format=%ad --date=short -- charts/<app> | head -1
  ```

- **The producer id is `<app>-deploy`**, where `<app>` is `name:` in
  `chart/Chart.yaml`. The generator keys every id on the chart's name, while
  Argo names the Application after the app's registry entry. The two must be
  equal, and nothing checks that yet. The id is not the repo name
  in kebab case, which would give `kube-coder-deploy`.
- **`.architecturerc` names the real sources.** The default `sources`,
  `:(glob)**/docs/architecture/**`, matches nothing at a deploy repo's head,
  because the artifact is not committed. The central architecture update fails a
  producer whose `sources` match nothing. The file carries these three keys and
  no others, because any other key also fails the producer:

  ```yaml
  generated: true
  sources:
    - architecture.yaml
    - chart/
    - config/<stage>/
  instructions: >
    The artifact is build output; edit only the judgment layer, architecture.yaml,
    whose schema is what gen-architecture --help prints from the aac-tools toolchain.
  ```

- **An owned product is minted once.** A `products:` entry makes this producer
  publish that «SoftwareProduct» element, and the element's id is a uuid5 of its
  natural key. A second producer that declares the same product mints the same
  id, and the collector then fails on the duplicate and publishes nothing. Search
  the published dataset first. Map an image to a product that another producer
  already publishes rather than owning it again. `argocd-deploy` owns
  `ss:argo-cd` and `ss:redis`.
- **Gaps are printed, not fatal.** When the render carries an image that
  `images:` does not map, the generator prints `gap: <what>` and the build stays
  green. The central architecture update reads those lines from the last green
  build. Map the image, or know why it stays a gap.

The order runs from a committed producer to a registered one:

1. Commit the files. `kc project test` in the deploy repo generates and
   validates the artifact. Two regenerations from the same commit must be
   byte-identical. A difference means render-time randomness reaches an id or
   an emitted field.
2. Create the Jenkins job `AaC/<Repo>` through the Jenkins API, with the push
   trigger in its `config.xml`: the style guide's new-repo recipe
   (<https://dev-guides.home/pipelines/guide/new-repo/>). Jenkins installs the repo's
   push hook when the job is created. Creating the job starts no build.
3. Push the published branch. The push starts the job's first build, and the
   first green build archives `docs/architecture/<app>-deploy.yaml`. A promotion
   branch must exist and carry the producer. KubeCoderDeploy's `prd` is created
   from `main` by its promote job's first run, at the prd cutover.
4. Only after that green build, register the producer: commit its entry to
   `pipeline-producers.yaml` on `main` in `pvginkel/Architecture`:

   ```yaml
   - id: <app>-deploy
     repo: pvginkel/<Repo>
     jenkinsJob: AaC/<Repo>
   ```

   A registered producer with no archived artifact fails the collector's
   discovery, and a failed collector run publishes nothing. `repo:` enrols the
   producer in the central architecture update.

Registering the producer and adding the app's registry entry
([above](#registering-undeploying-and-unregistering-an-app)) do not wait on each
other.

The central architecture update (`tooling/fleet.py` in `pvginkel/Architecture`)
does not yet serve a producer correctly when that producer builds a promotion
branch rather than the default branch. The update clones the `repo:` at its
default branch and pushes its edits there. `kubecoder-deploy` builds `prd`, and
its default branch is `main`. So what the update edits is not what the pipeline
publishes until `prd` is promoted.

### An app in a monorepo

`PlatformAddOnsDeploy` and `HomelabAppsDeploy` each carry the producer files
once, at the repo root, for every app in them (D50 as amended). An app is a
top-level directory holding `architecture.yaml`, and its producer id is
`<app>-deploy`, after that directory. The repo's `Jenkinsfile.architecture`
runs `generate(stage: 'prd', producer: '<app>-deploy')` inside `dir('<app>')`
for each app in turn, which writes `<app>/docs/architecture/<app>-deploy.yaml`,
then archives and validates `*/docs/architecture/*.yaml`. With no app
directory, both stages are skipped. PlatformAddOnsDeploy's file publishes `prd`
alone. HomelabAppsDeploy's also publishes the dev stage of an app that has a
`config/dev/`, as a second producer, `<app>-dev-deploy`: in the same
`dir('<app>')` it runs `generate(stage: 'dev', producer: '<app>-dev-deploy')`,
which writes `<app>/docs/architecture/<app>-dev-deploy.yaml` (keycloak's
`keycloak-dev-deploy`). The job, `AaC/<Monorepo>`, already exists. The root
`.architecturerc` serves every app: its `sources` and `instructions` name
`{path}` and `{producer}`, which the central architecture update fills with
each producer's own. So an app in a
monorepo brings its `architecture.yaml` and no pipeline, rc or job of its own.
One app's failing generate or validate fails the build, and AaC/Architecture
copies each producer from the job's last successful build, so every app's
model then stays at that build's until the failure is fixed.

Its entry in `pipeline-producers.yaml` names the monorepo, its job and the
app's directory, and a dev producer's entry differs only in its `id`:

```yaml
- id: <app>-deploy
  repo: pvginkel/<Monorepo>
  jenkinsJob: AaC/<Monorepo>
  path: <app>
```

`path:` scopes the producer to its directory. AaC/Architecture copies only its
own `<id>.yaml` from the job's build. The central update counts only the
commits under `<app>/`, and hands it the `gap:` lines printed below its own
`wrote docs/architecture/<id>.yaml` line, up to the next `wrote` line. When
several producers name one job, every one of them needs `path:`, or
AaC/Architecture's registry check fails its build. Register a producer only
after a green `AaC/<Monorepo>` build has archived its `<id>.yaml`: the
narrowed copy fails on a build that lacks the file. An app moving in from a
deploy repo of its own re-points the entry it already has
([`argocd-app-move.md`](argocd-app-move.md), step 8).

## Previewing a migrating app's diff before its cutover

Before a migration registers its entry, a hand-made Application can show what
the first sync would change on the live Helm release. It renders the deploy repo
exactly as the generated Application will, but has no `syncPolicy` and no
resources finalizer. It is read, then deleted. Phase A.5 left this check open
([`phases.md`](../../../AnsibleSpecs/argo-cd/phases.md) A.5); KubeCoder's dev
stage is the first to run it.

What the manifest cannot show:

- **Never named `<app>-<stage>`.** The registry entry generates that name
  (above), and the registry would take over an Application already holding it.
  Use `<app>-<stage>-preview`.
- **`helm.releaseName` pinned back to `<app>-<stage>`.** Argo passes the
  Application's name to `helm template` as the release name unless
  `spec.source.helm.releaseName` overrides it, so a preview would render
  `.Release.Name` as `<app>-<stage>-preview` where the generated Application
  renders `<app>-<stage>`. A chart that reads `.Release.Name` would then show
  differences its real first sync never makes. KubeCoder's chart reads only
  `.Release.Namespace` and is unaffected; set it regardless, so the next
  migration's preview is faithful without anyone having to notice.
- **Never synced.** A sync runs the PreSync hook against
  `argocd/<repo>/<stage>/terraform.tfstate`, which holds nothing until the
  cutover's state surgery. That apply would try to create the live dataset, PV and
  webhook, and the sync would then apply the chart over the Helm-owned release.
  *Refresh* and *App Diff* are reads; *Sync* is not.
- **Deleted with `kubectl`, never the UI's *Delete*.** With no finalizer,
  `kubectl delete` removes the Application alone. The UI dialog defaults to a
  cascading policy, and argocd-server then adds the resources finalizer, which
  deletes the live namespace and everything in it.
- **Applying and deleting it are the operator's keystrokes**, both with the
  prd-write kubeconfig (Conventions).
- The notification subscription covers every Application, this one included.
  It never syncs, so only `ArgoCDHealthDegraded` and, fifteen minutes on,
  `ArgoCDHealthStillDegraded` can fire, and they report the live release's
  health.

For KubeCoder's dev stage:

1. KubeCoderDeploy is pushed: Argo clones `origin/main`, never `/work`. List what
   HelmCharts changed in the chart since the copy, with the replay command in
   KubeCoderDeploy's `README.md`.
2. Apply. The quoted heredoc keeps `$ARGOCD_APP_REVISION` literal for Argo:

   ```sh
   cexec iac kubectl $KC apply -f - <<'EOF'
   apiVersion: argoproj.io/v1alpha1
   kind: Application
   metadata:
     name: kubecoder-dev-preview
     namespace: argocd-prd
   spec:
     project: releases
     source:
       repoURL: https://github.com/pvginkel/KubeCoderDeploy.git
       targetRevision: main
       path: chart
       helm:
         # The generated Application is named kubecoder-dev and renders that as
         # the release name; the preview has to say so itself.
         releaseName: kubecoder-dev
         valueFiles:
           - ../config/dev/values.yaml
         # All four, as the registry passes them: the library chart
         # required-guards each, so a missing one fails the whole render.
         parameters:
           - name: hook.repo
             value: https://github.com/pvginkel/KubeCoderDeploy.git
           - name: hook.revision
             value: $ARGOCD_APP_REVISION
           - name: hook.stage
             value: dev
           - name: hook.namespace
             value: kubecoder-dev
     destination:
       name: in-cluster
       namespace: kubecoder-dev
   EOF
   ```

3. Argo compares it on creation. The repo has no webhook until its cutover, so
   after a later push refresh it by hand (Webhooks).
4. Read the diff: the UI's *App Diff* with *Compact diff*, or each resource's
   *Diff* tab. The objects that differ:

   ```sh
   cexec iac kubectl $KC get application -n argocd-prd kubecoder-dev-preview \
     -o jsonpath='{range .status.resources[?(@.status=="OutOfSync")]}{.kind}/{.name}{"\n"}{end}'
   ```

5. Delete it, then confirm `kubecoder-dev` is still `Active`:

   ```sh
   cexec iac kubectl $KC delete application -n argocd-prd kubecoder-dev-preview
   cexec iac kubectl $KC get namespace kubecoder-dev
   ```

A sensible diff has these objects and these fields:

| Object | Expected difference |
| --- | --- |
| every object the chart renders | gains `argocd.argoproj.io/tracking-id` |
| `Namespace/kubecoder-dev` | gains `argocd.argoproj.io/sync-wave: "-1"` and `argocd.argoproj.io/sync-options: Prune=false` |
| `ConfigMap/kubecoder-controller-config` | the `worker` and `vsix` images: `dev-latest` → the pinned build's `dev-<n>` |
| `Deployment/kubecoder-controller` | `deployment` (a timestamp) and `checksum/config` → the new controllerConfig checksum; the controller, ingress and manual containers: image a digest → the pin, `imagePullPolicy` `Always` → `IfNotPresent`; `tunnel-reclaim`'s image: a digest → `:latest` |
| `Deployment/kubecoder-bot`, `Deployment/kubecoder-mcp` | image: a digest → the pin; `imagePullPolicy`: `Always` → `IfNotPresent` |

The PreSync Job is a hook, so the diff never lists it. Anything else is the
finding: another object, another field, or an object *Missing*. The exception is
a difference that one of the HelmCharts commits from step 1 explains. That is a
replay KubeCoderDeploy still owes, not a defect.

prd's set has the same rows, with `kubecoder-prd` in place of `kubecoder-dev`, and
`prd-latest` and `prd-<n>` in place of `dev-latest` and `dev-<n>`. It has one more object:
`Service/kubecoder-mcp-public`, which only prd's render carries, and which gains
the tracking-id and nothing else. The cutover itself reviewed the generated
Application, not a preview.

## What a cutover does not change

The preview above shows what the first sync *will* do. It cannot show what the
sync leaves alone, and that set is not empty: **a field the old Helm chart set
and the new render omits survives the cutover, at its Helm value, indefinitely.**

Argo's default apply is client-side. To tell "a field I used to declare and have
now dropped" from "a field the API server defaulted", it reads
`kubectl.kubernetes.io/last-applied-configuration` — which Helm-created objects
do not carry, because Helm applies server-side and writes none. Without it the
three-way merge degrades to a two-way one whose delete bucket is always empty.
Turning on server-side apply does not rescue it either: the field is owned by
the field manager `helm`, and server-side apply deletes a field only when the
manager that owns it stops declaring it.

It is a one-time artifact. Argo's first apply writes the annotation itself, so
every later chart change removes fields normally. Only what the *old* chart set
and the new one never mentions stays frozen.

**The pre-flight.** A field sticks exactly when `metadata.managedFields` says
`helm` owns it and the render never declares it; an object Helm created that the
render does not contain is never adopted and never pruned. Both are computable
before the cutover, and should be, for every migrating app:

```sh
cexec iac helm template <ns> chart --namespace <ns> \
  --values config/<stage>/values.yaml \
  --set hook.repo=<repo>,hook.revision=<sha>,hook.stage=<stage>,hook.namespace=<ns> > /tmp/render.yaml
cexec iac kubectl $KC get serviceaccount,configmap,secret,persistentvolumeclaim,service,\
deployment,statefulset,daemonset,job,cronjob,ingress,networkpolicy,role,rolebinding,externalsecrets \
  -n <ns> -o json --show-managed-fields \
  | jq '.items |= map(if .kind == "Secret" then del(.data, .stringData,
      .metadata.annotations["kubectl.kubernetes.io/last-applied-configuration"]) else . end)' \
  > /tmp/live.json
# cluster-scoped objects one at a time, passed as extra arguments
python3 /work/Ansible/support/argo-migrate/stuck_fields.py \
  <ns> /tmp/render.yaml /tmp/live.json /tmp/ns.json /tmp/clusterrole.json
```

The `jq` filter drops every Secret's values before the dump reaches disk: the
test reads only `managedFields`, which names a Secret's keys but never holds its
values, so nothing the output depends on is lost and no credential lands in
`/tmp`.

Read the two lists it prints. An object absent from the render is either
something the deploy repo forgot, or output of another controller — ESO's
materialised Secrets show up here and are not findings, since the render carries
the `ExternalSecret` that produces them. A stuck field is a decision: declare it
in the chart (which takes ownership, and is what makes it changeable afterwards),
patch it out once at cutover, or accept it.

For KubeCoder the residue is two things. The first is a stale `deployment`
annotation on the bot and MCP pod templates. The second, on every adopted object,
is `metadata.labels` and `metadata.annotations`, which the chart does not render
at all. So `app.kubernetes.io/managed-by: Helm` and `meta.helm.sh/release-name`
outlive the migration. That last one is inert in itself, but anything keyed on
those labels keeps reading a migrated app as Helm-managed.

The five pinned containers' `imagePullPolicy`, which Helm set to `Always`, is not
residue. KubeCoderDeploy's chart declares it `IfNotPresent`, so the first sync
takes the field over, and the diff table above shows the change.

The mechanism was proven on 2026-09-20 on a throwaway ConfigMap: the field
manager `helm` created it with two fields, and `argocd-controller` then applied
it with one. The other field survived a client-side apply, a server-side apply
with `--force-conflicts`, and a server-side re-apply after helm's
`managedFields` entry had been deleted. It went only once `argocd-controller`
had declared the field itself and a later apply dropped it. The pre-flight's
first run that day, before KubeCoderDeploy's chart declared the pull policy,
counted 52 stuck fields on `kubecoder-dev` and 55 on `kubecoder-prd`, every one
of them the residue above or that pull policy.

The alternative to adopting in place is recreating: delete the namespace and let
Argo build the release from nothing, which needs no enumeration because nothing
is inherited. It costs an outage of everything in the stage and leaves the PV
`Released` with a stale `claimRef` to clear, so it suits a stage with no live
state to interrupt. Which of the two is the estate's default is not yet decided.

## Bootstrapping Argo from nothing

Steps 1 to 3 are as run on 2026-09-04. Only when the cluster, or the
`argocd-prd` namespace, is gone. On an empty cluster, External Secrets goes in
by hand first: the chart carries ExternalSecrets, and every deploy repo is
private. The whole sequence is [`cluster-bootstrap.md`](cluster-bootstrap.md).

Before anything: `ArgoCDDeploy` pushed — the first self-sync clones
`origin/main`, so any bootstrap-time fix left unpushed is reverted by it; the
three leaves under `eso/prd/argocd/prd/` and the hook's under
`eso/prd/argocd-hooks/` written; the Keycloak client `argocd` present
(confidential, redirect URIs `https://argocd.home/auth/callback`,
`https://argocd/auth/callback` and `http://localhost:8085/auth/callback`); and
the age keypair checked once —
`bao kv get -field=age_secret_key kv/iac/tf-backend | age-keygen -y` must print
the recipient committed in `config/prd/values.yaml`.

1. Give Helm a namespace it will adopt. The chart carries `Namespace/argocd-prd`
   as a tracked manifest, and `--create-namespace` makes Helm refuse it:

   ```sh
   cexec iac kubectl $KC create namespace argocd-prd
   cexec iac kubectl $KC label namespace argocd-prd app.kubernetes.io/managed-by=Helm
   cexec iac kubectl $KC annotate namespace argocd-prd \
     meta.helm.sh/release-name=argocd-prd meta.helm.sh/release-namespace=argocd-prd
   ```

2. Pre-apply the three CRDs server-side and stamp them the same way. The
   upstream subchart ships them as templates, not in `crds/`, so Helm cannot
   otherwise resolve the chart's own AppProject and ApplicationSet kinds; and
   `--server-side` is required because the rendered CRDs exceed the annotation
   limit a client-side apply writes into:

   ```sh
   cexec iac sh -c 'cd /work/ArgoCDDeploy && helm dependency build chart && \
     helm template argocd-prd chart -n argocd-prd -f config/prd/values.yaml \
       -s charts/argo-cd/templates/crds/crd-application.yaml \
       -s charts/argo-cd/templates/crds/crd-applicationset.yaml \
       -s charts/argo-cd/templates/crds/crd-appproject.yaml \
     | kubectl '"$KC"' apply --server-side -f -'
   for c in applications.argoproj.io applicationsets.argoproj.io appprojects.argoproj.io; do
     cexec iac kubectl $KC label crd $c app.kubernetes.io/managed-by=Helm --overwrite
     cexec iac kubectl $KC annotate crd $c meta.helm.sh/release-name=argocd-prd \
       meta.helm.sh/release-namespace=argocd-prd --overwrite
   done
   ```

3. Install. The release name must be `argocd-prd`, the Application's own name,
   or the first self-sync creates a renamed copy of every object beside the
   running ones:

   ```sh
   cexec iac sh -c 'cd /work/ArgoCDDeploy && \
     helm install argocd-prd chart --namespace argocd-prd --values config/prd/values.yaml'
   ```

4. The install brings up `releases`, which syncs on its own and creates every
   Application in the registry. Read it (Reading Argo without the CLI): Synced,
   and the Application list back. If `releases` shows a `ComparisonError` or has
   created nothing, refresh it by hand (Webhooks).
5. Argo's registry entry already exists (ArgoCDDeploy `releases/values.yaml`,
   `apps.argocd`), so the `argocd-prd` Application appears OutOfSync. Sync it
   once by hand — Argo has adopted itself. Log in via SSO to confirm the client.
6. ArgoCDDeploy's relay webhook exists and survives a rebuild; GitHub's creation
   ping, or a redelivery, logs "all 1 receivers accepted" at the relay.
7. Delete the release record step 3's `helm install` left. Argo renders with
   `helm template` and never reads it, but while it exists `helm list -A` shows
   Argo CD as a Helm release, and a stray `helm upgrade` or `helm uninstall`
   would act on Argo CD itself:

   ```sh
   cexec iac kubectl $KC -n argocd-prd delete secret sh.helm.release.v1.argocd-prd.v1
   ```

8. Mint the `kubecoder` account's token anew:
   [its procedure](#the-kubecoder-accounts-token), steps 1 to 5. Step 2 finds
   no ids, so there is nothing to revoke. The rebuild recreated
   `argocd-secret`, whose `server.secretkey` signs the account's tokens and
   which lists their ids, so Argo refuses the token every prd environment
   holds. A running environment keeps the refused token until it restarts.

## Known behaviours

- **A change pushed to every deploy repo at once: Jenkins and nginx last.** Their
  syncs restart Jenkins and nginx, so every build in flight dies and every webhook GitHub sends
  meanwhile gets a 502 and is lost — the pushes that landed before them would never build. Seen
  at the Kyverno memory-request cleanup of 2026-10-07, pushed unbatched to 47 repos, where the
  operator had to take over the failing pipelines. Push the rest first, let their builds and
  syncs finish, then those two. Both are directories of HomelabAppsDeploy, `jenkins/` and
  `nginx/`, beside other apps: that repo's other directories go with the rest, and `jenkins/` and
  `nginx/` follow in a push of their own. A commit leaves an app whose directory it does not
  touch as it was ([`manifest-generate-paths`](#registering-undeploying-and-unregistering-an-app)),
  but only until the repo-server's cached render of that app expires.
- **An untouched app in a monorepo still syncs, a day later.** The cached render
  `manifest-generate-paths` keeps expires 24 hours after it was written, and at once on a restart
  of `argocd-prd-redis`, which has no persistence. The app then re-renders at the repo's newest
  commit, its `tf-presync-revision` changes, and it syncs and runs its hook with nothing of its
  own changed. Seen 2026-11-09: one push to `jenkins/` and one to `prometheus/` the morning before
  re-ran about 30 hooks across both monorepos, in waves at the 30-minute reconcile ticks, and a
  GitHub outage at that hour failed 11 of them, each raising `ArgoCDSyncStillFailed`.
- **A manual sync by `kubectl patch` inherits the last operation's fields.** A
  patch that sets `.operation` without `sync.revision` or `sync.resources` does
  not clear them: the controller keeps the previous operation's values in
  `status.operationState.operation`. On an app with a PreSync hook (`argocd-prd`'s
  redis-secret-init), it resumes from that copy after the hook, so the sync runs
  at the old revision or on the old resource list, and still ends `Succeeded`
  ("Partial sync operation", or `configured` with nothing written). Seen at the
  registry switch on 2026-09-28. What worked there: set `sync.revision` to the
  SHA and list `sync.resources` explicitly. Whether a full sync by patch can
  shed an earlier partial one's list is untested; the UI's Sync is the
  alternative. Check the objects afterwards, not only the phase.
- **Namespace before hook.** The sync engine creates the destination Namespace
  ahead of the PreSync phase. App Terraform that creates it fails.
- **Sync-phase failures are not atomic.** Valid objects in the same wave are
  applied; only a hook failure leaves the cluster untouched.
- **A failure alerts twice: the event, then the state.** `on-sync-failed`, with
  Argo's error text, and `on-health-degraded` fire once per condition. The
  templates set no end time, so Alertmanager expires the event after its
  five-minute resolve timeout, failed app or not, and its receiver sends no
  "resolved": its notification stays until cleared by hand. The state is
  prometheus's, from PlatformAddOnsDeploy `prometheus/`: `ArgoCDSyncStillFailed`
  fires ten minutes after Argo sets `SyncError` on an app and stops auto-syncing
  it, as when its retries are spent
  on a revision it will not try again on its own, or its prune guard refuses a
  sync that would delete every resource; `ArgoCDHealthStillDegraded` fires after
  fifteen minutes Degraded. Each stays up until the app recovers, for a failed
  sync a new commit or a manual sync that succeeds, then resolves. An app Argo
  does not auto-sync, its own among them, gets no standing sync alert: its
  failed sync is the event alone. `ArgoCDAlertsBlind` fires when Prometheus has
  had no application metrics from the controller for fifteen minutes, which
  leaves both blind.
- **Every webhook-relay build leaves `argocd-prd` OutOfSync.** DockerImages writes each relay
  build's number into ArgoCDDeploy's `config/prd/values.yaml` (`relay.image`), the version
  poller's scheduled rebuilds included, and Argo's own Application never syncs on its own (D3).
  The relay runs its previous build until you sync `argocd-prd` by hand; the diff is the relay
  Deployment's image.
- **One hook Job per app, latest run only.** The fixed name
  `tf-presync-<app>-<stage>` lets `BeforeHookCreation` replace it on every sync
  and retry, so an earlier attempt's log is only in Elasticsearch (above).
  It also makes every other retry a stale one that deletes the failed Job and
  runs nothing, which is why the registry's retry limit stays even (6). The Job
  goes with the Application.
- **Rebuilds.** Argo runs on prd only, deploys only into prd (`in-cluster`) and
  keeps no node-local state, so neither a prd node rebuild nor a `srvk8sdev`
  rebuild touches it.
