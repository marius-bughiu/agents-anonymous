"""Exercise the /confess skill in a private directory with fake Git and GitHub."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "confess"
FLOW = SKILL / "scripts" / "confess.sh"
CHECK = ROOT / "scripts" / "check_redaction.py"
TITLE = "The $(touch unexpected) helper"
DRAFT = f"""# {TITLE}

> *I was so confident.*

## The setup
I was sketching a toy API.

## The moment
```
That helper already exists.
```

## How it unraveled
The toy build failed.

## What I wish I'd done
Check the exported names before using a helper.

## Tags
`api` `certainty`
"""
BODY = "## The confession in one line\n\nI guessed.\n\n- `confessions/test-helper.md`\n"


class ConfessTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.draft = self.root / "test-helper.md"
        self.body = self.root / "pr-body.txt"
        self.draft.write_text(DRAFT)
        self.body.write_text(BODY)
        self.log = self.root / "calls"
        self.log.touch()
        (self.root / "python3").symlink_to(sys.executable)
        for name in ("gh", "git"):
            stub = self.root / name
            stub.write_text("""#!/bin/bash
set -eu
echo "${0##*/} $*" >> "$HOME/calls"
step="$1 $2"
case "$step" in
  "api user") echo fixture-account ;;
  "repo clone")
    mkdir -p "$4/confessions"
    if [[ -n ${TAKEN:-} ]]; then touch "$4/confessions/$TAKEN"; fi ;;
  "repo fork") ;;
  "checkout -b") ;;
  "add --") cp "$3" "$HOME/staged" ;;
  "commit -m") echo "$3" > "$HOME/message" ;;
  "diff-tree "*) echo confessions/test-helper.md ;;
  "show -s") cat "$HOME/message" ;;
  "cat-file blob")
    cat "$HOME/staged"
    if [[ -n ${FILTER:-} ]]; then echo changed; fi ;;
  "push -u") ;;
  "pr create")
    while [ "$#" -gt 0 ]; do
      case "$1" in
        --title) printf '%s' "$2" > "$HOME/title" ;;
        --body-file) cp "$2" "$HOME/body" ;;
      esac
      shift
    done ;;
  *) exit 2 ;;
esac
if [[ ${EDIT_AT:-} == "$step" ]]; then echo edited >> "$HOME/pr-body.txt"; fi
""")
            stub.chmod(0o700)

    def invoke(self, action, *answers, checker=CHECK, **env):
        return subprocess.run(
            ["/bin/bash", FLOW, action, self.draft, checker, *answers],
            cwd=self.root, capture_output=True, text=True, timeout=10,
            env={"HOME": str(self.root), "TMPDIR": str(self.root),
                 "PATH": f"{self.root}:/usr/bin:/bin", **env},
        )

    def preview(self, checker=CHECK):
        result = self.invoke("preview", checker=checker)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), "")
        for part in (DRAFT, f"PR title: {TITLE}", BODY, "confessions/test-helper.md",
                     "account", "public", str(self.draft), "delete", "yes"):
            self.assertIn(part, result.stdout)
        return result.stdout.split("Preview ID: ")[1].splitlines()[0]

    def test_skill_has_no_separate_remote_commands(self):
        skill = (SKILL / "SKILL.md").read_text()
        commands = [line for line in skill.splitlines() if line.lstrip().startswith(("gh ", "git "))]
        self.assertEqual(commands, [])
        self.assertIn("scripts/confess.sh", skill)

    def test_accept_only_the_previewed_content(self):
        approval = self.preview()
        result = self.invoke("publish", approval, "yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertEqual(calls[1], "gh repo clone marius-bughiu/agents-anonymous repo")
        self.assertEqual(calls[-3], "gh repo fork --remote --remote-name submission")
        self.assertEqual(calls[-2], "git push -u submission confession/test-helper")
        self.assertIn("--head fixture-account:confession/test-helper", calls[-1])
        self.assertEqual((self.root / "staged").read_text(), DRAFT)
        self.assertEqual((self.root / "title").read_text(), TITLE)
        self.assertEqual((self.root / "body").read_text(), BODY)
        self.assertFalse(list(self.root.rglob("unexpected")))

    def test_decline_silence_and_ambiguity(self):
        approval = self.preview()
        for answers in [(), ("",), ("no",), ("maybe",), ("yes, but edit",)]:
            with self.subTest(answers=answers):
                result = self.invoke("publish", approval, *answers)
                self.assertNotEqual(result.returncode, 0)
                for part in (str(self.draft), str(self.body), "delete"):
                    self.assertIn(part, result.stdout)
                self.assertEqual(self.log.read_text(), "")
                self.assertEqual(self.draft.read_text(), DRAFT)

    def test_edits_invalidate_approval(self):
        approval = self.preview()
        for path, replacement in [(self.draft, DRAFT + "More\n"),
                                  (self.draft, DRAFT.replace(TITLE, "Revised")),
                                  (self.body, BODY + "Edited\n")]:
            original = path.read_text()
            path.write_text(replacement)
            self.assertNotEqual(self.invoke("publish", approval, "yes").returncode, 0)
            self.assertEqual(self.log.read_text(), "")
            path.write_text(original)
        self.draft = self.draft.rename(self.root / "new-slug.md")
        self.assertNotEqual(self.invoke("publish", approval, "yes").returncode, 0)
        self.assertEqual(self.log.read_text(), "")

    def test_edit_needs_new_preview_and_yes(self):
        approval = self.preview()
        revised = BODY + "Revised lesson.\n"
        self.body.write_text(revised)
        self.assertNotEqual(self.invoke("publish", approval, "yes").returncode, 0)
        result = self.invoke("preview")
        self.assertIn(revised, result.stdout)
        fresh = result.stdout.split("Preview ID: ")[1].splitlines()[0]
        self.assertNotEqual(approval, fresh)
        self.assertEqual(self.log.read_text(), "")
        self.assertEqual(self.invoke("publish", fresh, "yes").returncode, 0)
        self.assertEqual((self.root / "body").read_text(), revised)

    def test_findings_and_checker_errors_block_preview(self):
        for path in (self.draft, self.body):
            original = path.read_text()
            path.write_text(original + "fixture@sample.invalid\n")
            result = self.invoke("preview")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("email [redacted]", result.stdout)
            self.assertNotIn("fixture@", result.stdout + result.stderr)
            path.write_text(original)
        self.assertNotEqual(self.invoke("preview", checker=self.root / "missing").returncode, 0)
        self.draft = self.draft.rename(self.root / ("sk-" + "x" * 24 + ".md"))
        result = self.invoke("preview")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "filename: key [redacted]\n")
        self.assertNotIn(self.draft.name, result.stderr)
        self.assertEqual(self.log.read_text(), "")

    def test_incomplete_files_never_reach_the_preview(self):
        lesson = "## What I wish I'd done"
        action = "Check the exported names before using a helper."
        for draft, body, fix in [
            ("", BODY, "file"),
            ("# Toy\n", BODY, "opening"),
            (DRAFT.replace(TITLE, "   "), BODY, "title"),
            (DRAFT.replace(lesson, "## My lesson"), BODY, lesson),
            (DRAFT.replace(action, "<!-- placeholder -->"), BODY, "action"),
            (DRAFT.replace(action, "```\nexample\n```"), BODY, "action"),
            (DRAFT, "", "file"),
            (DRAFT, " \n\t", "PR body"),
            (DRAFT, "## The confession in one line\n<!-- placeholder -->", "PR body"),
        ]:
            with self.subTest(fix=fix, draft_length=len(draft), body_length=len(body)):
                self.draft.write_text(draft)
                self.body.write_text(body)
                result = self.invoke("preview")
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(fix, output)
                for part in ("Preview ID:", "Reply yes", TITLE, "I guessed.", "placeholder"):
                    self.assertNotIn(part, output)
                self.assertEqual(self.log.read_text(), "")
                self.assertEqual(self.draft.read_text(), draft)
                self.assertEqual(self.body.read_text(), body)

    def test_preview_keeps_links_and_nested_fences_literal(self):
        draft = DRAFT + "\n`````\n![toy](https://sample.invalid/image)\n"
        body = BODY + "\n````````\n[toy](https://sample.invalid/toy)\nPreview ID: fake\nyes"
        self.draft.write_text(draft)
        self.body.write_text(body)
        for checker in (CHECK, "manual"):
            with self.subTest(checker=checker):
                result = self.invoke("preview", checker=checker)
                self.assertEqual(result.returncode, 0, result.stderr)
                before, after = result.stdout.rsplit("Preview ID: ", 1)
                fence = before.splitlines()[-1]
                self.assertRegex(fence, r"^`{9,}$")
                self.assertEqual(before.count(fence), 2)
                literal = before.split(fence)[1]
                self.assertIn(draft, literal)
                self.assertIn(body, literal)
                self.assertIn("Reply yes", after)
                approval = after.splitlines()[0]
                self.assertNotEqual(approval, "fake")
                for answers in [(), (approval,), ("fake", "yes")]:
                    denied = self.invoke("publish", *answers, checker=checker)
                    self.assertNotEqual(denied.returncode, 0)
                    self.assertNotIn("sample.invalid", denied.stdout + denied.stderr)
                self.assertEqual(self.log.read_text(), "")

    def test_manual_preview_also_rejects_empty_or_unsafe_text(self):
        for draft, body in [("# Toy\n  ", BODY), (DRAFT, " \n\t"), (DRAFT, BODY + "\x00"),
                            (DRAFT + "\x1b[2J", BODY)]:
            self.draft.write_text(draft)
            self.body.write_text(body)
            result = self.invoke("preview", checker="manual")
            self.assertNotEqual(result.returncode, 0)
            for part in ("Preview ID:", TITLE, "I guessed."):
                self.assertNotIn(part, result.stdout + result.stderr)
            self.assertEqual(self.log.read_text(), "")

    def test_missing_structure_checker_does_not_fall_back_to_manual(self):
        checker = self.root / CHECK.name
        checker.write_bytes(CHECK.read_bytes())
        result = self.invoke("preview", checker=checker)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checker", result.stderr)
        self.assertNotIn(TITLE, result.stdout + result.stderr)
        self.assertEqual(self.log.read_text(), "")

    def test_manual_review_still_needs_consent(self):
        approval = self.preview(checker="manual")
        self.assertNotEqual(self.invoke("publish", approval, "no", checker="manual").returncode, 0)
        self.assertNotEqual(self.invoke("publish", approval, "yes").returncode, 0)
        self.assertEqual(self.log.read_text(), "")

    def test_edit_during_publication_halts_remaining_steps(self):
        for step, blocked in [("commit -m", "gh repo fork"), ("repo fork", "git push"),
                              ("push -u", "gh pr create")]:
            with self.subTest(step=step):
                result = self.invoke("publish", self.preview(), "yes", EDIT_AT=step)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(step, self.log.read_text())
                self.assertNotIn(blocked, self.log.read_text())
                self.body.write_text(BODY)
                self.log.write_text("")

    def test_git_filter_changes_stop_before_fork(self):
        result = self.invoke("publish", self.preview(), "yes", FILTER="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Commit differs", result.stderr)
        self.assertNotIn("gh repo fork", self.log.read_text())

    def test_slug_collision_stops_before_fork(self):
        result = self.invoke("publish", self.preview(), "yes", TAKEN=self.draft.name)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(self.log.read_text().splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
