"""Exercise the CLI using only invented strings and temporary files."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_redaction.py"
EMAIL = "fixture@sample.invalid"
KEY = "sk-" + "X" * 24


class RedactionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / EMAIL
        self.root.mkdir()
        self.file = self.root / "-private draft.md"

    def run_check(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-S", str(CHECK), *args],
            cwd=self.root, capture_output=True, text=True, timeout=5,
        )

    def test_seeded_findings(self):
        cases = {
            "key": [
                KEY, "ghp_" + "X" * 36, "AKIA" + "X" * 16,
                "xoxb-" + "0" * 16, "-----BEGIN PRIVATE KEY-----",
                'api_key = "synthetic-only-value"', 'API_TOKEN="synthetic-only"',
                'TOY_API_KEY="synthetic-only-value"',
                "toy_access_token: synthetic-only-value",
                '"client_secret": "synthetic-only-value"',
                "Authorization: Bearer " + "X" * 24,
            ],
            "email": [EMAIL, "sample+tag@sub.example.invalid", f"_{EMAIL}_"],
            "home-path": ["/Users/fixture", "/home/fixture/dev", r"C:\Users\fixture\dev", "~/dev"],
            "private-url": [
                "https://build.internal/jobs", "http://localhost:8000",
                "http://wiki/", "https://test.intranet/",
            ],
            "ip-address": ["192.0.2.12", "10.0.0.1:8080", "[2001:db8::1]", "::1"],
        }
        for rule, fixtures in cases.items():
            for i, fixture in enumerate(fixtures):
                with self.subTest(rule=rule, case=i):
                    self.file.write_text(f"# Draft\n\n`{fixture}`\n", encoding="utf-8")
                    result = self.run_check("--", self.file.name)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, f"line 3: {rule} [redacted]\n")
                    self.assertEqual(result.stderr, "")

    def test_clean(self):
        for line in [
            "The API key was removed.", "api_key = $API_KEY", "sk- and ghp_",
            "TOY_API_KEY=$TOY_API_KEY", "toy_access_token: [redacted]",
            '"client_secret": "<removed>"', 'mytoken="synthetic-only-value"',
            "the user", "@scope/package", "src/<module>/<file>.ts", "a home directory",
            "https://internal.example/", "https://docs.example.org/guide",
            "version 1.2.3", "999.0.0.1", "std::vector", "✓", "use :: for scope",
            "token=REDACTED", "https://example/", "https://docs.example.org/users/guide",
            "We use Bearer authentication.", "password: required", "secret: placeholder",
        ]:
            with self.subTest(line=line):
                self.file.write_text(line, encoding="utf-8")
                result = self.run_check("--", self.file.name)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_check_is_read_only_and_covers_overlapping_rules(self):
        content = b"first\r\nhttp://[fd00::1]/\r\n"
        self.file.write_bytes(content)
        result = self.run_check(self.file)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout, "line 2: private-url [redacted]\nline 2: ip-address [redacted]\n",
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.file.read_bytes(), content)

    def test_allow_is_local_to_one_finding(self):
        self.file.write_text(f"{EMAIL} {KEY}\n{EMAIL}", encoding="utf-8")
        result = self.run_check("--allow", "1:email", self.file)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "line 1: key [redacted]\nline 2: email [redacted]\n")
        self.assertEqual(result.stderr, "")
        self.file.write_text(EMAIL, encoding="utf-8")
        self.assertEqual(self.run_check("--allow", "1:email", self.file).returncode, 0)
        self.assertEqual(self.run_check(self.file).returncode, 1)

    def test_stale_or_ambiguous_allow_fails(self):
        for line in ["plain", f"{EMAIL} {EMAIL}"]:
            self.file.write_text(line, encoding="utf-8")
            self.assertEqual(self.run_check("--allow", "1:email", self.file).returncode, 2)

    def test_check_basename_but_never_print_it(self):
        draft = self.root / f"{EMAIL}.md"
        draft.write_text("plain", encoding="utf-8")
        result = self.run_check(draft)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "filename: email [redacted]\n")
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.run_check("--allow", "filename:email", draft).returncode, 2)

    def test_option_like_name_is_a_file_after_separator(self):
        draft = self.root / "--help"
        draft.write_text(EMAIL, encoding="utf-8")
        result = self.run_check("--", draft.name)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "line 1: email [redacted]\n")
        self.assertEqual(result.stderr, "")

    def test_errors_do_not_echo_input(self):
        self.file.write_text("plain", encoding="utf-8")
        binary = self.root / "binary.md"
        binary.write_bytes(b"synthetic-only\x00")
        invalid = self.root / "invalid.md"
        invalid.write_bytes(b"synthetic-only\xff")
        for args in [
            (), (binary,), (invalid,), (self.root,), (self.root / KEY,),
            ("--" + KEY, self.file), (self.file, EMAIL), ("--allow", KEY, self.file),
        ]:
            result = self.run_check(*args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr)
            for value in [KEY, EMAIL, self.file.name, "synthetic-only", "Traceback"]:
                self.assertNotIn(value, result.stderr)

    def test_refuse_symlink(self):
        self.file.write_text(EMAIL, encoding="utf-8")
        link = self.root / "link.md"
        link.symlink_to(self.file)
        result = self.run_check(link)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertNotIn(EMAIL, result.stderr)


if __name__ == "__main__":
    unittest.main()
