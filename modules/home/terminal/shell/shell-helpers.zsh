function __path_commands_dump_zsh() {
  zmodload -F zsh/parameter p:aliases p:galiases p:functions p:functions_source 2>/dev/null || true
  local k src body trimmed first_line nl=$'\n'
  for k in "${(@k)aliases}"; do
    printf 'alias\0%s\0alias\0%s\0' "$k" "${aliases[$k]}"
  done
  for k in "${(@k)galiases}"; do
    printf 'alias\0%s\0global\0%s\0' "$k" "${galiases[$k]}"
  done
  for k in "${(@k)functions}"; do
    src="${functions_source[$k]:-}"
    body="${functions[$k]}"
    trimmed="${body#"${body%%[![:space:]]*}"}"
    first_line="${trimmed%%"$nl"*}"
    printf 'function\0%s\0%s\0%s\0' "$k" "$src" "$first_line"
  done
}

function __path_commands_interactive() {
  path-commands --shell-state <(__path_commands_dump_zsh) "$@"
}
