"""Check one local confession or the changed Git blobs in a pull request."""
import re
import subprocess
import sys
from pathlib import Path


OPENING = "> *I was so confident.*"
LESSON = "## What I wish I'd done"
FILENAME = re.compile(r"confessions/[a-z][a-z0-9]*(?:-[a-z0-9]+)*\.md")


def visible_lines(lines):
    """Ignore fenced examples and HTML comments, including the template hints."""
    fence = ""
    comment = False
    for number, line in enumerate(lines, 1):
        if fence:
            end = line.strip()
            if end.startswith(fence) and not end.strip(fence[0]):
                fence = ""
            continue
        if not comment:
            match = re.match(r" {0,3}(`{3,}|~{3,})", line)
            if match:
                fence = match[1]
                continue
        # Advance through the line without copying the remainder per comment.
        parts = []
        start = 0
        while start < len(line):
            marker = "-->" if comment else "<!--"
            end = line.find(marker, start)
            if not comment:
                parts.append(line[start:] if end < 0 else line[start:end])
            if end < 0:
                break
            start = end + len(marker)
            comment = not comment
        visible = "".join(parts)
        if visible.strip():
            yield number, visible


def problems(name, data):
    if not FILENAME.fullmatch(name):
        yield ("filename: use confessions/short-slug.md. Start with a lowercase letter. "
               "Use lowercase letters, digits and single hyphens between words.")
    if data is None:
        yield "Use a readable regular file directly under confessions/ (no symlinks)."
        return
    try:
        text = data.decode("utf-8")
        if "\0" in text:
            raise ValueError
    except ValueError:
        yield "Save the confession as UTF-8 text without binary data."
        return

    raw = text.replace("\r\n", "\n").split("\n")
    nonblank = ((i, line) for i, line in enumerate(raw, 1) if line.strip())
    number, first = next(nonblank, (1, ""))
    if first.startswith("# "):
        number, first = next(nonblank, (number + 1, ""))
    if first != OPENING:
        yield f"line {number}: put this exact opening after the title: {OPENING}"

    lines = visible_lines(raw)
    for number, line in lines:
        if line == LESSON:
            break
    else:
        yield f"Add the exact lesson heading on its own line: {LESSON}"
        return

    for _, line in lines:
        if re.match(r" {0,3}#{1,2}(?:\s|$)", line):
            break
        if not re.match(r" {0,3}#{3,6}(?:\s|$)", line):
            return
    yield f"line {number}: write an action under {LESSON} before the next section."


def local_draft(path):
    data = None
    try:
        if (path.parent == Path("confessions") and not path.parent.is_symlink()
                and not path.is_symlink() and path.is_file()):
            data = path.read_bytes()
    except OSError:
        pass
    yield path.as_posix(), data


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def changed_drafts(base, merge):
    # Raw, NUL-delimited records keep even newlines in filenames inert. Read
    # only regular blobs by object ID, without a checkout, filters or symlinks.
    records = git("diff-tree", "-r", "-z", "--raw", "--no-abbrev", "--no-renames",
                  "--diff-filter=AMT", base, merge, "--", "confessions").split(b"\0")
    for header, path in zip(records[::2], records[1::2]):
        _, mode, _, oid, _ = header.split()
        if path == b"confessions/_TEMPLATE.md":
            continue
        data = git("cat-file", "blob", oid) if mode in (b"100644", b"100755") else None
        yield path.decode("utf-8", "replace"), data


def main(args):
    if len(args) == 1:
        drafts = local_draft(Path(args[0]))
        prefix = ""
    elif (len(args) == 3 and args[0] == "--pr"
          and all(re.fullmatch("[0-9a-f]{40}", sha) for sha in args[1:])):
        drafts = changed_drafts(*args[1:])
        prefix = "::error::"
    else:
        sys.exit("Usage: python3 -I -S scripts/check_confession.py confessions/short-slug.md")

    failed = False
    try:
        for index, (name, data) in enumerate(drafts, 1):
            for problem in problems(name, data):
                # Only fixed messages and numbers may enter Actions annotations.
                print(f"{prefix}Confession {index}: {problem}")
                failed = True
    except (OSError, subprocess.CalledProcessError):
        sys.exit("Cannot read the PR. Fetch both the base and merge commits and retry.")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
