# `jenkins_agent` role

Runs a Jenkins inbound agent on the host itself, as the systemd unit `jenkins-agent.service`. Its
builds run as the user `jenkins`, who becomes root there without a password.

Applied by `site.yml` to the inventory group `jenkins_agent`, after `bootstrap` and `baseline`. Today
that is the test VM `srvk3stest` ([`test-vm.md`](../../../docs/runbooks/test-vm.md)). Not srviac,
whose agent is a container that [`iac_agent`](../iac_agent/README.md) installs under the same unit
name.

**Any build that lands here is root on the host.** So give the group only a host that holds nothing a
build may not have, and the node a label of its own that a build has to name.

## What it does

- Installs Java 21, git and curl from Ubuntu's archive. No Docker.
- Makes the user `jenkins`, with its home at `jenkins_agent_home` and passwordless sudo
  (`/etc/sudoers.d/jenkins-agent`).
- Makes `/etc/jenkins-agent/` (root, `0700`), where the node's secret goes.
- Keeps needrestart from restarting the agent (`/etc/needrestart/conf.d/jenkins-agent.conf`). Without
  that, a build that installs a package could restart the agent it runs on, and so end itself. The
  agent takes up a new Java at its next start.
- Installs the launcher and the unit, and starts it. At each start the launcher fetches the
  controller's own copy of the agent, so that the two are of one version, and connects out over a
  WebSocket. Nothing listens on the host for it.

## The node in Jenkins, and its secret

The role makes neither. The node is made in Jenkins by hand, with the name `jenkins_agent_node` and
the remote root directory `jenkins_agent_home`, and Jenkins makes the secret with it.

The secret goes in `/etc/jenkins-agent/secret`, a file of root's. The role neither writes nor reads
it, because every run prints its diffs, and it is in no repository and not in OpenBao. Until the file
is there the unit tries again every 30 seconds, and its journal says `/etc/jenkins-agent/secret is
missing or empty.` An agent that runs takes a replaced file up only when it is restarted. systemd
hands the agent a copy of its own (`LoadCredential`), so the secret is on no command line. A build can
read that copy.

[`test-vm.md`](../../../docs/runbooks/test-vm.md) has the commands for both.

## Inputs

All optional — see `defaults/main.yml`.

| Variable | Default | Meaning |
|---|---|---|
| `jenkins_agent_controller_url` | `https://jenkins.webathome.org/` | The controller, with its trailing slash. |
| `jenkins_agent_node` | `inventory_hostname` | The name of the node in Jenkins. |
| `jenkins_agent_home` | `/var/lib/jenkins-agent` | The home of `jenkins`, and the node's remote root directory. |

## Tests

`python3 -m unittest discover -s ansible/roles/jenkins_agent/tests` (part of the root component's
`kc project test`) covers the launcher: what it starts the agent with, and what it says on a host
without a secret.
