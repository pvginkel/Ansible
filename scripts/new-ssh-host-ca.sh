#!/usr/bin/env bash
# Make the next SSH host CA key and leave it, encrypted, on a branch of this repo: step 1 of
# docs/runbooks/ssh-host-ca-rotation.md, which can be done days before the rest of it.
#
# Run on wrkdev by the operator, who saves both halves in RoboForm:
#
#   scripts/new-ssh-host-ca.sh
#
# It asks for a new passphrase without showing it, generates the key, shows the encrypted key to
# copy into RoboForm, and reads both back from there until they fit. Then it writes the step_ca
# role's three SSH host CA files, the key and the passphrase under ansible-vault, commits them on
# top of origin/main in a worktree of its own, and pushes that as the branch ssh-host-ca-new-key.
# main and your checkout stay as they are, and step-ca goes on signing with the old key: nothing
# reads the branch until the runbook's step 3 takes the files from it.
#
# The key is in the clear nowhere. Its passphrase is on no command line and in no file; ssh-keygen
# gets it from this script, as its SSH_ASKPASS. NO_PUSH=1 leaves the push out, only for a test.
set -euo pipefail
umask 077

if [ -n "${CA_PASSPHRASE+set}" ]; then # called by ssh-keygen, below
  printf '%s\n' "$CA_PASSPHRASE"
  exit
fi

BRANCH=ssh-host-ca-new-key
FILES=ansible/roles/step_ca/files
SELF=$(realpath "$0")
REPO=$(dirname "$(dirname "$SELF")")
VAULT=(${KUBECODER_ENVIRONMENT_ID:+cexec iac} poetry run ansible-vault)
cd "$REPO"
if [ -z "${ANSIBLE_VAULT_PASSWORD_FILE:-}" ]; then
  export ANSIBLE_VAULT_PASSWORD_FILE=$REPO/ansible/.vault_pass
fi

vault() { (cd "$REPO/ansible" && "${VAULT[@]}" "$@"); }
keygen() { # <passphrase> <ssh-keygen's arguments>
  CA_PASSPHRASE=$1 SSH_ASKPASS=$SELF SSH_ASKPASS_REQUIRE=force ssh-keygen "${@:2}"
}
public() { cut -d' ' -f1,2; }

git fetch -q origin
if git rev-parse -q --verify "origin/$BRANCH" >/dev/null &&
  git ls-remote --exit-code origin "refs/heads/$BRANCH" >/dev/null; then
  echo "STOPPED: the branch $BRANCH is there already, with a key made earlier; nothing done"
  exit 1
fi
if ! printf x | vault encrypt --output - - 2>/dev/null | vault decrypt --output - - 2>/dev/null | grep -qx x; then
  echo "STOPPED: ansible-vault does not work here; nothing done. It needs \`poetry install\` in $REPO,"
  echo "and the vault's password in $ANSIBLE_VAULT_PASSWORD_FILE"
  exit 1
fi
if [ -z "${NO_PUSH:-}" ] && ! git push -q --dry-run origin "origin/main:refs/heads/$BRANCH"; then
  echo "STOPPED: git may not push to origin from here; nothing done"
  exit 1
fi

d=$(mktemp -d)
cleanup() {
  stty echo 2>/dev/null || true
  git worktree remove --force "$d/tree" 2>/dev/null || true
  find "$d" -type f -exec shred -u {} + 2>/dev/null || true
  rm -rf "$d"
}
trap cleanup EXIT

echo "1. In RoboForm, generate a new password of 32 characters or more, and save it as a new entry:"
echo "     homelab-ca SSH host CA key passphrase (new)"
while :; do
  IFS= read -rsp "   Paste it here, then Enter (nothing shows): " pass && echo
  [ "${#pass}" -ge 32 ] && break
  echo "   That has ${#pass} characters; it takes 32 or more."
done
keygen "$pass" -q -t ed25519 -f "$d/key" -C homelab-ssh-host-ca </dev/null

echo
echo "2. Save these lines, all of them, in RoboForm as a second new entry:"
echo "     homelab-ca SSH host CA key (encrypted) (new)"
echo
cat "$d/key"
echo
echo "3. Now copy both back out of RoboForm, which shows that they are saved."
while :; do
  : >"$d/back"
  stty -echo # across the whole paste: read -s alone shows what arrives between two lines
  echo "   Paste the key from RoboForm, then Enter (nothing shows):"
  while IFS= read -r line; do
    line=${line%$'\r'}
    [ -n "$line" ] && printf '%s\n' "$line" >>"$d/back"
    [ "$line" = "-----END OPENSSH PRIVATE KEY-----" ] && break
  done
  again=
  while [ -z "$again" ]; do # an Enter after the key's own last line leaves an empty one
    IFS= read -rsp $'\r   Paste the passphrase from RoboForm, then Enter (nothing shows): ' again
  done
  stty echo
  echo
  if keygen "$again" -y -f "$d/back" 2>/dev/null </dev/null | public | cmp -s - <(public <"$d/key.pub"); then
    echo "   They fit."
    break
  fi
  echo "   They do not fit: the key or the passphrase differs from the one made here. Once more."
done

umask 022 # for the files git checks out
git worktree add -q --detach "$d/tree" origin/main
vault encrypt --output - - <"$d/key" >"$d/tree/$FILES/ssh_host_ca_key"
printf '%s' "$pass" | vault encrypt --output - - >"$d/tree/$FILES/ssh_host_ca_password"
cp "$d/key.pub" "$d/tree/$FILES/ssh_host_ca_key.pub"
git -C "$d/tree" commit -q -m "step_ca: the next SSH host CA key, not in use yet" -- "$FILES"

# What the branch holds, read back as the step_ca role reads it.
stored() { git -C "$d/tree" show "HEAD:$FILES/$1"; }
umask 077
stored ssh_host_ca_key | vault decrypt --output - - 2>/dev/null >"$d/stored"
if ! keygen "$(stored ssh_host_ca_password | vault decrypt --output - - 2>/dev/null)" -y -f "$d/stored" </dev/null |
  public | cmp -s - <(stored ssh_host_ca_key.pub | public); then
  echo "STOPPED: the encrypted files do not open as they should; nothing is pushed"
  exit 1
fi

if [ -z "${NO_PUSH:-}" ]; then
  git -C "$d/tree" push -q origin "HEAD:refs/heads/$BRANCH"
fi
echo
echo "4. DONE: the new key is on the branch $BRANCH, encrypted. Its fingerprint:"
echo "     $(ssh-keygen -lf "$d/key.pub")"
echo "   Leave the two older RoboForm entries: the old key stays in use until the runbook's step 3."
