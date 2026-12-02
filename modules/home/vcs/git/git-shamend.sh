#!/usr/bin/env bash
set -euo pipefail

print_usage() {
  cat <<'EOF'
Usage: git shamend [options] [<revision>]
Amends staged changes onto the specified commit, or HEAD if omitted.
Re-runs git-aicommit when the target commit was created with aicommit;
otherwise preserves the existing commit message.

Options:
    -a, --all             Stage modified and deleted tracked files before amending.
    -h, --help            Print this help.
EOF
}

git_dir="$(git rev-parse --git-dir 2>/dev/null || true)"
if [ -z "$git_dir" ]; then
  echo "error: not inside a git work tree" >&2
  exit 1
fi

all_flag=""
target_rev=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    -h | --help)
      print_usage
      exit 0
      ;;
    -a | --all)
      all_flag="--all"
      ;;
    -*)
      echo "error: unknown option '$1'" >&2
      print_usage >&2
      exit 1
      ;;
    *)
      if [ -n "$target_rev" ]; then
        echo "error: unexpected parameter '$1'" >&2
        print_usage >&2
        exit 1
      fi
      target_rev="$1"
      ;;
  esac
  shift
done

head_sha="$(git rev-parse --verify --quiet HEAD 2>/dev/null || true)"
if [ -z "$head_sha" ]; then
  echo "error: no commit on HEAD to amend" >&2
  exit 1
fi

if [ -z "$target_rev" ]; then
  target_sha="$head_sha"
else
  target_sha="$(git rev-parse --verify --quiet "${target_rev}^{commit}" 2>/dev/null || true)"
  if [ -z "$target_sha" ]; then
    echo "error: unparsable revision '$target_rev'" >&2
    print_usage >&2
    exit 1
  fi
fi

state_file="$git_dir/aicommit-shas"
is_aicommit=false
if [ -f "$state_file" ] && grep -Fxq "$target_sha" "$state_file"; then
  is_aicommit=true
fi

if [ "$target_sha" = "$head_sha" ]; then
  if [ "$is_aicommit" = true ]; then
    exec git-aicommit --amend ${all_flag:+"$all_flag"}
  else
    exec git commit --amend --no-edit ${all_flag:+"$all_flag"}
  fi
fi

if ! git merge-base --is-ancestor "$target_sha" HEAD; then
  echo "error: $target_sha is not an ancestor of HEAD" >&2
  print_usage >&2
  exit 1
fi

if [ -z "$all_flag" ] && ! git diff-files --quiet --; then
  echo "warning: unstaged changes will be stashed during rebase" >&2
fi

git commit ${all_flag:+"$all_flag"} --fixup "$target_sha" >/dev/null

stashed=false
if ! git diff-index --quiet HEAD --; then
  git stash push --quiet
  stashed=true
fi

if git rev-parse --verify --quiet "${target_sha}^" >/dev/null; then
  rebase_args=("${target_sha}^")
else
  rebase_args=(--root)
fi

seq_editor=""
cleanup() {
  if [ -n "$seq_editor" ]; then
    rm -f "$seq_editor"
  fi
}
trap cleanup EXIT

rebase_ok=true
if [ "$is_aicommit" = true ]; then
  seq_editor="$(mktemp "${TMPDIR:-/tmp}/git-shamend-seq.XXXXXX")"
  printf '#!%s\n' "$BASH" >"$seq_editor"
  cat >>"$seq_editor" <<'EOF'
set -eu
todo="$1"
awk '
  !inserted && NR > 1 && $1 !~ /^(fixup|f|squash|s)$/ && $0 !~ /^[[:space:]]*(#|$)/ {
    print "exec git-aicommit --amend"
    inserted = 1
  }
  { print }
  END {
    if (!inserted) {
      print "exec git-aicommit --amend"
    }
  }
' "$todo" > "${todo}.tmp"
mv "${todo}.tmp" "$todo"
EOF
  chmod +x "$seq_editor"
  GIT_SEQUENCE_EDITOR="$seq_editor" GIT_EDITOR=true git rebase -i --autosquash --quiet "${rebase_args[@]}" || rebase_ok=false
else
  GIT_SEQUENCE_EDITOR=true GIT_EDITOR=true git rebase -i --autosquash --quiet "${rebase_args[@]}" || rebase_ok=false
fi

if [ "$rebase_ok" = false ]; then
  git rebase --abort 2>/dev/null || true
  git reset --soft HEAD^
  if [ "$stashed" = true ]; then
    git stash pop --quiet
  fi
  echo "error: failed to shamend $target_sha; restored staged changes" >&2
  exit 1
fi

if [ "$stashed" = true ]; then
  git stash pop --quiet
fi
