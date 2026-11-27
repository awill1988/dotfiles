#!/usr/bin/env bash
set -euo pipefail

repo_root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$repo_root" ]; then
  echo "error: not inside a git work tree" >&2
  exit 1
fi

stage_all=false
amend=false
dry_run=false
skip_next=false
for arg in "$@"; do
  if [ "$skip_next" = true ]; then
    skip_next=false
    continue
  fi
  case "$arg" in
    --)
      break
      ;;
    -C | -c | -F | -m | -t | -u | --reuse-message | --reedit-message | --fixup | --squash | --file | --message | --template | --author | --date | --cleanup | --untracked-files | --pathspec-from-file)
      skip_next=true
      ;;
    --all)
      stage_all=true
      ;;
    --amend)
      amend=true
      ;;
    --dry-run)
      dry_run=true
      ;;
    -[a-zA-Z]*)
      case "$arg" in
        -C* | -c* | -F* | -m* | -t* | -u* | -S*) ;;
        *a*) stage_all=true ;;
      esac
      ;;
  esac
done

if [ "$amend" = true ]; then
  if ! git rev-parse --verify --quiet HEAD >/dev/null; then
    echo "error: no commit on HEAD to amend" >&2
    exit 1
  fi
  if git rev-parse --verify --quiet HEAD^ >/dev/null; then
    base_ref="HEAD^"
  else
    base_ref="$(git hash-object -t tree /dev/null)"
  fi
  if [ "$stage_all" = true ]; then
    diff_args=("$base_ref")
  else
    diff_args=(--cached "$base_ref")
  fi
  if git diff "${diff_args[@]}" --quiet; then
    echo "error: amended commit would have no changes" >&2
    exit 1
  fi
  recent_log="$(git log -n 5 --format='%s' HEAD^ 2>/dev/null || true)"
else
  diff_args=(--cached)
  if [ "$stage_all" = true ] && git rev-parse --verify --quiet HEAD >/dev/null; then
    diff_args=(HEAD)
  fi
  if git diff "${diff_args[@]}" --quiet; then
    echo "error: no staged changes to commit (stage files with 'git add' or pass '-a')" >&2
    exit 1
  fi
  recent_log="$(git log -n 5 --format='%s' 2>/dev/null || true)"
fi

diff_stat="$(git diff "${diff_args[@]}" --stat)"
diff_patch="$(
  (git diff "${diff_args[@]}" -- . \
    ':(exclude)*.lock' \
    ':(exclude)*lock.json' \
    ':(exclude)*lock.yaml' || true) | head -c 32768
)"
if [ -z "$diff_patch" ]; then
  diff_patch="$( (git diff "${diff_args[@]}" || true) | head -c 32768)"
fi

max_len=72
max_refinements=2

prompt="$(
  cat <<EOF
Generate a single-line git commit message for the diff below.
Rules:
- Use lowercase Conventional Commits format: <type>(optional-scope): <concise imperative summary>
- Allowed types: feat, fix, refactor, chore, docs, test, perf, build, ci, style
- Hard maximum: ${max_len} characters total (including type, scope, colon, and spaces); no trailing period
- Omit secondary clauses if needed to stay comfortably under ${max_len} characters
- Never include commit SHAs or any attribution/co-author trailers
- Do not call any tools or inspect files; use only the provided diff
- Output ONLY the raw commit message line with no markdown fences, quotes, or commentary

Recent commits:
${recent_log}

Diff stat:
${diff_stat}

Diff patch:
${diff_patch}
EOF
)"

if command -v profile-router >/dev/null 2>&1; then
  active_profile="$(cd "$repo_root" && profile-router --show-profile)"
else
  active_profile="${DEVELOPER_PROFILE:-personal}"
fi

invoke_agent() {
  local agent_prompt="$1"
  if [ "$active_profile" = "work" ]; then
    claude-secondary \
      --effort low \
      --tools "" \
      --strict-mcp-config \
      --disable-slash-commands \
      --no-session-persistence \
      -p "$agent_prompt" </dev/null
  else
    agy \
      --effort low \
      --disable-slash-commands \
      -p="$agent_prompt" </dev/null
  fi
}

sanitize_message() {
  printf '%s\n' "$1" | awk '
    /^[[:space:]]*```/ { next }
    tolower($0) ~ /^[[:space:]]*(co-authored-by|generated-by|assisted-by):/ { next }
    tolower($0) ~ /reviewed with / { next }
    {
      line = tolower($0)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      while ( \
        length(line) >= 2 && ( \
          (substr(line, 1, 1) == "`" && substr(line, length(line), 1) == "`") || \
          (substr(line, 1, 1) == "\"" && substr(line, length(line), 1) == "\"") || \
          (substr(line, 1, 1) == "\x27" && substr(line, length(line), 1) == "\x27") \
        ) \
      ) {
        line = substr(line, 2, length(line) - 2)
        gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      }
      gsub(/[[:space:]]+/, " ", line)
      sub(/[[:space:]]*\.+$/, "", line)
      if (length(line) == 0) {
        next
      }
      if (first == "") {
        first = line
      }
      if (line ~ /^(feat|fix|refactor|chore|docs|test|perf|build|ci|style)(\([a-z0-9._\/-]+\))?!?: .+/) {
        print line
        found = 1
        exit
      }
    }
    END {
      if (!found && first != "") {
        print first
      }
    }
  '
}

raw_msg="$(invoke_agent "$prompt")"
msg="$(sanitize_message "$raw_msg")"

if [ -z "$msg" ]; then
  echo "error: empty commit message returned" >&2
  exit 1
fi

attempt=0
while [ "${#msg}" -gt "$max_len" ] && [ "$attempt" -lt "$max_refinements" ]; do
  attempt=$((attempt + 1))
  msg_len="${#msg}"
  overflow=$((msg_len - max_len))
  refine_prompt="$(
    cat <<EOF
Shorten the git commit message below so the entire line is at most ${max_len} characters.
Current draft (${msg_len} characters, ${overflow} over limit):
${msg}

Rules:
- Preserve lowercase Conventional Commits format: <type>(optional-scope): <concise imperative summary>
- Allowed types: feat, fix, refactor, chore, docs, test, perf, build, ci, style
- Hard maximum: ${max_len} characters total (including type, scope, colon, and spaces); no trailing period
- Drop secondary clauses or tighten phrasing rather than truncating mid-word
- Never include commit SHAs or any attribution/co-author trailers
- Do not call any tools or inspect files
- Output ONLY the shortened commit message line with no markdown fences, quotes, or commentary

Diff stat for context:
${diff_stat}
EOF
  )"
  raw_msg="$(invoke_agent "$refine_prompt")"
  msg="$(sanitize_message "$raw_msg")"
  if [ -z "$msg" ]; then
    echo "error: empty commit message returned" >&2
    exit 1
  fi
done

if [ "${#msg}" -gt "$max_len" ]; then
  echo "error: commit message exceeds ${max_len} characters (${#msg}): $msg" >&2
  exit 1
fi

git commit -m "$msg" "$@"

if [ "$dry_run" = false ]; then
  git_dir="$(git rev-parse --git-dir)"
  new_sha="$(git rev-parse --verify HEAD)"
  state_file="$git_dir/aicommit-shas"
  tmp_file="${state_file}.tmp.$$"
  {
    if [ -f "$state_file" ]; then
      grep -Fxv "$new_sha" "$state_file" | tail -n 199 || true
    fi
    printf '%s\n' "$new_sha"
  } >"$tmp_file"
  mv "$tmp_file" "$state_file"
fi
