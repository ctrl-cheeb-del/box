import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dream"))
from lib import apply_edit, matches_decision, project_of, scrub, verify  # noqa: E402

ENV_VALUE = "Zq8-just-an-env-value-no-pattern"
SESSION = {
    "id": "abc12345", "machine": "jarvis", "project": "revnu2",
    "turns": [{"ts": "", "prev": "I'll always run the knowledge search first.",
               "user": "i said run the knowledge search first, again"}],
}
FILES = {"revnu2:AGENTS.md": "## Start\nRun `bun knowledge`.\n", "global:AGENTS.md": ""}


def proposal(quote, file="revnu2:AGENTS.md", old="Run `bun knowledge`.", new="Run `bun knowledge` before the first edit."):
    return {"title": "t", "pattern": "", "why": "", "file": file, "old_string": old, "new_string": new,
            "quotes": [{"text": quote}]}


class ScrubTest(unittest.TestCase):
    def test_secrets_never_reach_a_model(self):
        text = f"key is {ENV_VALUE}, sk-ant-{'x' * 30}, API_KEY_PROD=abc123xyz, password is hunter22. keep this"
        out = scrub(text, [ENV_VALUE])
        for secret in (ENV_VALUE, "sk-ant-", "abc123xyz", "hunter22"):
            self.assertNotIn(secret, out)
        self.assertIn("keep this", out)


class VerifyTest(unittest.TestCase):
    def test_quote_must_be_arts_own_words(self):
        self.assertIsNotNone(verify(proposal("run the knowledge search first, again"), [SESSION], FILES)[0])
        p, why = verify(proposal("I'll always run the knowledge search"), [SESSION], FILES)
        self.assertIsNone(p)
        self.assertIn("not something Art typed", why)

    def test_edit_must_apply_once(self):
        self.assertIsNone(verify(proposal("run the knowledge search first", old="missing"), [SESSION], FILES)[0])
        self.assertIsNone(verify(proposal("run the knowledge search first", file="revnu2:secrets.md"), [SESSION], FILES)[0])

    def test_empty_global_file_starts_from_nothing(self):
        p = proposal("run the knowledge search first", file="global:AGENTS.md", old="", new="- Search before you ask.")
        self.assertIsNotNone(verify(p, [SESSION], FILES)[0])
        self.assertEqual(apply_edit("", "", "- Search before you ask."), "- Search before you ask.\n")


class DenialTest(unittest.TestCase):
    def test_a_reworded_denial_does_not_come_back(self):
        denied = {"file": "revnu2:AGENTS.md", "old_string": "Run `bun knowledge`.",
                  "new_string": "Run `bun knowledge` before the first edit, every time.", "title": "x", "date": "d"}
        again = proposal("q", new="Run `bun knowledge` before your first edit every time.")
        self.assertIsNotNone(matches_decision(again, [denied]))
        other = proposal("q", new="Run `bun knowledge` and read the handbook page on deploys.")
        self.assertIsNone(matches_decision(other, [denied]))


class ProjectTest(unittest.TestCase):
    def test_project_from_cwd(self):
        self.assertEqual(project_of("/home/art/.t3/worktrees/revnu2/t3-0040cf5c"), "revnu2")
        self.assertEqual(project_of("/Users/art/Documents/projects/roxy/web"), "roxy")
        self.assertIsNone(project_of("/home/art"))


if __name__ == "__main__":
    unittest.main()
