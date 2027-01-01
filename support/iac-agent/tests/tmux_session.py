"""What the tests of srviac's two tmux scripts, `secret-rotator-ui` and `secret-rotator-run`, share.

Each test runs the script under a pseudo-terminal, as `ssh -t` does, against the real tmux on a
server of its own (TMUX_TMPDIR, HOME and so the config are scratch directories). Stub `sudo` and
`iac` come first on PATH: `iac` records its arguments and then stands in for the rotator.
"""

import fcntl
import os
import pty
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin"


class Client:
    """A tmux client on a pseudo-terminal, its output drained so it never blocks on a full one."""

    def __init__(self, command: list[str], env: dict[str, str]):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        self.proc = subprocess.Popen(
            command,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
            start_new_session=True,
        )
        os.close(slave)
        self.master = master
        self.chunks: list[bytes] = []
        self.reader = threading.Thread(target=self.drain, daemon=True)
        self.reader.start()

    def drain(self) -> None:
        while True:
            try:
                chunk = os.read(self.master, 4096)
            except OSError:
                return
            if not chunk:
                return
            self.chunks.append(chunk)

    def output(self) -> bytes:
        return b"".join(self.chunks)

    def type(self, keys: bytes) -> None:
        os.write(self.master, keys)

    def lose(self) -> None:
        """What a dropped SSH connection does to the client: a hangup."""
        self.proc.send_signal(signal.SIGHUP)
        self.proc.wait(timeout=10)
        self.close()

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)
        self.reader.join(timeout=10)
        os.close(self.master)


class TmuxSessionTest(unittest.TestCase):
    session: str  # the tmux session of the script under test
    iac: str  # what the stub `iac` does once it has recorded its arguments

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        stubs = self.root / "stubs"
        stubs.mkdir()
        self.log = self.root / "iac.log"
        for name, body in {
            "sudo": 'exec "$@"\n',
            "iac": 'printf \'%s\\n\' "$*" >>"$STUB_LOG"\n' + self.iac,
        }.items():
            (stubs / name).write_text("#!/bin/sh\n" + body)
            (stubs / name).chmod(0o755)
        self.home = self.root / "home"
        self.home.mkdir()
        sockets = self.root / "tmux"
        sockets.mkdir(mode=0o700)
        self.env = {
            "PATH": f"{stubs}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "SHELL": "/bin/sh",
            "TERM": "xterm-256color",
            "TMUX_TMPDIR": str(sockets),
            "STUB_LOG": str(self.log),
        }
        self.addCleanup(self.tmux, "kill-server")
        self.clients: list[Client] = []
        self.addCleanup(lambda: [c.close() for c in self.clients if c.proc.poll() is None])

    def tmux(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["tmux", *args], env=self.env, capture_output=True, text=True)

    def start(self, script: str, *args: str, **env: str) -> Client:
        client = Client(["bash", str(BIN / script), *args], {**self.env, **env})
        self.clients.append(client)
        return client

    def wait_for(self, what: str, condition) -> None:
        deadline = time.monotonic() + 10
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"timed out waiting for {what}")
            time.sleep(0.05)

    def attached(self) -> list[str]:
        return self.tmux("list-clients", "-t", self.session, "-F", "#{client_name}").stdout.split()

    def sessions(self) -> list[str]:
        return self.tmux("list-sessions", "-F", "#{session_name}").stdout.split()

    def screen(self) -> str:
        return self.tmux("capture-pane", "-p", "-t", self.session).stdout

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []
