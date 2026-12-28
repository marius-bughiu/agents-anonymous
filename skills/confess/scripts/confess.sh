#!/usr/bin/env bash
# Run only from the interactive /confess workflow. Preview is entirely local.
set -euo pipefail
umask 077
export LC_ALL=C
unset CDPATH GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
repo=marius-bughiu/agents-anonymous
action=$1
draft=$2
checker=$3
body=${draft%/*}/pr-body.txt
file=${draft##*/}
slug=${file%.md}
branch=confession/$slug

stop() { echo "$1" >&2; exit 1; }
local_files() {
    printf 'Local files: %s and %s\nTo delete the draft, remove both files.\n' "$draft" "$body"
}

case "$action" in
    preview) [[ $# == 3 ]] || exit 2 ;;
    publish)
        if [[ $# != 5 || ${5-} != yes ]]; then
            echo "Cancelled. Nothing shared."
            local_files
            exit 1
        fi ;;
    *) exit 2 ;;
esac

[[ $draft == /* && $draft != //* && $file =~ ^[a-z][a-z0-9]*(-[a-z0-9]+)*\.md$ ]] ||
    stop "Use an absolute local path and a kebab-case .md filename."
cd "${draft%/*}"
# Bind consent to the checked bytes, filename and review method.
preview_id() {
    local path
    for path in "$draft" "$body"; do
        [[ -f $path && ! -L $path && -s $path ]] || stop "Expected regular local files."
    done
    { printf '%s\n' "$checker"; shasum -a 256 "$draft" "$body"; } |
        shasum -a 256 | cut -d' ' -f1
}
id=$(preview_id)
unchanged() {
    [[ $(preview_id) == "$id" ]] || stop "Files changed. Review and preview again."
}

if [[ $checker != manual ]]; then
    # Both scripts must come from the same trusted checkout.
    structure=${checker%/*}/check_confession.py
    [[ $checker == /*/check_redaction.py && -f $checker && ! -L $checker &&
       -f $structure && ! -L $structure ]] || stop "Check both local checker paths."
    python3 -I -S "$checker" -- "$draft"
    python3 -I -S "$checker" -- "$body"
    python3 -I -S "$structure" --preview "$draft" "$body"
else
    echo "Manual review only. Complete the full redaction checklist before approval."
fi
# Read to EOF, preserving trailing newlines. Finding a NUL means binary input.
if IFS= read -r -d '' draft_text < "$draft" || IFS= read -r -d '' body_text < "$body"; then
    stop "Use text files without binary data."
fi
unchanged
heading=${draft_text%%$'\n'*}
title=${heading#\# }
[[ $heading == "# "* && $title == *[![:space:]]* ]] || stop "Expected a title on the first line."
[[ $draft_text == *$'\n'*[![:space:]]* ]] ||
    stop "Write the confession below the title."
[[ $body_text == *[![:space:]]* ]] || stop "Write a PR body with a one-line summary."

if [[ $action == preview ]]; then
    # Fence the exact text we show, including nested Markdown links and images.
    fence='```'
    for text in "$draft" "$body" "$draft_text" "$body_text"; do
        [[ $text != *$'\033'* ]] || stop "Remove terminal escape characters before preview."
        while [[ $text == *"$fence"* ]]; do fence+=$fence; done
    done
    printf '%s\n' "$fence"
    printf 'Public PR: %s (fork and branch %s)\n' "$repo" "$branch"
    echo "Your GitHub account and commit identity may be public. Redaction does not guarantee anonymity."
    printf 'File: confessions/%s\n' "$file"
    printf '%s' "$draft_text"
    printf '\nPR title: %s\nCommit title: %s\nPR body:\n' "$title" "$title"
    printf '%s\n' "$body_text"
    local_files
    printf '%s\n' "$fence"
    unchanged
    printf 'Preview ID: %s\n' "$id"
    echo 'Publish exactly this version? Reply yes to publish, or no to cancel.'
    exit 0
fi

[[ $4 == "$id" ]] || stop "Approval expired. Review and preview again."
export GH_HOST=github.com GH_PROMPT_DISABLED=1 GIT_TERMINAL_PROMPT=0
account=$(gh api user --jq .login) || stop "Check GitHub CLI authentication."
[[ -n $account ]] || stop "Missing GitHub account."
# Start from upstream, never from the unreviewed contents of an existing fork.
workspace=$(mktemp -d)
cd "$workspace"
unchanged
gh repo clone "$repo" repo
cd repo
target=confessions/$file
[[ -d confessions && ! -L confessions && ! -e $target && ! -L $target ]] ||
    stop "Destination unavailable. Check the slug and preview again."
git checkout -b "$branch"
unchanged
cp "$draft" "$target"
git add -- "$target"
git commit -m "$title"
# A hook or clean filter can change what actually goes into the commit.
[[ $(git diff-tree --no-commit-id --name-only -r HEAD) == "$target" ]] &&
    [[ $(git show -s --format=%B HEAD) == "$title" ]] &&
    git cat-file blob "HEAD:$target" | cmp -s - "$draft" ||
    stop "Commit differs from preview. Review and preview again."
# Give gh a private copy outside the clone so it cannot pick up a late edit.
cp "$body" "$workspace/pr-body.txt"
unchanged
gh repo fork --remote --remote-name submission
unchanged
git push -u submission "$branch"
unchanged
cmp -s "$workspace/pr-body.txt" "$body" || stop "Body changed. Review and preview again."
gh pr create --repo "$repo" --head "$account:$branch" --title "$title" --body-file "$workspace/pr-body.txt"
