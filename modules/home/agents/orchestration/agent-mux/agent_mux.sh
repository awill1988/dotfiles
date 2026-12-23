# shellcheck shell=bash
# Universal tmux + Neovim breakout harness for interactive coding agent CLIs.

DEFAULT_MODE="@DEFAULT_MODE@"
NVIM_SPLIT_PERCENT="@NVIM_SPLIT_PERCENT@"
SHELL_SPLIT_PERCENT="@SHELL_SPLIT_PERCENT@"
SHELL_BIN="@SHELL_BIN@"
NVIM_BIN="@NVIM_BIN@"

_tmux() {
  if [ -n "${AGENT_MUX_TMUX_SOCKET:-}" ]; then
    tmux -L "$AGENT_MUX_TMUX_SOCKET" -f "${AGENT_MUX_TMUX_CONF:-/dev/null}" "$@"
  else
    tmux "$@"
  fi
}

sanitize_name() {
  printf '%s' "$1" | tr -c 'A-Za-z0-9_-' '-' | sed 's/-\{2,\}/-/g; s/^-//; s/-$//'
}

resolve_default_agent() {
  local target_dir="$1"
  local agent_name=""
  if command -v profile-router >/dev/null 2>&1; then
    # shellcheck disable=SC2016
    agent_name="$(cd "$target_dir" && profile-router sh -c 'printf "%s" "${CODE_AGENT:-}"' 2>/dev/null || true)"
  fi
  [ -n "$agent_name" ] || agent_name="${CODE_AGENT:-agy}"
  printf '%s' "$agent_name"
}

resolve_agent_bin() {
  local agent_name="$1"
  local candidate="$HOME/.local/bin/$agent_name"
  if [ -x "$candidate" ]; then
    printf '%s' "$candidate"
  else
    printf '%s' "$agent_name"
  fi
}

is_oneshot_invocation() {
  local skip_next="no"
  local first_positional=""
  local arg
  for arg in "$@"; do
    if [ "$skip_next" = "yes" ]; then
      skip_next="no"
      continue
    fi
    case "$arg" in
      --)
        break
        ;;
      --settings|--config|-c|--model|-m|--profile|--permission-mode|--effort)
        skip_next="yes"
        ;;
      -h|--help|-v|-V|--version|-p|--print|--output-format|--output-format=*|--no-mux)
        return 0
        ;;
      -*)
        ;;
      *)
        if [ -z "$first_positional" ]; then
          first_positional="$arg"
        fi
        ;;
    esac
  done

  case "$first_positional" in
    exec|mcp|plugin|plugins|auth|login|logout|doctor|update|upgrade|completion|completions|version|help)
      return 0
      ;;
  esac
  return 1
}

detect_size() {
  cols=""
  rows=""
  if [ -n "${TMUX:-}" ]; then
    cols="$(_tmux display-message -p '#{client_width}' 2>/dev/null || true)"
    rows="$(_tmux display-message -p '#{client_height}' 2>/dev/null || true)"
  fi
  if [ -z "${cols:-}" ] || [ -z "${rows:-}" ]; then
    local size=""
    if size="$(stty size </dev/tty 2>/dev/null)" && [ -n "$size" ]; then
      rows="${size% *}"
      cols="${size#* }"
    fi
  fi
  if [ -z "${cols:-}" ] || ! [ "$cols" -ge 80 ] 2>/dev/null; then
    cols=200
  fi
  if [ -z "${rows:-}" ] || ! [ "$rows" -ge 24 ] 2>/dev/null; then
    rows=50
  fi
}

resolve_project_dir() {
  local target_win="$1"
  local target_pane="${2:-}"
  local proj=""
  proj="$(_tmux show-option -qv -t "$target_win" @project-dir 2>/dev/null || true)"
  if [ -z "$proj" ] && [ -n "$target_pane" ]; then
    proj="$(_tmux display-message -p -t "$target_pane" '#{pane_current_path}' 2>/dev/null || true)"
  fi
  if [ -z "$proj" ]; then
    proj="$(_tmux display-message -p -t "$target_win" '#{pane_current_path}' 2>/dev/null || pwd -P)"
  fi
  printf '%s' "$proj"
}

find_window_panes() {
  local target_win="$1"
  _tmux list-panes -t "$target_win" \
    -F '#{pane_id}|#{pane_current_command}|#{@agent-drawer}|#{@agent-harness}|#{pane_dead}' 2>/dev/null || true
}

cmd_toggle_nvim() {
  local target_win="${1:-}"
  local active_pane="${2:-}"
  [ -n "$target_win" ] || target_win="$(_tmux display-message -p '#{session_name}:#{window_index}')"
  [ -n "$active_pane" ] || active_pane="$(_tmux display-message -p '#{pane_id}')"

  local proj_dir
  proj_dir="$(resolve_project_dir "$target_win" "$active_pane")"

  local nvim_pane="" agent_pane=""
  local -a dead_nvim_panes=()
  local pid pcmd pdrawer pharness pdead
  while IFS='|' read -r pid pcmd pdrawer pharness pdead; do
    [ -n "$pid" ] || continue
    if [ "${pdead:-0}" = "1" ]; then
      if [ "$pdrawer" = "nvim" ] || [ "$pcmd" = "nvim" ]; then
        dead_nvim_panes+=("$pid")
      fi
      continue
    fi
    if [ "$pdrawer" = "nvim" ] || [ "$pcmd" = "nvim" ]; then
      [ -n "$nvim_pane" ] || nvim_pane="$pid"
    fi
    if [ -n "$pharness" ]; then
      [ -n "$agent_pane" ] || agent_pane="$pid"
    fi
  done < <(find_window_panes "$target_win")

  local zoomed
  zoomed="$(_tmux display-message -p -t "$target_win" '#{window_zoomed_flag}' 2>/dev/null || echo 0)"

  if [ -z "$nvim_pane" ]; then
    if [ "$zoomed" = "1" ]; then
      _tmux resize-pane -Z -t "$target_win" || true
    fi
    nvim_pane="$(_tmux split-window -hbf -l "${NVIM_SPLIT_PERCENT}%" \
      -t "$target_win" -c "$proj_dir" -P -F '#{pane_id}' "$NVIM_BIN .")"
    _tmux set-option -p -t "$nvim_pane" remain-on-exit off >/dev/null 2>&1 || true
    _tmux set-option -p -t "$nvim_pane" @agent-drawer "nvim" >/dev/null 2>&1 || true
    local dead_pid
    for dead_pid in "${dead_nvim_panes[@]+"${dead_nvim_panes[@]}"}"; do
      _tmux kill-pane -t "$dead_pid" >/dev/null 2>&1 || true
    done
    _tmux select-pane -t "$nvim_pane" || true
    return 0
  fi

  local dead_pid
  for dead_pid in "${dead_nvim_panes[@]+"${dead_nvim_panes[@]}"}"; do
    _tmux kill-pane -t "$dead_pid" >/dev/null 2>&1 || true
  done

  if [ "$zoomed" = "1" ]; then
    _tmux resize-pane -Z -t "$target_win" || true
    _tmux select-pane -t "$nvim_pane" || true
  else
    if [ -n "$agent_pane" ]; then
      _tmux select-pane -t "$agent_pane" || true
      _tmux resize-pane -Z -t "$agent_pane" || true
    else
      _tmux resize-pane -Z -t "$active_pane" || true
    fi
  fi
}

cmd_toggle_shell() {
  local target_win="${1:-}"
  local active_pane="${2:-}"
  [ -n "$target_win" ] || target_win="$(_tmux display-message -p '#{session_name}:#{window_index}')"
  [ -n "$active_pane" ] || active_pane="$(_tmux display-message -p '#{pane_id}')"

  local proj_dir
  proj_dir="$(resolve_project_dir "$target_win" "$active_pane")"

  local shell_pane="" agent_pane=""
  local -a dead_shell_panes=()
  local pid pdrawer pharness pdead
  while IFS='|' read -r pid _ pdrawer pharness pdead; do
    [ -n "$pid" ] || continue
    if [ "${pdead:-0}" = "1" ]; then
      if [ "$pdrawer" = "shell" ]; then
        dead_shell_panes+=("$pid")
      fi
      continue
    fi
    if [ "$pdrawer" = "shell" ]; then
      [ -n "$shell_pane" ] || shell_pane="$pid"
    fi
    if [ -n "$pharness" ]; then
      [ -n "$agent_pane" ] || agent_pane="$pid"
    fi
  done < <(find_window_panes "$target_win")

  local zoomed
  zoomed="$(_tmux display-message -p -t "$target_win" '#{window_zoomed_flag}' 2>/dev/null || echo 0)"

  if [ -z "$shell_pane" ]; then
    if [ "$zoomed" = "1" ]; then
      _tmux resize-pane -Z -t "$target_win" || true
    fi
    shell_pane="$(_tmux split-window -vf -l "${SHELL_SPLIT_PERCENT}%" \
      -t "$target_win" -c "$proj_dir" -P -F '#{pane_id}' "$SHELL_BIN")"
    _tmux set-option -p -t "$shell_pane" remain-on-exit off >/dev/null 2>&1 || true
    _tmux set-option -p -t "$shell_pane" @agent-drawer "shell" >/dev/null 2>&1 || true
    local dead_pid
    for dead_pid in "${dead_shell_panes[@]+"${dead_shell_panes[@]}"}"; do
      _tmux kill-pane -t "$dead_pid" >/dev/null 2>&1 || true
    done
    _tmux select-pane -t "$shell_pane" || true
    return 0
  fi

  local dead_pid
  for dead_pid in "${dead_shell_panes[@]+"${dead_shell_panes[@]}"}"; do
    _tmux kill-pane -t "$dead_pid" >/dev/null 2>&1 || true
  done

  if [ "$zoomed" = "1" ]; then
    _tmux resize-pane -Z -t "$target_win" || true
    _tmux select-pane -t "$shell_pane" || true
  elif [ "$active_pane" = "$shell_pane" ]; then
    local fallback="${agent_pane:-$active_pane}"
    _tmux select-pane -t "$fallback" || true
    if [ "$fallback" != "$shell_pane" ]; then
      _tmux resize-pane -Z -t "$fallback" || true
    fi
  else
    _tmux select-pane -t "$shell_pane" || true
  fi
}

cmd_promote_ide() {
  local target_win="${1:-}"
  local active_pane="${2:-}"
  [ -n "$target_win" ] || target_win="$(_tmux display-message -p '#{session_name}:#{window_index}')"
  [ -n "$active_pane" ] || active_pane="$(_tmux display-message -p '#{pane_id}')"

  local proj_dir
  proj_dir="$(resolve_project_dir "$target_win" "$active_pane")"

  local zoomed
  zoomed="$(_tmux display-message -p -t "$target_win" '#{window_zoomed_flag}' 2>/dev/null || echo 0)"
  if [ "$zoomed" = "1" ]; then
    _tmux resize-pane -Z -t "$target_win" || true
  fi

  local nvim_pane="" shell_pane="" agent_pane="" first_live_pane="" active_is_live="no"
  local -a dead_drawers=()
  local pid pcmd pdrawer pharness pdead
  while IFS='|' read -r pid pcmd pdrawer pharness pdead; do
    [ -n "$pid" ] || continue
    if [ "${pdead:-0}" = "1" ]; then
      if [ "$pdrawer" = "nvim" ] || [ "$pdrawer" = "shell" ] || [ "$pcmd" = "nvim" ]; then
        dead_drawers+=("$pid")
      fi
      continue
    fi
    [ -n "$first_live_pane" ] || first_live_pane="$pid"
    if [ "$pid" = "$active_pane" ]; then
      active_is_live="yes"
    fi
    if [ "$pdrawer" = "nvim" ] || [ "$pcmd" = "nvim" ]; then
      [ -n "$nvim_pane" ] || nvim_pane="$pid"
    fi
    if [ "$pdrawer" = "shell" ]; then
      [ -n "$shell_pane" ] || shell_pane="$pid"
    fi
    if [ -n "$pharness" ]; then
      [ -n "$agent_pane" ] || agent_pane="$pid"
    fi
  done < <(find_window_panes "$target_win")

  local anchor="$agent_pane"
  if [ -z "$anchor" ]; then
    if [ "$active_is_live" = "yes" ]; then
      anchor="$active_pane"
    else
      anchor="${first_live_pane:-$target_win}"
    fi
  fi

  if [ -z "$nvim_pane" ]; then
    nvim_pane="$(_tmux split-window -vbf -l 70% \
      -t "$anchor" -c "$proj_dir" -P -F '#{pane_id}' \
      "$NVIM_BIN '+Neotree filesystem show position=left' .")"
    _tmux set-option -p -t "$nvim_pane" remain-on-exit off >/dev/null 2>&1 || true
    _tmux set-option -p -t "$nvim_pane" @agent-drawer "nvim" >/dev/null 2>&1 || true
  fi

  if [ -z "$shell_pane" ]; then
    shell_pane="$(_tmux split-window -hb -l 50% \
      -t "$anchor" -c "$proj_dir" -P -F '#{pane_id}' "$SHELL_BIN")"
    _tmux set-option -p -t "$shell_pane" remain-on-exit off >/dev/null 2>&1 || true
    _tmux set-option -p -t "$shell_pane" @agent-drawer "shell" >/dev/null 2>&1 || true
  fi

  local dead_pid
  for dead_pid in "${dead_drawers[@]+"${dead_drawers[@]}"}"; do
    _tmux kill-pane -t "$dead_pid" >/dev/null 2>&1 || true
  done

  _tmux select-pane -t "$nvim_pane" || true
}

cmd_toggle_agent() {
  local target_win="${1:-}"
  local active_pane="${2:-}"
  [ -n "$target_win" ] || target_win="$(_tmux display-message -p '#{session_name}:#{window_index}')"
  [ -n "$active_pane" ] || active_pane="$(_tmux display-message -p '#{pane_id}')"

  local proj_dir
  proj_dir="$(resolve_project_dir "$target_win" "$active_pane")"

  local agent_pane=""
  local -a dead_agent_panes=()
  local pid pharness pdead
  while IFS='|' read -r pid _ _ pharness pdead; do
    [ -n "$pid" ] || continue
    if [ "${pdead:-0}" = "1" ]; then
      if [ -n "$pharness" ]; then
        dead_agent_panes+=("$pid")
      fi
      continue
    fi
    if [ -n "$pharness" ]; then
      [ -n "$agent_pane" ] || agent_pane="$pid"
    fi
  done < <(find_window_panes "$target_win")

  local zoomed
  zoomed="$(_tmux display-message -p -t "$target_win" '#{window_zoomed_flag}' 2>/dev/null || echo 0)"

  if [ -z "$agent_pane" ]; then
    if [ "$zoomed" = "1" ]; then
      _tmux resize-pane -Z -t "$target_win" || true
    fi
    local agent_name agent_bin
    agent_name="$(resolve_default_agent "$proj_dir")"
    agent_bin="$(resolve_agent_bin "$agent_name")"
    agent_pane="$(_tmux split-window -h -l 40% \
      -t "$target_win" -c "$proj_dir" -P -F '#{pane_id}' \
      "env AGENT_LAUNCH_MODE=direct $(printf '%q' "$agent_bin")")"
    _tmux set-option -p -t "$agent_pane" remain-on-exit off >/dev/null 2>&1 || true
    _tmux set-option -p -t "$agent_pane" @agent-harness "$agent_name" >/dev/null 2>&1 || true
    local dead_pid
    for dead_pid in "${dead_agent_panes[@]+"${dead_agent_panes[@]}"}"; do
      _tmux kill-pane -t "$dead_pid" >/dev/null 2>&1 || true
    done
    printf '%s\n' "$agent_pane"
    return 0
  fi

  local dead_pid
  for dead_pid in "${dead_agent_panes[@]+"${dead_agent_panes[@]}"}"; do
    _tmux kill-pane -t "$dead_pid" >/dev/null 2>&1 || true
  done

  if [ "$zoomed" = "1" ]; then
    _tmux resize-pane -Z -t "$target_win" || true
    _tmux select-pane -t "$agent_pane" || true
  elif [ "$active_pane" = "$agent_pane" ]; then
    _tmux last-pane -t "$target_win" 2>/dev/null || true
    _tmux resize-pane -Z -t "$target_win" || true
  else
    _tmux select-pane -t "$agent_pane" || true
  fi
  printf '%s\n' "$agent_pane"
}

cmd_exec() {
  local agent_name="agent"
  local mode="${AGENT_LAUNCH_MODE:-$DEFAULT_MODE}"

  while [ $# -gt 0 ]; do
    case "$1" in
      --name)
        agent_name="$2"
        shift 2
        ;;
      --mode)
        mode="$2"
        shift 2
        ;;
      --)
        shift
        break
        ;;
      *)
        break
        ;;
    esac
  done

  if [ $# -eq 0 ]; then
    echo "usage: agent-mux exec --name <agent> [--mode <mux|workspace|ide|nvim|direct>] -- <bin> [args...]" >&2
    exit 2
  fi

  local bin="$1"
  shift

  # Strip explicit --no-mux escape hatch if supplied by caller.
  local -a filtered_args=()
  local bypass_flag="no"
  local a
  for a in "$@"; do
    if [ "$a" = "--no-mux" ]; then
      bypass_flag="yes"
    else
      filtered_args+=("$a")
    fi
  done

  if [ "$bypass_flag" = "yes" ] \
    || [ "$mode" = "direct" ] \
    || [ "${CI:-}" = "1" ] \
    || [ "${TERM:-}" = "dumb" ] \
    || is_oneshot_invocation "${filtered_args[@]+"${filtered_args[@]}"}"; then
    export AGENT_LAUNCH_MODE="direct"
    exec "$bin" "${filtered_args[@]+"${filtered_args[@]}"}"
  fi

  if [ "${AGENT_MUX_TTY_POLICY:-require_tty}" != "allow_headless_test" ]; then
    if [ ! -t 0 ] || [ ! -t 1 ]; then
      export AGENT_LAUNCH_MODE="direct"
      exec "$bin" "${filtered_args[@]+"${filtered_args[@]}"}"
    fi
  fi

  local cwd
  cwd="$(pwd -P)"

  local escaped_cmd
  escaped_cmd="env AGENT_LAUNCH_MODE=direct $(printf '%q' "$bin")"
  for a in "${filtered_args[@]+"${filtered_args[@]}"}"; do
    escaped_cmd="$escaped_cmd $(printf '%q' "$a")"
  done

  if [ "$mode" = "nvim" ]; then
    exec "$NVIM_BIN" -c "vsplit | terminal $escaped_cmd" .
  fi

  # Already inside tmux: never nest a second tmux client; tag pane and apply layout in place.
  if [ -n "${TMUX:-}" ] && [ -z "${AGENT_MUX_TMUX_SOCKET:-}" ]; then
    local cur_pane cur_win cur_proj
    cur_pane="$(_tmux display-message -p '#{pane_id}' 2>/dev/null || true)"
    cur_win="$(_tmux display-message -p '#{session_name}:#{window_index}' 2>/dev/null || true)"
    if [ -n "$cur_pane" ]; then
      _tmux set-option -p -t "$cur_pane" remain-on-exit off >/dev/null 2>&1 || true
      _tmux set-option -p -t "$cur_pane" @agent-harness "$agent_name" >/dev/null 2>&1 || true
    fi
    if [ -n "$cur_win" ]; then
      _tmux set-window-option -t "$cur_win" remain-on-exit off >/dev/null 2>&1 || true
      cur_proj="$(_tmux show-option -qv -t "$cur_win" @project-dir 2>/dev/null || true)"
      if [ -z "$cur_proj" ]; then
        _tmux set-option -t "$cur_win" @project-dir "$cwd" >/dev/null 2>&1 || true
      fi
      if [ "$mode" = "workspace" ]; then
        cmd_toggle_nvim "$cur_win" "$cur_pane" || true
        [ -n "$cur_pane" ] && _tmux select-pane -t "$cur_pane" || true
      elif [ "$mode" = "ide" ]; then
        cmd_promote_ide "$cur_win" "$cur_pane" || true
        [ -n "$cur_pane" ] && _tmux select-pane -t "$cur_pane" || true
      fi
    fi
    export AGENT_LAUNCH_MODE="direct"
    exec "$bin" "${filtered_args[@]+"${filtered_args[@]}"}"
  fi

  detect_size
  local base_dir base_agent session candidate idx
  base_dir="$(sanitize_name "$(basename "$cwd")")"
  [ -n "$base_dir" ] || base_dir="root"
  base_agent="$(sanitize_name "$agent_name")"
  [ -n "$base_agent" ] || base_agent="agent"

  session="ws-${base_dir}-${base_agent}"
  if _tmux has-session -t "=$session" 2>/dev/null; then
    idx=2
    while :; do
      candidate="${session}-${idx}"
      if ! _tmux has-session -t "=$candidate" 2>/dev/null; then
        session="$candidate"
        break
      fi
      idx=$((idx + 1))
    done
  fi

  local agent_pane
  agent_pane="$(_tmux new-session -d -s "$session" -c "$cwd" \
    -x "$cols" -y "$rows" -P -F '#{pane_id}' "$escaped_cmd")"

  _tmux set-option -t "$session" @project-dir "$cwd" >/dev/null 2>&1 || true
  _tmux set-window-option -t "$session" remain-on-exit off >/dev/null 2>&1 || true
  _tmux set-option -p -t "$agent_pane" @agent-harness "$agent_name" >/dev/null 2>&1 || true

  if [ "$mode" = "workspace" ]; then
    local nvim_pane
    nvim_pane="$(_tmux split-window -hbf -l "${NVIM_SPLIT_PERCENT}%" \
      -t "$agent_pane" -c "$cwd" -P -F '#{pane_id}' "$NVIM_BIN .")"
    _tmux set-option -p -t "$nvim_pane" remain-on-exit off >/dev/null 2>&1 || true
    _tmux set-option -p -t "$nvim_pane" @agent-drawer "nvim" >/dev/null 2>&1 || true
    _tmux select-pane -t "$agent_pane" || true
  elif [ "$mode" = "ide" ]; then
    cmd_promote_ide "$session:1" "$agent_pane" || true
  fi

  if [ "${AGENT_MUX_ATTACH_POLICY:-attach}" = "detached" ]; then
    printf '%s\n' "$session"
    exit 0
  fi

  # exec requires an executable; preserve the socket routing used during setup.
  if [ -n "${AGENT_MUX_TMUX_SOCKET:-}" ]; then
    exec tmux -L "$AGENT_MUX_TMUX_SOCKET" -f "${AGENT_MUX_TMUX_CONF:-/dev/null}" attach-session -t "$session"
  else
    exec tmux attach-session -t "$session"
  fi
}

subcmd="${1:-help}"
if [ $# -gt 0 ]; then
  shift
fi

case "$subcmd" in
  exec)
    cmd_exec "$@"
    ;;
  toggle-nvim)
    cmd_toggle_nvim "$@"
    ;;
  toggle-shell)
    cmd_toggle_shell "$@"
    ;;
  promote-ide)
    cmd_promote_ide "$@"
    ;;
  toggle-agent)
    cmd_toggle_agent "$@"
    ;;
  -h|--help|help)
    cat <<'EOF'
usage:
  agent-mux exec --name <agent> [--mode <mux|workspace|ide|nvim|direct>] -- <bin> [args...]
  agent-mux toggle-nvim [session:window] [pane_id]
  agent-mux toggle-shell [session:window] [pane_id]
  agent-mux promote-ide [session:window] [pane_id]
  agent-mux toggle-agent [session:window] [pane_id]
EOF
    ;;
  *)
    echo "agent-mux: unknown subcommand '$subcmd'" >&2
    exit 2
    ;;
esac
