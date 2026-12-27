"""Flag likely disclosures in one local draft. Never print input or paths."""

import argparse
import ipaddress
import re
import sys
from collections import Counter
from pathlib import Path


PATTERNS = {
    "key": re.compile(
        r"\b(?:sk-|sk_live_|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{12,}"
        r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
        r"|-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
        r"|\b(?i:bearer)\s+[\w./+=-]{16,}"
        # In names like SERVICE_API_KEY, the underscore is not a regex word boundary.
        r"|(?:\b|_)(?i:api[_-]?key|(?:api|access)[_-]?token|token|secret|password)"
        r"['\"]?\s*[:=]\s*['\"]?[\w./+=-]{12,}"
    ),
    "email": re.compile(r"(?<![\w.+%-])[\w.+%-]+@(?:[\w-]+\.)+[a-zA-Z]{2,}(?![a-zA-Z0-9])"),
    "home-path": re.compile(
        r"(?i)(?<![\w.-])(?:[/\\](?:users|home)[/\\][\w.-]+|/root/|~/)"
    ),
}
URL_HOST = re.compile(r"(?i)\bhttps?://(?:[^\s/@?#]*@)?(\[[\da-f:]+\]|[\w.-]+)")
IP_LITERAL = re.compile(
    r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b"
    r"|(?<![\w:])(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])"
)


def private_host(host):
    host = host.lower().strip("[]").rstrip(".")
    if not host or host == "example":
        return False
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return "." not in host or host.endswith((
            ".internal", ".local", ".lan", ".corp", ".localhost", ".private",
            ".home.arpa", ".intranet", ".localdomain",
        ))


def matches(text):
    for rule, pattern in PATTERNS.items():
        for _ in pattern.finditer(text):
            yield rule
    for host in URL_HOST.finditer(text):
        if private_host(host[1]):
            yield "private-url"
    for candidate in IP_LITERAL.finditer(text):
        if candidate[0] == "::":  # Common scope operator in code snippets.
            continue
        try:
            ipaddress.ip_address(candidate[0])
        except ValueError:
            continue
        yield "ip-address"


def scan(path):
    for rule in matches(path.name):
        yield "filename", rule
    with path.open(encoding="utf-8") as draft:
        for number, line in enumerate(draft, 1):
            if "\x00" in line:
                raise ValueError("binary input")
            for rule in matches(line):
                yield str(number), rule


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default diagnostics can repeat private arguments.
        super().error("invalid arguments (see --help)")


def main():
    parser = Parser(prog="check_redaction.py", description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--allow", action="append", default=[], metavar="LINE:RULE",
        help="ignore one reviewed false positive on this run",
    )
    parser.add_argument("file", help="one local UTF-8 draft")
    args = parser.parse_args()
    path = Path(args.file)
    try:
        if args.file.startswith(("//", "\\\\")) or path.is_symlink() or not path.is_file():
            parser.exit(2, "Expected a regular local file, excluding symlinks.\n")
        findings = Counter(scan(path))
    except (OSError, ValueError):
        parser.exit(2, "Cannot read draft as UTF-8 text.\n")

    for allowance in args.allow:
        line, _, rule = allowance.partition(":")
        if not line.isdecimal() or findings[line, rule] != 1:
            parser.exit(2, "Each --allow must identify exactly one line finding.\n")
        del findings[line, rule]

    for location, rule in findings:
        label = "filename" if location == "filename" else f"line {location}"
        print(f"{label}: {rule} [redacted]")
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(main())
