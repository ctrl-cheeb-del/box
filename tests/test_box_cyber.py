import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin"


@unittest.skipUnless(shutil.which("zsh") and shutil.which("jq") and os.uname().sysname == "Darwin", "Mac only")
class CyberTest(unittest.TestCase):
    """Runs in a throwaway HOME with a stand-in `security`, so no real key, T3 or Claude is touched."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        fakes = self.home / "fakes"
        fakes.mkdir()
        (fakes / "security").write_text('#!/bin/sh\n[ -e "$HOME/has-key" ]\n')
        (fakes / "security").chmod(0o755)
        (self.home / "has-key").touch()
        claude = self.home / ".local/bin/claude"
        claude.parent.mkdir(parents=True)
        claude.write_text('#!/bin/sh\nenv | grep ^ANTHROPIC_ ; for a; do printf "%s\\n" "$a"; done\n')
        claude.chmod(0o755)
        self.t3 = self.home / ".t3/userdata/settings.json"
        self.t3.parent.mkdir(parents=True)
        self.before = {"favorites": [1], "providerInstances": {"claudeAgent": {"driver": "claudeAgent"}}}
        self.t3.write_text(json.dumps(self.before))
        self.env = {**os.environ, "HOME": str(self.home), "PATH": f"{fakes}:{os.environ['PATH']}",
                    "ANTHROPIC_AUTH_TOKEN": "proxy-token"}

    def run_bin(self, name, *args):
        return subprocess.run([str(BIN / name), *args], env=self.env, capture_output=True, text=True, timeout=30)

    def test_on_and_off_only_touch_the_cyber_entry(self):
        self.assertIn("ON", self.run_bin("box", "cyber", "on").stdout)
        entry = json.loads(self.t3.read_text())["providerInstances"].pop("claudeCyber")
        self.assertTrue(entry["enabled"])
        self.assertTrue(os.access(entry["config"]["binaryPath"], os.X_OK))
        self.assertIn("off", self.run_bin("box", "cyber", "off").stdout)
        after = json.loads(self.t3.read_text())
        self.assertFalse(after["providerInstances"].pop("claudeCyber")["enabled"])
        self.assertEqual(after, self.before)

    def test_off_without_ever_on_leaves_t3_alone(self):
        self.run_bin("box", "cyber", "off")
        self.assertEqual(json.loads(self.t3.read_text()), self.before)

    def test_broken_t3_settings_are_never_overwritten(self):
        self.t3.write_text("{broken")
        self.run_bin("box", "cyber", "on")
        self.assertEqual(self.t3.read_text(), "{broken")
        self.assertEqual(list(self.t3.parent.iterdir()), [self.t3])

    def test_on_needs_a_key(self):
        (self.home / "has-key").unlink()
        self.assertNotEqual(self.run_bin("box", "cyber", "on").returncode, 0)
        self.assertEqual(json.loads(self.t3.read_text()), self.before)

    def test_off_refuses_sessions_and_the_key(self):
        for name, args in (("box", ["cyber"]), ("claude-cyber", ["-p", "hi"])):
            result = self.run_bin(name, *args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cyber is off", result.stderr)

    def test_helper_gives_a_dead_key_when_off(self):
        # A failing helper would leave open sessions running on the key they already have.
        result = self.run_bin("claude-cyber", "--box-key")
        self.assertEqual((result.returncode, result.stdout), (0, "cyber-is-off\n"))

    def test_session_keeps_callers_settings_but_not_its_proxy(self):
        self.run_bin("box", "cyber", "on")
        mine = {"showThinkingSummaries": True, "apiKeyHelper": "proxy", "env": {"A": "1", "ANTHROPIC_BASE_URL": "http://proxy"}}
        out = self.run_bin("claude-cyber", "--settings", json.dumps(mine), "-p", "a b").stdout.splitlines()
        self.assertEqual(out[0], "--settings")
        self.assertEqual(out[2:], ["-p", "a b"])
        settings = json.loads(out[1])
        self.assertTrue(settings["showThinkingSummaries"])
        self.assertEqual(settings["env"]["A"], "1")
        self.assertEqual(settings["env"]["ANTHROPIC_BASE_URL"], "https://api.anthropic.com")
        self.assertIn("--box-key", settings["apiKeyHelper"])


if __name__ == "__main__":
    unittest.main()
