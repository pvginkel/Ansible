"""jenkins-agent-launch.sh: what the agent is started with, and what a host without a secret says.

Each test runs the script with a stub `curl` first on PATH and a stub Java in JAVA. Both record
their argv. CREDENTIALS_DIRECTORY and RUNTIME_DIRECTORY, which systemd sets for the unit, are
scratch directories.

Run: python3 -m unittest discover -s ansible/roles/jenkins_agent/tests
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "files" / "jenkins-agent-launch.sh"
SECRET = "0123456789abcdef" * 4
URL = "https://jenkins.example.org/"

STUBS = {
    "curl": 'printf \'%s\\n\' "$@" >"$STUB_LOG/curl"\nexit "$STUB_CURL_EXIT"\n',
    "java": 'printf \'%s\\n\' "$@" >"$STUB_LOG/java"\n',
}


class Launch(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        stubs, self.log, self.credentials, self.runtime = (
            root / name for name in ("stubs", "log", "credentials", "run")
        )
        for directory in (stubs, self.log, self.credentials, self.runtime):
            directory.mkdir()
        for name, body in STUBS.items():
            (stubs / name).write_text("#!/bin/sh\n" + body)
            (stubs / name).chmod(0o755)
        self.env = {
            "PATH": f"{stubs}:{os.environ['PATH']}",
            "JAVA": str(stubs / "java"),
            "CREDENTIALS_DIRECTORY": str(self.credentials),
            "RUNTIME_DIRECTORY": str(self.runtime),
            "STUB_LOG": str(self.log),
            "STUB_CURL_EXIT": "0",
        }

    def launch(self, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT), URL, "srvtest", "/var/lib/jenkins-agent"],
            env={**self.env, **env},
            capture_output=True,
            text=True,
        )

    def write_secret(self) -> Path:
        path = self.credentials / "agent_secret"
        path.write_text(SECRET + "\n")
        return path

    def assert_says_secret_is_missing(self, result: subprocess.CompletedProcess):
        self.assertEqual(result.returncode, 1)
        self.assertIn("/etc/jenkins-agent/secret is missing or empty", result.stderr)
        self.assertIn(f"{URL}computer/srvtest/", result.stderr)
        self.assertEqual(list(self.log.iterdir()), [])

    def test_agent_runs_the_controllers_jar_and_reads_the_secret_from_a_file(self):
        secret_file = self.write_secret()

        result = self.launch()

        self.assertEqual(result.returncode, 0, result.stderr)
        jar = str(self.runtime / "agent.jar")
        curl = (self.log / "curl").read_text().splitlines()
        self.assertEqual(curl[-3:], ["-o", jar, f"{URL}jnlpJars/agent.jar"])
        java = (self.log / "java").read_text().splitlines()
        self.assertEqual(
            java,
            ["-jar", jar, "-url", URL, "-name", "srvtest", "-workDir", "/var/lib/jenkins-agent"]
            + ["-webSocket", "-secret", f"@{secret_file}"],
        )
        self.assertNotIn(SECRET, "".join(curl + java) + result.stdout + result.stderr)

    def test_no_secret_file(self):
        self.assert_says_secret_is_missing(self.launch())

    def test_no_credentials_directory(self):
        del self.env["CREDENTIALS_DIRECTORY"]
        self.assert_says_secret_is_missing(self.launch())

    def test_empty_secret_file(self):
        (self.credentials / "agent_secret").touch()
        self.assert_says_secret_is_missing(self.launch())

    def test_agent_does_not_start_without_the_controllers_jar(self):
        self.write_secret()

        result = self.launch(STUB_CURL_EXIT="22")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.log / "java").exists())


if __name__ == "__main__":
    unittest.main()
