#!/bin/bash
# The helpers of docs/runbooks/secret-rotator-*.md, for a shell without a terminal, such as an
# agent's. Source it at the start of every command block, since such a shell keeps nothing:
#
#   cd /work/Ansible && . scripts/rotator-agent.sh
#
# It logs in to OpenBao (scripts/bao-login.sh). No helper prints a secret or puts one on a command
# line. docs/runbooks/secret-rotator-go-live.md § How an agent runs a step says when to use which.

# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/bao-login.sh" || return 1

# bao: OpenBao's CLI. A command that reads no stdin takes </dev/null.
bao() { cexec iac bao "$@"; }

# k: kubectl on prd with write access. It passes no stdin.
k() { cexec iac kubectl --kubeconfig "$HOME/.kube/config-prd-write" --context prd "$@" </dev/null; }

# jcurl <path> [curl options]: Jenkins, with the login off the command line.
jcurl() {
  local path=$1
  shift
  curl -gfsS -K <(printf 'user = "%s:%s"\n' "$JENKINS_USER" "$JENKINS_TOKEN") "$@" "$JENKINS_URL$path"
}

# night [build]: the console of a nightly run, the last one without a build number, without the
# time Jenkins puts before each line.
night() {
  jcurl "/job/IaC/job/Scheduled%20Secret%20Rotation/${1:-lastBuild}/consoleText" \
    | sed 's/^\[[0-9]\{4\}-[0-9T:.Z-]*\] //'
}

on_srviac() { ssh -o BatchMode=yes -o ConnectTimeout=10 ansible@srviac "$@"; }

# iacsh: runs the bash script on its stdin in one iac container on srviac. In the script, `check
# '<python>'` runs a snippet logged in to OpenBao as the rotator, where val("<leaf>#<key>") is a
# key's value, and $C is the cluster, prd unless C is set.
iacsh() {
  local script
  script=$({
    printf 'export C=%q\n' "${C:-prd}"
    cat <<'PRE'
py=$(sed -n '1s/^#!//p' /usr/local/bin/secret-rotator)
check() { "$py" -c 'import os, sys
from secret_rotator.openbao import OpenBao
bao = OpenBao()
bao.login_approle(os.environ["SECRET_ROTATOR_ROLE_ID"], os.environ["SECRET_ROTATOR_SECRET_ID"])
def val(path):
    leaf, key = path.split("#")
    return bao.read(leaf).data[key]
exec(sys.argv[1])' "$1"; }
PRE
    cat
  } | base64 -w0)
  on_srviac "sudo iac -c 'echo $script | base64 -d > /dev/shm/iacsh && exec bash /dev/shm/iacsh'" </dev/null
}

# srviac '<command>': one command in an iac container on srviac.
srviac() { iacsh <<<"$*"; }

# check '<python>': one snippet in an iac container on srviac, as iacsh gives it.
check() { iacsh <<<"check $(printf %q "$1")"; }

# stamp <leaf> <key>: stamps the key with the day its leaf's current version was written.
stamp() {
  local day
  day=$(bao kv metadata get -mount=kv -format=json "$1" </dev/null \
    | jq -r '.data.versions[.data.current_version | tostring].created_time[:10]')
  srviac "secret-rotator stamp $1 $2 --rotated-at $day"
}

# rstart <leaf>: starts `secret-rotator run <leaf>` in the tmux session `rotate` on srviac, which
# outlives this shell and a restart of its environment. One at a time. The tmux server is one of
# its own, `agent`: the operator's UI and `secret-rotator-run` are on the default one.
rtmux() { on_srviac "tmux -u -L agent $*" </dev/null; }
rstart() {
  rtmux "set-option -g history-limit 50000 \; set-option -g remain-on-exit on \; new-session -d -s rotate -x 220 -y 50 \"sudo iac -c 'secret-rotator run $1'\""
}

# rwait [seconds]: waits until the run asks something or ends, at most 3000 s without a number.
# It prints `ASKS: <prompt>`, `ENDED exit=<n>`, `STILL RUNNING` or `NO SESSION`.
rwait() {
  on_srviac bash -s -- "${1:-3000}" <<'WAIT'
t() { tmux -u -L agent "$@"; }
end=$((SECONDS + $1))
while [ $SECONDS -lt $end ]; do
  state=$(t display-message -p -t rotate '#{pane_dead} #{pane_dead_status}' 2>/dev/null) && [ -n "$state" ] \
    || { echo "NO SESSION"; exit 2; }
  [ "${state%% *}" = 1 ] && { echo "ENDED exit=${state#* }"; exit 0; }
  last=$(t capture-pane -p -J -t rotate | sed 's/[[:space:]]*$//' | grep -v '^$' | tail -n 1)
  [[ $last =~ (\?|\[y/N\]|for\ none\]|\(hidden\):|for\ none\):|hides\ it\ again)$ ]] \
    && { echo "ASKS: $last"; exit 0; }
  sleep 3
done
echo "STILL RUNNING"
exit 124
WAIT
}

# rsee: all that the run has printed. It prints nothing while a value is revealed on the screen.
rsee() {
  on_srviac bash -s <<'SEE'
text=$(tmux -u -L agent capture-pane -p -J -S - -t rotate | sed 's/[[:space:]]*$//' | grep -v '^$')
case $text in *"hides it again") echo "REVEALED: not shown"; exit 3 ;; esac
printf '%s\n' "$text"
SEE
}

# rsend <answer>: answers the prompt rwait named. Never a secret: it would be on a command line.
rsend() { rtmux "send-keys -t rotate -l '$1' \; send-keys -t rotate Enter"; }

# rend: closes the session, only after rwait has read ENDED.
rend() { rtmux "kill-session -t rotate"; }
