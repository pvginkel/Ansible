"""rotator-token.py: a token typed at its prompt reaches OpenBao on stdin alone, and only a good one
does.

The prompt runs whole against a fake `bao` that keeps leaves in a file and logs every argv it is
given. The sites are answered in place of `fetch`, as they were seen to answer on 2026-12-30 and 31.

Run: python3 -m unittest discover -s scripts
"""

import base64
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent / "rotator-token.py"
spec = importlib.util.spec_from_file_location("rotator_token", SCRIPT)
rotator_token = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rotator_token)

JENKINS = "11" + "0a" * 16
PAT = "github_pat_" + "A" * 70

FAKE_BAO = f"""#!{sys.executable}
import json, os, sys
args, store = sys.argv[1:], os.environ["FAKE_STORE"]
leaves = json.load(open(store))
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
plain = [a for a in args[1:] if not a.startswith("-")]
if plain[:2] == ["metadata", "get"]:
    versions = leaves.get(plain[2]) or sys.exit("No value found at kv/metadata/" + plain[2])
    live = {{"destroyed": False, "deletion_time": ""}}
    seen = {{str(i + 1): live for i in range(len(versions))}}
    print(json.dumps({{"data": {{"current_version": len(versions), "versions": seen}}}}))
elif plain[0] in ("put", "patch"):
    held = leaves.setdefault(plain[1], [])
    if (plain[0] == "patch") != bool(held):
        sys.exit("fake bao: a patch of no leaf, or a put over one")
    new = dict(held[-1]) if held else {{}}
    for key, value in (pair.split("=", 1) for pair in plain[2:]):
        new[key] = sys.stdin.read() if value == "-" else value
    held.append(new)
    json.dump(leaves, open(store, "w"))
    print(json.dumps({{"data": {{"version": len(held)}}}}))
"""


class Prompt(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        for name, body in (("bao", FAKE_BAO), ("cexec", '#!/bin/sh\nshift\nexec "$@"\n')):
            (self.root / name).write_text(body)
            (self.root / name).chmod(0o755)
        self.store = self.root / "store"
        self.log = self.root / "log"
        self.leaves({})

    def leaves(self, held):
        self.store.write_text(json.dumps(held))
        self.log.write_text("")

    def run_with(self, value, name):
        env = {**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}",
               "FAKE_STORE": str(self.store), "FAKE_LOG": str(self.log)}
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--logged-in", "--no-try", name], input=value + "\n",
            env=env, capture_output=True, text=True, timeout=60, start_new_session=True,
        )

    def test_a_new_leaf_is_put_with_its_other_keys(self):
        got = self.run_with(f"  {JENKINS}\r", "jenkins")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(json.loads(self.store.read_text()),
                         {"rotator/jenkins": [{"user": "admin", "token": JENKINS}]})
        self.assertIn("kv/rotator/jenkins, version 1", got.stdout)
        self.assertNotIn(JENKINS, self.log.read_text() + got.stdout + got.stderr)

    def test_a_leaf_that_exists_keeps_its_other_keys(self):
        self.leaves({"rotator/github": [{"other": "kept", "token": "old"}]})
        got = self.run_with(PAT, "github-webhooks")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(json.loads(self.store.read_text())["rotator/github"][-1],
                         {"other": "kept", "token": PAT})

    def test_another_kind_of_token_is_not_stored(self):
        got = self.run_with(JENKINS, "github-deploy")
        self.assertEqual(got.returncode, 1)
        self.assertIn("REFUSED: ", got.stdout)
        self.assertEqual(json.loads(self.store.read_text()), {})
        self.assertNotIn(JENKINS, got.stdout + got.stderr)


class Sites(unittest.TestCase):
    def attempt(self, name, answer):
        perm = "perm-amVldmVz." + base64.b64encode(b"46-9").decode() + ".x"
        with mock.patch.object(rotator_token, "fetch", answer):
            with contextlib.redirect_stdout(io.StringIO()) as shown:
                rotator_token.TOKENS[name][3](perm if name.startswith("youtrack") else PAT)
        return shown.getvalue()

    def github(self, blobs=422, others=403, has=()):
        """blobs answers the empty write, has names the paths it may read, others is the rest."""
        def answer(url, headers=None, data=None, method=None, page=False):
            if url.endswith("/user"):
                return 200, {"login": "pvginkel"}, {}
            if url.endswith("/git/blobs"):
                self.assertEqual((data, method), (b"{}", "POST"))
                return blobs, {}, {}
            self.assertIsNone(data)
            return 200 if url.endswith(tuple(has)) else others, {}, {}
        return answer

    def test_the_deploy_token_has_every_repository_and_contents_alone(self):
        shown = self.attempt("github-deploy", self.github(has=["repos/pvginkel/Fieldnotes"]))
        self.assertIn("it is limited to no list", shown)
        self.assertIn("none of the other permissions", shown)

    def test_a_deploy_token_limited_to_a_list_is_told(self):
        with self.assertRaisesRegex(rotator_token.Owed, "limited to a list.*All repo") as raised:
            self.attempt("github-deploy", self.github(blobs=404, others=404))
        self.assertNotIn("permissions", str(raised.exception))

    def test_a_deploy_token_that_only_reads_is_told(self):
        with self.assertRaisesRegex(rotator_token.Owed, "Contents is not read and write"):
            self.attempt("github-deploy", self.github(blobs=403))

    def test_a_deploy_token_with_another_permission_is_told(self):
        has = ["Fieldnotes/hooks", "user/emails"]
        with self.assertRaisesRegex(rotator_token.Owed, "off: Webhooks, Email addresses\n"):
            self.attempt("github-deploy", self.github(has=has))

    def test_a_token_that_reaches_too_much_is_told(self):
        with self.assertRaisesRegex(rotator_token.Owed, "it reaches DnsmasqDeploy too"):
            self.attempt("github-ansible", self.github(others=200))

    def test_the_ansible_token_writes_to_ansible(self):
        self.assertIn("it can write to Ansible", self.attempt("github-ansible", self.github()))
        with self.assertRaisesRegex(rotator_token.Owed, "Ansible: not among its repositories"):
            self.attempt("github-ansible", self.github(blobs=403))

    def jenkins(self, *names, ends="This token does not expire"):
        def answer(url, headers=None, data=None, method=None, page=False):
            cards = [f'<div class="token-card "><span class="token-name"> {n} </span>{ends}</div>'
                     for n in names]
            return 200, "".join(cards) if page else {"authenticated": True, "name": "admin"}, {}
        return answer

    def test_the_jenkins_token_is_found_by_either_spelling_of_its_name(self):
        for name in ("secret-rotator", "Secret Rotator"):
            self.assertIn("does not expire", self.attempt("jenkins", self.jenkins("wrkdev", name)))

    def test_a_jenkins_token_that_is_missing_or_expires_is_refused(self):
        with self.assertRaisesRegex(rotator_token.Refused, "has 0 tokens"):
            self.attempt("jenkins", self.jenkins("wrkdev", "rotator/jenkins#token"))
        with self.assertRaisesRegex(rotator_token.Refused, "it expires"):
            self.attempt("jenkins", self.jenkins("Secret Rotator", ends="Expires on Jan 30"))

    def test_the_webhook_token_needs_write(self):
        def answer(url, headers=None, data=None, method=None, page=False):
            if url.endswith("/user"):
                return 200, {"login": "pvginkel"}, {}
            return (200 if "682399688" in url else 403 if method == "PATCH" else 404), {}, {}
        with self.assertRaisesRegex(rotator_token.Owed, "read-only"):
            self.attempt("github-webhooks", answer)

    def telegram(self, chat='chat_id: -100042', status="member", receiver="telegram-direct"):
        """What the check of the bot's token shows, with Alertmanager's settings in a checkout beside
        this one; without a chat there is none."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        if chat is not None:
            settings = Path(root.name) / rotator_token.ALERTS
            settings.parent.mkdir(parents=True)
            settings.write_text(
                "alertmanager:\n  config:\n    receivers:\n      - name: other\n"
                f"      - name: {receiver}\n        telegram_configs:\n          - {chat}\n"
            )
        seen = []

        def answer(url, headers=None, data=None, method=None, page=False):
            seen.append(url.rpartition("/")[2])
            result = {"getMe": {"username": "a_bot", "id": 7},
                      "getChat?chat_id=-100042": {"title": "Alerts"}}
            return 200, {"ok": True, "result": result.get(seen[-1], {"status": status})}, {}

        with mock.patch.object(rotator_token, "REPO", Path(root.name) / "Ansible"):
            shown = self.attempt("telegram", answer)
        self.assertEqual(seen, ["getMe", "getChatMember?chat_id=-100042&user_id=7",
                                "getChat?chat_id=-100042"])
        return shown

    def test_the_bot_is_looked_for_in_the_group_alertmanager_posts_in(self):
        shown = self.telegram()
        self.assertIn("it is in the group Alerts", shown)
        self.assertNotIn("100042", shown)

    def test_a_bot_outside_the_group_is_told(self):
        with self.assertRaisesRegex(rotator_token.Owed, "not in the group yet"):
            self.telegram(status="left")

    def test_without_alertmanagers_settings_beside_it_the_token_is_refused(self):
        with self.assertRaisesRegex(rotator_token.Refused, "there is no .*values.yaml: clone"):
            self.telegram(chat=None)

    def test_settings_without_the_chat_id_are_told(self):
        older = "chat_id_file: /etc/secrets/telegram/chat_id"
        for lacks in ({"chat": older}, {"receiver": "another"}):
            with self.assertRaisesRegex(rotator_token.Refused, "no chat_id: pull"):
                self.telegram(**lacks)

    def test_settings_that_are_no_yaml_are_not_quoted(self):
        with self.assertRaisesRegex(rotator_token.Refused, "values.yaml is no YAML$") as raised:
            self.telegram(chat='chat_id: "-100042')
        self.assertNotIn("100042", str(raised.exception))

    def test_a_token_of_another_account_is_refused(self):
        def answer(url, headers=None, data=None, method=None, page=False):
            return 200, {"login": "pvginkel"}, {}
        with self.assertRaisesRegex(rotator_token.Refused, "it is pvginkel's"):
            self.attempt("youtrack-jeeves", answer)


if __name__ == "__main__":
    unittest.main()
