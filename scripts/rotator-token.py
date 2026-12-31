#!/usr/bin/env python3
"""Take one of the tokens SecretRotator needs, made by hand on a website, into OpenBao.

    scripts/rotator-token.py <name>           ask for the token, try it, store it
    scripts/rotator-token.py --check <name>   try a stored token again, or with `all` every one

The names, and what each token is for, are TOKENS below; the page each is made on is in
docs/runbooks/secret-rotator-go-live.md. Run it from a checkout of this repo that holds the vault
password: a KubeCoder environment, or wrkdev. The token `telegram` also needs a checkout of
PlatformAddOnsDeploy beside it.

It logs in to OpenBao (scripts/bao-login.sh), asks for the token without showing it, and tries it on
the site it belongs to. A token the site refuses, or one of another account, is not stored. The
token then goes to `bao` on stdin, as a new leaf, or as a patch where the leaf exists. It is never
on a command line, in a file or in the output.

Two options exist only to test the prompt: `--prefix <path>` stores below another path, one nothing
reads, and `--no-try` skips the site, for a made-up value.
"""

import argparse
import base64
import binascii
import getpass
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
CEXEC = ["cexec", "iac"] if os.environ.get("KUBECODER_ENVIRONMENT_ID") else []
LOGIN = '. "$0/scripts/bao-login.sh" && exec "$@"'
YOUTRACK = "https://issues.webathome.org"
JENKINS = "https://jenkins.webathome.org"
GITHUB = "https://api.github.com"
OWNER = "pvginkel"
ALERTS = "PlatformAddOnsDeploy/prometheus/config/prd/values.yaml"
ALERTS_RECEIVER = "telegram-direct"


class Refused(Exception):
    """The token is not stored: what is wrong with it."""


class Owed(Exception):
    """The token is right, and something beside it is still to do."""


def fetch(url, headers=None, data=None, method=None, page=False):
    """The status, the JSON answer, or the text of a page, and the headers. The URL may hold the
    token: no error names it."""
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            status, raw, got = answer.status, answer.read(), answer.headers
    except urllib.error.HTTPError as e:
        status, raw, got = e.code, e.read(), e.headers
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Refused(f"the site did not answer ({type(e).__name__}); try again") from None
    try:
        return status, raw.decode() if page else json.loads(raw), got
    except ValueError:
        return status, {}, got


def bearer(token):
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


# --- OpenBao --------------------------------------------------------------------------------------


def bao(*args, value=None):
    return subprocess.run([*CEXEC, "bao", *args], input=value or "", text=True, capture_output=True)


def metadata(leaf):
    """The leaf's metadata, None when there is no such leaf."""
    got = bao("kv", "metadata", "get", "-mount=kv", "-format=json", leaf)
    if got.returncode == 0:
        return json.loads(got.stdout)["data"]
    if "No value found" in got.stderr + got.stdout:
        return None
    raise Refused(f"OpenBao did not answer for kv/{leaf}: {got.stderr.strip()}")


def read(leaf, key):
    got = bao("kv", "get", "-mount=kv", f"-field={key}", leaf)
    if got.returncode:
        raise Refused(f"kv/{leaf} holds no {key} that can be read")
    return got.stdout.strip()


def store(leaf, token, extra):
    """Writes the leaf's token, on stdin, and returns the version it became."""
    known = metadata(leaf)
    pairs = [f"{k}={v}" for k, v in extra.items()] + ["token=-"]
    if known is None:
        verb = ["put", "-cas=0"]
    else:
        latest = known["versions"][str(known["current_version"])]
        gone = latest["destroyed"] or latest["deletion_time"]
        verb = ["put", f"-cas={known['current_version']}"] if gone else ["patch"]
    got = bao("kv", verb[0], "-mount=kv", *verb[1:], "-format=json", leaf, *pairs, value=token)
    if got.returncode:
        raise Refused(f"OpenBao refused the write to kv/{leaf}: {got.stderr.strip()}")
    return json.loads(got.stdout)["data"]["version"]


# --- The sites ------------------------------------------------------------------------------------


def alerts_chat(repos):
    """The id of the alerts' group, where Alertmanager posts too, from its settings. They are in a
    private repository, so no error names it."""
    path = repos / ALERTS
    try:
        values = yaml.safe_load(path.read_text())
    except FileNotFoundError:
        raise Refused(f"there is no {path}: clone PlatformAddOnsDeploy beside Ansible") from None
    except yaml.YAMLError:  # it quotes the file
        raise Refused(f"{path} is no YAML") from None
    for receiver in values["alertmanager"]["config"]["receivers"]:
        if receiver["name"] == ALERTS_RECEIVER and "chat_id" in receiver["telegram_configs"][0]:
            return receiver["telegram_configs"][0]["chat_id"]
    raise Refused(f"{path} gives {ALERTS_RECEIVER} no chat_id: pull PlatformAddOnsDeploy")


def telegram(token):
    def call(method):
        return fetch(f"https://api.telegram.org/bot{token}/{method}")[1]

    me = call("getMe")
    if not me.get("ok"):
        raise Refused("Telegram does not know this token")
    bot = me["result"]
    print(f"  Telegram: the bot @{bot['username']}")
    chat = alerts_chat(REPO.parent)
    member = call(f"getChatMember?chat_id={chat}&user_id={bot['id']}").get("result", {})
    if member.get("status") not in ("member", "administrator"):
        raise Owed("the bot is not in the group yet: add it, then run this with --check")
    print(f"  Telegram: it is in the group {call(f'getChat?chat_id={chat}')['result']['title']}")


def jenkins(token):
    basic = {"Authorization": f"Basic {base64.b64encode(f'admin:{token}'.encode()).decode()}"}
    status, me, _ = fetch(f"{JENKINS}/whoAmI/api/json", basic)
    if status != 200 or not me.get("authenticated") or me.get("name") != "admin":
        raise Refused("Jenkins does not take this as a token of the account admin")
    print("  Jenkins: logged in as admin")
    account = fetch(f"{JENKINS}/user/admin/security/", basic, page=True)[1]
    cards = account.split('class="token-card ')[1:]
    mine = [c for c in cards if re.search(r'token-name">\s*secret[- ]rotator\s*<', c, re.I)]
    if len(mine) != 1:
        raise Refused(f"the account has {len(mine)} tokens named Secret Rotator, not one")
    if "This token does not expire" not in mine[0]:
        raise Refused("it expires: revoke it, and make it again with No Expiration")
    print("  Jenkins: its token Secret Rotator does not expire")


def youtrack_token(token, login):
    """The token's id in YouTrack's Hub, once Hub or YouTrack says it is that account's."""
    me = fetch(f"{YOUTRACK}/hub/api/rest/users/me?fields=login", bearer(token))[1]
    if me.get("login") != login:
        me = fetch(f"{YOUTRACK}/api/users/me?fields=login", bearer(token))[1]
    if me.get("login") != login:
        found = f"it is {me['login']}'s" if me.get("login") else "YouTrack does not know it"
        raise Refused(f"this is no token of {login}: {found}")
    try:
        known = base64.b64decode(token.split(".")[1] + "==").decode()  # perm-<login>.<id>.<secret>
    except (IndexError, binascii.Error, UnicodeDecodeError):
        raise Refused("it carries no id, as a permanent token of YouTrack does") from None
    print(f"  YouTrack: a token of {login}, {known}")
    return known


def youtrack(token):
    youtrack_token(token, "jeeves")
    tags = fetch(f"{YOUTRACK}/api/tags?fields=name&$top=500", bearer(token))[1]
    projects = fetch(f"{YOUTRACK}/api/admin/projects?fields=shortName&$top=500", bearer(token))[1]
    if not isinstance(projects, list) or "ANS" not in [p["shortName"] for p in projects]:
        raise Refused("it does not reach YouTrack's projects: the service YouTrack is missing")
    if not isinstance(tags, list) or "Rotator Standing Card" not in [t["name"] for t in tags]:
        raise Owed("Jeeves does not see the tag Rotator Standing Card: share it with Jeeves")
    print("  YouTrack: it sees the project ANS and the tag Rotator Standing Card")


def youtrack_admin(token):
    known = youtrack_token(token, OWNER)
    hub = f"{YOUTRACK}/hub/api/rest/users"
    for login in ("jeeves", OWNER):  # the rotator renews the tokens of other accounts with it too
        found = fetch(f"{hub}?query=login:{login}&fields=id,login", bearer(token))[1]
        ids = [u["id"] for u in found.get("users", []) if u["login"] == login]
        path = f"{hub}/{ids[0] if ids else login}/permanenttokens?fields=id,name&$top=100"
        listed = fetch(path, bearer(token))[1].get("permanenttokens")
        if listed is None:
            raise Refused(f"it may not list {login}'s tokens: YouTrack Administration is missing")
    name = next((t["name"] for t in listed if t["id"] == known), "a token Hub does not list")
    print(f"  YouTrack: it is {name}, and it may list the tokens of every account")


def github(token, path, body=None):
    """GitHub's status and answer. A body is always the empty {}, which GitHub refuses for what it
    lacks only once it has allowed the write, so nothing is ever written."""
    data, method = (None, None) if body is None else (b"{}", body)
    headers = {**bearer(token), "User-Agent": "rotator-token"}
    return fetch(f"{GITHUB}/{path}", headers, data, method)


def github_login(token):
    status, me, headers = github(token, "user")
    if status != 200 or me.get("login") != OWNER:
        raise Refused(f"GitHub does not take this as a token of {OWNER}")
    ends = headers.get("github-authentication-token-expiration") or "never"
    print(f"  GitHub: a token of {OWNER}, which ends: {ends}")


def github_settle(token, wrong, beyond=None):
    """Raises what the token's page still has to change. beyond is a private repository the token
    has no business in."""
    if beyond and github(token, f"repos/{OWNER}/{beyond}")[0] == 200:
        wrong.append(f"it reaches {beyond} too: select only the repositories it needs")
    if wrong:
        fix = "\n    correct it with Edit on the token's page, never Regenerate, then use --check"
        raise Owed("".join(f"\n    {line}" for line in wrong) + fix)


def github_webhooks(token):
    github_login(token)
    hooks = f"repos/{OWNER}/Fieldnotes/hooks"
    status = github(token, f"{hooks}/682399688/config")[0]
    wrong = []
    if status == 404:
        wrong.append("Fieldnotes is not among its repositories (not FieldnotesApp)")
    elif status != 200:
        wrong.append(f"the permission Webhooks is missing (HTTP {status})")
    elif github(token, f"{hooks}/1/config", "PATCH")[0] != 404:  # there is no hook 1
        wrong.append("Webhooks is read-only: make it read and write")
    else:
        print("  GitHub: it can read and change the hook on Fieldnotes")
    github_settle(token, wrong, "DnsmasqDeploy")


def github_deploy(token):
    """This one has every repository, so that a new Deploy repository needs no change to it."""
    github_login(token)
    repo = f"repos/{OWNER}/Fieldnotes"  # private, and on no list of Deploy repositories
    status = github(token, f"{repo}/git/blobs", "POST")[0]
    if status == 404:
        github_settle(token, ["it is limited to a list: give it access to All repositories"])
    wrong = []
    if status == 422:
        print("  GitHub: it is limited to no list: it can write to Fieldnotes too")
    else:
        wrong.append(f"Contents is not read and write (HTTP {status})")
    reads = {name: f"{repo}/{path}" for name, path in REPO_READS.items()} | ACCOUNT_READS
    more = [name for name, path in reads.items() if github(token, path)[0] != 403]
    if more:
        wrong.append(f"it has more permissions than Contents, take them off: {', '.join(more)}")
    else:
        print("  GitHub: it has none of the other permissions that GitHub shows")
    github_settle(token, wrong)


def github_ansible(token):
    github_login(token)
    status = github(token, f"repos/{OWNER}/Ansible/git/blobs", "POST")[0]
    wrong = []
    if status == 422:
        print("  GitHub: it can write to Ansible")
    elif status == 404:
        wrong.append("Ansible is not among its repositories")
    elif status == 403:
        wrong.append("Ansible: not among its repositories, or Contents is not read and write")
    else:
        wrong.append(f"Ansible: GitHub answers HTTP {status}")
    github_settle(token, wrong, "DnsmasqDeploy")


# By permission, a read that GitHub answers 403 without it, tried on 2026-12-31. It shows no
# permission that only writes, Workflows among them, nor that of a feature Fieldnotes has off:
# Code scanning alerts, Dependabot alerts, Environments, security advisories.
REPO_READS = {
    "Actions": "actions/runs", "Administration": "keys", "Agent secrets": "agents/secrets",
    "Agent variables": "agents/variables", "Attestations": f"attestations/sha256:{'0' * 64}",
    "Code quality": "code-quality/findings", "Codespaces": "codespaces",
    "Codespaces metadata": "codespaces/machines", "Codespaces secrets": "codespaces/secrets",
    "Commit statuses": "commits/main/statuses",
    "Copilot agent settings": "copilot/cloud-agent/configuration",
    "Dependabot secrets": "dependabot/secrets", "Deployments": "deployments", "Issues": "issues",
    "Pages": "pages", "Pull requests": "pulls",
    "Secret scanning alerts": "secret-scanning/alerts", "Secrets": "actions/secrets",
    "Variables": "actions/variables", "Webhooks": "hooks",
}
ACCOUNT_READS = {
    "Block another user": "user/blocks", "Codespaces user secrets": "user/codespaces/secrets",
    "Email addresses": "user/emails", "Followers": "user/followers", "GPG keys": "user/gpg_keys",
    "Git SSH keys": "user/keys", "Interaction limits": "user/interaction-limits",
    "Plan": f"users/{OWNER}/settings/billing/usage", "SSH signing keys": "user/ssh_signing_keys",
}
PAT = r"github_pat_\w{60,}"
PERM = r"perm[-:][\w+/=-]+\.[\w+/=-]+\.\w+"
TOKENS = {  # name: (leaf, the other keys written with it, the shape, what tries it)
    "telegram": ("rotator/telegram", {}, r"\d+:[\w-]{30,}", telegram),
    "jenkins": ("rotator/jenkins", {"user": "admin"}, r"[0-9a-f]{32,}", jenkins),
    "youtrack-jeeves": ("rotator/youtrack", {}, PERM, youtrack),
    "youtrack-admin": ("rotator/youtrack-token/credentials", {}, PERM, youtrack_admin),
    "github-webhooks": ("rotator/github", {}, PAT, github_webhooks),
    "github-deploy": ("rotator/terraform/credentials", {}, PAT, github_deploy),
    "github-ansible": ("rotator/ssh-key/credentials", {}, PAT, github_ansible),
}


def take(name, prefix, try_it):
    """Asks for one token, tries it and stores it."""
    leaf, extra, shape, attempt = TOKENS[name]
    leaf = prefix + leaf
    token = getpass.getpass(f"{name}: paste the token, then Enter (nothing shows): ").strip()
    if not re.fullmatch(shape, token):
        raise Refused("what was pasted does not look like this kind of token")
    owed = None
    if try_it:
        try:
            attempt(token)
        except Owed as e:
            owed = e
    print(f"  OpenBao: stored in kv/{leaf}, version {store(leaf, token, extra)}")
    if owed:
        raise owed


def check(name, prefix):
    leaf, _, _, attempt = TOKENS[name]
    known = metadata(prefix + leaf)
    if known is None:
        raise Refused(f"kv/{prefix + leaf} does not exist: this token is not stored yet")
    print(f"{name}: kv/{prefix + leaf}, version {known['current_version']}")
    attempt(read(prefix + leaf, "token"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("names", nargs="+", choices=[*TOKENS, "all"], metavar="name",
                        help=f"{', '.join(TOKENS)}, or with --check: all")
    parser.add_argument("--check", action="store_true", help="try the stored token, write nothing")
    parser.add_argument("--prefix", default="", help="test only: store below this path")
    parser.add_argument("--no-try", action="store_true", help="test only: do not ask the site")
    parser.add_argument("--logged-in", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if "all" in args.names and not args.check:
        parser.error("all goes with --check")
    if not args.logged_in:
        again = [sys.executable, __file__, "--logged-in", *sys.argv[1:]]
        os.execvp("bash", ["bash", "-c", LOGIN, str(REPO), *again])
    failed = False
    for name in TOKENS if "all" in args.names else args.names:
        try:
            if args.check:
                check(name, args.prefix)
            else:
                take(name, args.prefix, not args.no_try)
            print("  DONE" if not args.check else "  OK")
        except Owed as e:
            failed = True
            print(f"  NOT FINISHED: {e}")
        except Refused as e:
            failed = True
            print(f"  REFUSED: {e}" + ("" if args.check else "; nothing is stored"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
