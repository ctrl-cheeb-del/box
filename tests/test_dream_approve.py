import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

DREAM = Path(__file__).resolve().parents[1] / "bin/dream"


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@unittest.skipUnless(shutil.which("git"), "needs git")
class ApproveTest(unittest.TestCase):
    """`dream approve` end to end against a throwaway repo, with gh faked."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.origin = root / "origin.git"
        git("init", "--quiet", "--bare", "-b", "main", str(self.origin), cwd=root)
        seed = root / "seed"
        git("clone", "--quiet", str(self.origin), str(seed), cwd=root)
        (seed / "AGENTS.md").write_text("# Rules\n\nRun the tests.\n")
        git("add", "AGENTS.md", cwd=seed)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", "seed", cwd=seed)
        git("push", "--quiet", "origin", "main", cwd=seed)
        self.projects = root / "projects"
        git("clone", "--quiet", str(self.origin), str(self.projects / "demo"), cwd=root)
        git("remote", "set-head", "origin", "main", cwd=self.projects / "demo")
        self.home = root / "state"
        night = self.home / "2026-12-11"
        night.mkdir(parents=True)
        (night / "proposals.json").write_text(json.dumps({"date": "2026-12-11", "proposals": [{
            "title": "Run the tests before saying done", "pattern": "", "why": "w", "score": 8, "judge": "j",
            "file": "demo:AGENTS.md", "old_string": "Run the tests.", "new_string": "Run the tests before you say done.",
            "quotes": [{"session": "s1", "machine": "jarvis", "text": "did you even run the tests"}],
        }]}))
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text("#!/bin/sh\necho https://github.com/x/demo/pull/1\n")
        (bin_dir / "gh").chmod(0o755)
        self.env = {**os.environ, "DREAM_HOME": str(self.home), "DREAM_PROJECTS": str(self.projects),
                    "PATH": f"{bin_dir}:{os.environ['PATH']}", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def dream(self, *args):
        return subprocess.run([str(DREAM), *args], env=self.env, capture_output=True, text=True)

    def test_approve_pushes_one_commit_per_edit_and_records_it(self):
        r = self.dream("approve", "1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pull/1", r.stdout)
        branch = "dream/2026-12-11-1"
        self.assertIn("before you say done", git("show", f"{branch}:AGENTS.md", cwd=self.origin))
        self.assertIn("did you even run the tests", git("log", "-1", "--format=%B", branch, cwd=self.origin))
        approved = [json.loads(line) for line in (self.home / "approved.jsonl").read_text().splitlines()]
        self.assertEqual(approved[0]["pr"], "https://github.com/x/demo/pull/1")
        self.assertEqual(list((self.home / "2026-12-11").glob("wt-*")), [])

    def test_deny_is_remembered_with_the_reason(self):
        r = self.dream("deny", "1", "--reason", "too obvious")
        self.assertEqual(r.returncode, 0, r.stderr)
        denied = json.loads((self.home / "denied.jsonl").read_text())
        self.assertEqual(denied["reason"], "too obvious")

    def test_stale_edit_is_refused_and_leaves_no_worktree(self):
        seed = self.projects / "demo"
        (seed / "AGENTS.md").write_text("# Rules\n\nSomething else now.\n")
        git("commit", "--quiet", "-am", "moved on", cwd=seed)
        git("push", "--quiet", "origin", "main", cwd=seed)
        r = self.dream("approve", "1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no longer applies", r.stderr)
        self.assertEqual(list((self.home / "2026-12-11").glob("wt-*")), [])


if __name__ == "__main__":
    unittest.main()
