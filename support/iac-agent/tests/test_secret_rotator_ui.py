"""secret-rotator-ui: one UI in the tmux session `secret-rotator`, reattached after a lost session.

The stub `iac` stands in for the UI, either running until the server is killed, with a copy on
Enter, or noting each key that reaches it, or printing a failure and exiting with STUB_EXIT.

Run: python3 -m unittest discover -s support/iac-agent/tests
"""

import base64
import time
import unittest

from tmux_session import TmuxSessionTest

SCRIPT = "secret-rotator-ui"
COPIED = "the new password"


class SecretRotatorUi(TmuxSessionTest):
    session = "secret-rotator"
    iac = (
        'if [ -n "$STUB_EXIT" ]; then echo "the ui failed"; exit "$STUB_EXIT"; fi\n'
        'if [ -n "$STUB_KEYS" ]; then\n'
        '    stty raw -echo; echo "the ui is up"\n'
        '    while dd bs=1 count=1 2>/dev/null >>"$STUB_KEYS"; do :; done\n'
        "fi\n"
        'echo "the ui is up"; read -r _\n'
        "printf '\\033]52;c;%s\\a' \"$STUB_COPY\"\n"
        "exec sleep 600\n"
    )

    def setUp(self):
        super().setUp()
        self.env["STUB_COPY"] = base64.b64encode(COPIED.encode()).decode()

    def test_creates_the_session_running_the_ui(self):
        self.start(SCRIPT)

        self.wait_for("the UI", lambda: self.calls() and self.attached())
        self.assertEqual(self.calls(), ["-c secret-rotator ui"])
        self.assertEqual(self.sessions(), [self.session])

    def test_reattaches_after_a_lost_session_without_a_second_ui(self):
        first = self.start(SCRIPT)
        self.wait_for("the UI", lambda: self.calls() and self.attached())
        first.lose()
        self.wait_for("the client to go", lambda: not self.attached())
        self.assertEqual(self.tmux("has-session", "-t", self.session).returncode, 0)

        self.start(SCRIPT)

        self.wait_for("the reattach", self.attached)
        self.assertEqual(self.calls(), ["-c secret-rotator ui"])
        self.assertEqual(self.sessions(), [self.session])
        self.assertEqual(
            len(self.tmux("list-panes", "-s", "-t", self.session).stdout.splitlines()), 1
        )

    def test_copy_reaches_the_terminal(self):
        client = self.start(SCRIPT)
        # tmux drops a copy while no attached client has drawn the pane yet, so the copy waits for
        # the UI to be on the client's screen, as the operator's key press does.
        self.wait_for("the UI on the screen", lambda: b"the ui is up" in client.output())
        self.tmux("send-keys", "-t", self.session, "Enter")

        payload = self.env["STUB_COPY"].encode()
        self.wait_for("the OSC 52 sequence", lambda: payload in client.output())
        self.assertEqual(self.tmux("show-options", "-s", "set-clipboard").stdout.strip(),
                         "set-clipboard on")

    def test_escape_reaches_the_ui_at_once(self):
        # srviac's tmux 3.4 waits 500 ms by default, 3.5 and later 10 ms: set for both.
        (self.home / ".tmux.conf").write_text("set-option -s escape-time 500\n")
        keys = self.root / "keys"
        client = self.start(SCRIPT, STUB_KEYS=str(keys))
        self.wait_for("the UI on the screen", lambda: b"the ui is up" in client.output())

        took = []
        for n in range(1, 6):
            typed = time.monotonic()
            client.type(b"\x1b")
            while keys.stat().st_size < n:
                self.assertLess(time.monotonic() - typed, 10, "the Escape never arrived")
                time.sleep(0.001)
            took.append(time.monotonic() - typed)

        self.assertEqual(keys.read_bytes(), b"\x1b" * 5)
        # The quickest of them: a busy machine makes one late, tmux's wait makes each late.
        self.assertLess(min(took), 0.25)

    def test_a_failed_ui_holds_its_output_until_enter(self):
        client = self.start(SCRIPT, STUB_EXIT="3")

        self.wait_for("the hold", lambda: b"Enter closes the session" in client.output())
        screen = self.screen()
        self.assertIn("the ui failed", screen)
        self.assertIn("secret-rotator ui exited with status 3.", screen)

        self.tmux("send-keys", "-t", self.session, "Enter")

        self.wait_for("the session to close",
                      lambda: self.tmux("has-session", "-t", self.session).returncode)
        client.proc.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
