"""Exercise the local index command in a Git repository of synthetic stories."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "lesson_index.py"
HEADER = "slug,type,lesson\n"
ROW = "toy,Invented API,Look for the toy function.\n"


class LessonIndexTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = {"HOME": str(self.root), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        self.git("init", "--quiet")
        self.stories = self.root / "confessions"
        self.stories.mkdir()
        self.add_story("toy", "A toy")
        self.csv = self.root / "lessons.csv"
        self.csv.write_text(HEADER + ROW)
        self.index = self.root / "LESSONS.md"

    def git(self, *args):
        subprocess.check_call(["git", *args], cwd=self.root, env=self.env)

    def add_story(self, slug, title):
        path = self.stories / f"{slug}.md"
        path.write_text(f"# {title}\n\n> *I was so confident.*\n\n## What I wish I'd done\nBody only.\n")
        self.git("add", path)

    def command(self, *args, error=None):
        result = subprocess.run(
            [sys.executable, "-I", "-S", SCRIPT, *args], cwd=self.root, env=self.env,
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 1 if error else 0, result.stderr)
        if error:
            self.assertIn(error, result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_grouped_once_and_stable_across_row_order(self):
        self.add_story("_TEMPLATE", "Template")
        self.add_story("aaa", "Zebra")
        self.add_story("suite", "A test")
        (self.stories / "draft.md").write_text("# Draft")
        (self.stories / "toy.md").write_text("# Unstaged edit")
        other = 'aaa,Invented API,"Check the name, then import."\nsuite,Unrun test,Run it.\n'
        self.csv.write_text(HEADER + other + ROW)
        self.command()
        text = self.index.read_text()
        self.assertIn("[Invented API](#invented-api) · [Unrun test](#unrun-test)", text)
        self.assertEqual(text.count("## "), 2)
        self.assertEqual(text.count("](./confessions/"), 3)
        self.assertIn("## Invented API\n\n"
                      "- [A toy](./confessions/toy.md) — Look for the toy function.\n"
                      "- [Zebra](./confessions/aaa.md) — Check the name, then import.", text)
        self.assertIn("## Unrun test\n\n- [A test](./confessions/suite.md) — Run it.", text)
        self.assertNotIn("Body only", text)
        self.csv.write_text(HEADER + ROW + other)
        self.command("--check")
        self.command()
        self.assertEqual(self.index.read_text(), text)

    def test_check_is_read_only_for_missing_or_stale_output(self):
        self.command("--check", error="LESSONS.md")
        self.assertFalse(self.index.exists())
        self.command()
        self.command("--check")
        before = self.index.read_bytes()
        self.add_story("toy", "New title")
        self.command("--check", error="stale")
        self.assertEqual(self.index.read_bytes(), before)
        self.command()
        self.assertIn("[New title]", self.index.read_text())
        self.csv.write_text(HEADER + ROW.replace("Look", "Search"))
        self.command("--check", error="stale")

    def test_invalid_metadata_does_not_replace_index(self):
        self.index.write_text("unchanged")
        for rows, fix in [
            ("", "toy"),
            ("toy,,Look again.", "Invented API"),
            ("toy,Guess,Look again.", "Invented API"),
            ("toy,Invented API,  ", "one-line lesson"),
            ('toy,Invented API,"Two\nlines"', "one-line lesson"),
            (ROW + ROW, "duplicate"),
            (ROW + "absent,Unrun test,Run it.", "no matching confession"),
            (ROW.strip() + ",extra", "slug,type,lesson"),
        ]:
            with self.subTest(rows=rows):
                self.csv.write_text(HEADER + rows)
                self.command(error=fix)
                self.assertEqual(self.index.read_text(), "unchanged")

    def test_missing_title_cannot_pull_text_from_body(self):
        (self.stories / "toy.md").write_text("> Opening\n\n# Later heading\n")
        self.git("add", "confessions/toy.md")
        self.command(error="# Title")
        self.assertFalse(self.index.exists())

    def test_markup_stays_plain_text(self):
        self.add_story("toy", "Toy](other) <b>")
        self.csv.write_text(HEADER + "toy,Invented API,![image](other)\n")
        self.command()
        text = self.index.read_text()
        self.assertIn(r"[Toy\](other) \<b\>](./confessions/toy.md)", text)
        self.assertIn(r"!\[image\](other)", text)

    def test_symlinks_are_refused(self):
        self.index.symlink_to(self.csv)
        self.command(error="regular file")
        self.assertEqual(self.csv.read_text(), HEADER + ROW)
        self.index.unlink()
        link = self.stories / "linked.md"
        link.symlink_to(self.csv)
        self.git("add", link)
        self.command(error="regular file")


if __name__ == "__main__":
    unittest.main()
