#!/usr/bin/env bash
# Runs the Jenkins inbound agent, as the user jenkins-agent.service names.
# Usage: jenkins-agent-launch.sh <controller url> <node> <work directory>
#
# The agent reads the node's secret itself, with `-secret @file`, so the
# secret is on no command line.

set -euo pipefail

# The version the role installs, by its own path: a build may install
# another Java, and /usr/bin/java then points there.
JAVA="${JAVA:-/usr/lib/jvm/java-21-openjdk-amd64/bin/java}"

controller_url=$1
node=$2
work_dir=$3

# systemd's copy of /etc/jenkins-agent/secret.
secret_file="${CREDENTIALS_DIRECTORY:-}/agent_secret"

if [[ ! -s "$secret_file" ]]; then
    echo "jenkins-agent-launch: /etc/jenkins-agent/secret is missing or empty." >&2
    echo "  Put the secret of the node '$node' in it, which ${controller_url}computer/$node/" >&2
    echo "  shows to an admin. The agent then starts by itself within a minute." >&2
    exit 1
fi

# The controller's own copy of the agent, so that the two are of one version.
curl -fsS --max-time 120 -o "$RUNTIME_DIRECTORY/agent.jar" "${controller_url}jnlpJars/agent.jar"

exec "$JAVA" -jar "$RUNTIME_DIRECTORY/agent.jar" \
    -url "$controller_url" \
    -name "$node" \
    -workDir "$work_dir" \
    -webSocket \
    -secret "@$secret_file"
