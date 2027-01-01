"""secret-rotator-run: one plan run by hand in the tmux session `secret-rotator-run`, reattached
after a lost session, its output held until the operator closes it.

The stub `iac` stands in for the run: it asks, and on Enter ends with STUB_EXIT.

Run: python3 -m unittest discover -s support/iac-agent/tests
"""

import unittest

from tmux_session import TmuxSessionTest

SCRIPT = "secret-rotator-run"
LEAF = "iac/rotator-approle"
CALL = f"-c secret-rotator run {LEAF}"


class SecretRotatorRun(TmuxSessionTest):
    session = "secret-rotator-run"
    iac = (
        'printf "Start it? [y/N] "; read -r answer\n'
        'echo "answered $answer, and ended"; exit "$STUB_EXIT"\n'
    )

    def setUp(self):
        super().setUp()
        self.env["STUB_EXIT"] = "0"

    def asks(self, client) -> None:
        self.wait_for("the run's prompt", lambda: b"Start it? [y/N]" in client.output())

    def test_runs_the_leaf_in_a_session_of_its_own(self):
        self.asks(self.start(SCRIPT, LEAF))

        self.assertEqual(self.calls(), [CALL])
        self.assertEqual(self.sessions(), [self.session])

    def reattaches(self, leaf: str) -> None:
        client = self.start(SCRIPT, LEAF)
        self.asks(client)
        client.lose()
        self.wait_for("the client to go", lambda: not self.attached())

        again = self.start(SCRIPT, leaf)

        self.asks(again)
        self.assertEqual(self.calls(), [CALL])
        self.assertEqual(self.sessions(), [self.session])
        # The plan went on: the run that asked before the loss takes the answer after it.
        again.type(b"y\r")
        self.wait_for("the answer", lambda: "answered y, and ended" in self.screen())

    def test_reattaches_after_a_lost_session_without_a_second_run(self):
        self.reattaches(LEAF)

    def test_given_another_leaf_it_shows_the_run_that_is_there(self):
        self.reattaches("iac/proxmox")

    def holds(self, status: str) -> None:
        client = self.start(SCRIPT, LEAF, STUB_EXIT=status)
        self.asks(client)
        client.type(b"y\r")
        self.wait_for("the hold", lambda: "Enter closes the session." in self.screen())
        client.lose()

        again = self.start(SCRIPT, LEAF)

        self.wait_for("the output", lambda: b"Enter closes the session." in again.output())
        screen = self.screen()
        self.assertIn("answered y, and ended", screen)
        self.assertIn(f"secret-rotator run {LEAF} exited with status {status}.", screen)
        self.assertEqual(self.calls(), [CALL])

        again.type(b"\r")

        again.proc.wait(timeout=10)
        self.assertEqual(self.sessions(), [])

    def test_a_run_that_is_done_holds_its_output_until_enter(self):
        self.holds("0")

    def test_a_failed_run_holds_its_output_until_enter(self):
        self.holds("3")

    def two_sessions(self, first: list[str], second: list[str]) -> None:
        self.asks(self.start(*first))
        self.asks(self.start(*second))

        self.assertEqual(sorted(self.sessions()), ["secret-rotator", "secret-rotator-run"])
        self.assertEqual(sorted(self.calls()), [CALL, "-c secret-rotator ui"])

    def test_a_run_beside_an_open_ui(self):
        self.two_sessions(["secret-rotator-ui"], [SCRIPT, LEAF])

    def test_the_ui_beside_a_run(self):
        self.two_sessions([SCRIPT, LEAF], ["secret-rotator-ui"])

    def test_without_a_leaf_it_starts_nothing(self):
        # `secret-rotator run` without one is the nightly run.
        for args in ([], [""]):
            with self.subTest(args=args):
                client = self.start(SCRIPT, *args)

                self.assertEqual(client.proc.wait(timeout=10), 2)
                self.wait_for("the usage",
                              lambda: b"usage: secret-rotator-run <leaf>" in client.output())
                self.assertEqual(self.calls(), [])
                self.assertEqual(self.sessions(), [])


if __name__ == "__main__":
    unittest.main()
