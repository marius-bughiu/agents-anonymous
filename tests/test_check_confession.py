"""Synthetic drafts only. Never read a user's transcript or working draft."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check_confession.py"
OPENING = "> *I was so confident.*"
LESSON = "## What I wish I'd done"
DRAFT = f"""# A toy counter

{OPENING}

## The setup
A counter starts at zero.

{LESSON}
Check the initial value before incrementing.

## Tags
`counter`
"""


class StructureTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = {"HOME": str(self.root), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        (self.root / "confessions").mkdir()
        self.draft = Path("confessions/toy-counter-2.md")

    def check(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-S", CHECK, *args],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=5,
        )

    def assert_problem(self, result, *fixes):
        self.assertEqual(result.returncode, 1, result.stderr)
        for fix in fixes:
            self.assertIn(fix, result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_valid_draft_is_unchanged(self):
        example = "  ```text\n<!--\n  ```\n"
        for text in [DRAFT, DRAFT.replace("\n", "\r\n"), DRAFT.split("\n", 1)[1],
                     DRAFT.replace(LESSON, LESSON + "\n" + "<!-- hint -->" * 10000),
                     DRAFT.replace(LESSON, example + LESSON)]:
            data = text.encode()
            (self.root / self.draft).write_bytes(data)
            result = self.check(self.draft)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((self.root / self.draft).read_bytes(), data)

    def test_filename(self):
        for name in ["Bad.md", "bad_slug.md", "two--words.md", "01-toy.md",
                     "toy.txt", "toy-.md", "_TEMPLATE.md", "nested/toy.md"]:
            with self.subTest(name=name):
                path = Path("confessions") / name
                (self.root / path).parent.mkdir(exist_ok=True)
                (self.root / path).write_text(DRAFT)
                self.assert_problem(self.check(path), "filename", "confessions/short-slug.md")

    def test_first_content_line_must_match_exactly(self):
        for replacement in ["", "I was so confident.", OPENING + " ", "Later\n" + OPENING,
                            "```\ncode first\n```\n" + OPENING, OPENING + "<!-- extra -->"]:
            with self.subTest(replacement=replacement):
                (self.root / self.draft).write_text(DRAFT.replace(OPENING, replacement))
                self.assert_problem(self.check(self.draft), "opening", OPENING)

    def test_lesson_must_be_a_real_section(self):
        for replacement in ["", "### What I wish I'd done", f"<!--\n{LESSON}\n-->",
                            f"```md\n{LESSON}\n```", f"~~~~\n~~~\n{LESSON}\n~~~~",
                            f"## Tags\n\n{LESSON}"]:
            with self.subTest(replacement=replacement):
                (self.root / self.draft).write_text(DRAFT.replace(LESSON, replacement))
                self.assert_problem(self.check(self.draft), LESSON, "heading")

    def test_empty_lesson_cannot_borrow_tags_or_template_hints(self):
        for body in ["", " \t", "<!--\nTry this.\n-->", "<!-- one --> <!-- two -->",
                     "```\nOnly an example\n```", "### Empty", "---", "- [ ]",
                     "[toy]: https://sample.invalid/toy"]:
            with self.subTest(body=body):
                (self.root / self.draft).write_text(
                    DRAFT.replace("Check the initial value before incrementing.", body)
                )
                self.assert_problem(self.check(self.draft), LESSON, "action")

    def test_preview_checks_the_private_file_as_its_public_destination(self):
        private = self.root / "toy-counter.md"
        body = self.root / "pr-body.txt"
        body.write_text("A synthetic summary.")
        private.write_text(DRAFT)
        self.assert_problem(self.check(private), "filename")
        valid = self.check("--preview", private, body)
        self.assertEqual((valid.returncode, valid.stdout, valid.stderr), (0, "", ""))
        private.write_text(DRAFT.replace(LESSON, "## A mislabeled lesson"))
        result = self.check("--preview", private, body)
        self.assert_problem(result, LESSON)
        self.assertNotIn("mislabeled", result.stdout + result.stderr)
        private.unlink()
        private.symlink_to(body)
        self.assert_problem(self.check("--preview", private, body), "regular file")

    def test_unfilled_template(self):
        template = ROOT / "confessions" / "_TEMPLATE.md"
        (self.root / self.draft).write_bytes(template.read_bytes())
        self.assert_problem(self.check(self.draft), LESSON, "action")

    def test_no_input_echo_or_execution(self):
        path = Path("confessions/$(touch unexpected)\n::warning::marker.md")
        (self.root / path).write_text("::error::marker\n$(touch unexpected)")
        result = self.check(path)
        self.assert_problem(result, "filename", OPENING, LESSON)
        self.assertNotIn("marker", result.stdout + result.stderr)
        self.assertFalse((self.root / "unexpected").exists())

    def test_invalid_input(self):
        path = self.root / self.draft
        for data in [b"\xff", b"\x00"]:
            path.write_bytes(data)
            self.assert_problem(self.check(self.draft), "UTF-8")
        path.unlink()
        self.assert_problem(self.check(self.draft), "regular file")
        target = self.root / "target"
        target.write_text(DRAFT)
        path.symlink_to(target)
        self.assert_problem(self.check(self.draft), "regular file")

    def test_pr_checks_only_changed_regular_blobs_using_the_same_rules(self):
        def git(*args):
            return subprocess.check_output(
                ["git", *args], cwd=self.root, env=self.env, text=True,
            ).strip()

        def snapshot():
            git("add", "-A")
            return git("write-tree")

        git("init", "--quiet")
        draft = self.root / self.draft
        ignored = draft.with_name("unchanged.md")
        ignored.write_text("unchanged")
        base = snapshot()
        draft.write_text(DRAFT)
        draft.with_name("_TEMPLATE.md").write_text("template")
        (self.root / "other.md").write_text("unrelated")
        valid = snapshot()
        self.assertEqual(self.check("--pr", base, valid).returncode, 0)

        draft.write_text(DRAFT.replace(OPENING, "wrong"))
        invalid = snapshot()
        local = self.check(self.draft)
        draft.write_text(DRAFT)
        result = self.check("--pr", valid, invalid)
        self.assert_problem(result, OPENING)
        self.assertEqual(result.stdout, "::error::" + local.stdout)

        ignored.unlink()
        draft.rename(draft.with_name("::error::marker\n$(touch unexpected).md"))
        draft.symlink_to("other.md")
        result = self.check("--pr", valid, snapshot())
        self.assert_problem(result, "filename", "regular file")
        self.assertEqual(result.stdout.count("::error::"), 2)
        self.assertNotIn("marker", result.stdout + result.stderr)
        self.assertFalse((self.root / "unexpected").exists())


if __name__ == "__main__":
    unittest.main()
