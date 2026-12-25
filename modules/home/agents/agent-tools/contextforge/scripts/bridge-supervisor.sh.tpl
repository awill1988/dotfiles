#!@BASH@
set -eo pipefail
export PATH="@PATH@:$PATH"

# writable cache dirs for npx/uv package downloads
export HOME="@HOME@"
export NPM_CONFIG_CACHE="@CACHE_DIR@/npm"
export UV_CACHE_DIR="@CACHE_DIR@/uv"
mkdir -p "$NPM_CONFIG_CACHE" "$UV_CACHE_DIR"

# Source shared settings. Per-server settings are read by the selected child.
env_file="@CONFIG_DIR@/mcpgw-bridge.env"
if [[ -f "$env_file" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$env_file"
  set +a
  echo "bridge supervisor: loaded $env_file"
else
  echo "bridge supervisor: no $env_file found, bridges relying on env vars may fail"
fi

# source non-secret, host-specific configuration for the Windows development
# bridge. Keeping this separate from mcpgw-bridge.env avoids coupling a normal
# workspace path to secret management.
windows_dev_env_file="@CONFIG_DIR@/windows-dev.env"
if [[ -f "$windows_dev_env_file" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$windows_dev_env_file"
  set +a
fi

# wait for gateway health before starting bridges (darwin has no service
# ordering, so the gateway may not be up yet at boot)
gateway_url="http://@HOST@:@PORT@"
gw_attempts=0
gw_max=30
while ! curl -sf --max-time 2 "$gateway_url/health" >/dev/null 2>&1; do
  gw_attempts=$((gw_attempts + 1))
  if [[ $gw_attempts -ge $gw_max ]]; then
    echo "bridge supervisor: gateway not healthy after $((gw_max * 2))s, starting bridges anyway"
    break
  fi
  sleep 2
done
if [[ $gw_attempts -lt $gw_max ]]; then
  echo "bridge supervisor: gateway healthy"
fi

set -a
. "@CONFIG_DIR@/gateway.env"
. "@CONFIG_DIR@/gateway-secrets.env"
set +a

# collect all descendant pids (depth-first) so children are killed
# before parents, preventing reparenting to pid 1 during sigkill.
_descendants() {
  local parent="$1"
  local children
  children="$(pgrep -P "$parent" 2>/dev/null || true)"
  for child in $children; do
    _descendants "$child"
  done
  echo "$parent"
}

# clean up orphaned translate processes from previous supervisor runs.
# these are children of a dead supervisor, reparented to pid 1, still
# holding bridge ports. also kills their descendants (uvicorn workers).
orphan_pids="$(
  pgrep -f 'mcpgateway\.translate.*--expose-streamable-http' 2>/dev/null || true
)"
if [[ -n "$orphan_pids" ]]; then
  kill_targets=()
  for opid in $orphan_pids; do
    if [[ "$(ps -o ppid= -p "$opid" 2>/dev/null | tr -d ' ')" == "1" ]]; then
      echo "bridge supervisor: killing orphaned translate process $opid (and descendants)"
      while IFS= read -r p; do
        [[ -n "$p" ]] && kill_targets+=("$p")
      done < <(_descendants "$opid")
    fi
  done
  for p in "${kill_targets[@]+"${kill_targets[@]}"}"; do
    kill "$p" 2>/dev/null || true
  done
  sleep 2
  # force-kill any survivors
  for p in "${kill_targets[@]+"${kill_targets[@]}"}"; do
    kill -0 "$p" 2>/dev/null && kill -9 "$p" 2>/dev/null || true
  done
  sleep 1
fi

config_file="@CONFIG_DIR@/mcp-servers.toml"

# extract bridge configs: "name command arg1 arg2 ... |port|key1=val1 key2=val2"
bridge_inventory() {
  python3 "@PARSE_TOML_PY@" "$config_file" "@PROFILES_JSON@" "$@"
}
inventory="$(bridge_inventory)"
if [[ -n "$inventory" ]]; then
  readarray -t bridges <<< "$inventory"
else
  bridges=()
fi

if [[ ${#bridges[@]} -eq 0 ]]; then
  echo "bridge supervisor: no stdio bridges configured, idling"
  exec sleep infinity
fi

declare -A pids
declare -A bridge_cmds
declare -A bridge_ports
declare -A bridge_envs
declare -A bridge_native
declare -A fail_counts    # consecutive failures per bridge
declare -A backoff_secs   # current backoff per bridge
declare -A last_start     # epoch of last start attempt per bridge
declare -A stopped        # bridges that hit max failures
declare -A stopped_at     # epoch when bridge was stopped (for cooldown retry)

max_failures=5            # consecutive failures before backing off
initial_backoff=3         # seconds
max_backoff=300           # 5 minutes cap
retry_cooldown=600        # 10 minutes before retrying a stopped bridge
readiness_timeout=15      # seconds to wait for bridge readiness
liveness_interval=30      # seconds between liveness checks per bridge
liveness_timeout=20       # seconds to wait for liveness response
liveness_restart_after=4  # consecutive failures before restarting (allows slow API calls)
max_liveness_fails=12     # consecutive failures before backing off

declare -A liveness_fails
declare -A last_liveness

cleanup() {
  echo "bridge supervisor: shutting down"
  local all_pids=()
  for pid in "${pids[@]}"; do
    while IFS= read -r p; do
      [[ -n "$p" ]] && all_pids+=("$p")
    done < <(_descendants "$pid")
  done
  for p in "${all_pids[@]}"; do
    kill "$p" 2>/dev/null || true
  done
  sleep 2
  for p in "${all_pids[@]}"; do
    kill -9 "$p" 2>/dev/null || true
  done
  exit 0
}
trap cleanup SIGTERM SIGINT

start_bridge() {
  local name="$1"
  local cmd="$2"
  local port="$3"
  local env_vars="$4"
  local native="${5:-false}"

  # kill stale process on port (SIGTERM → SIGKILL escalation)
  local stale_pids
  stale_pids="$(lsof -ti :"$port" 2>/dev/null || true)"
  if [[ -n "$stale_pids" ]]; then
    echo "bridge supervisor: killing stale process(es) on port $port (pids: $(echo "$stale_pids" | tr '\n' ' '))"
    echo "$stale_pids" | xargs kill 2>/dev/null || true
    sleep 1
    # force-kill survivors
    stale_pids="$(lsof -ti :"$port" 2>/dev/null || true)"
    if [[ -n "$stale_pids" ]]; then
      echo "$stale_pids" | xargs kill -9 2>/dev/null || true
      sleep 1
    fi
  fi

  echo "bridge supervisor: starting $name on port $port (native=$native)"
  local bridge_cmd
  if [[ "$native" == "true" ]]; then
    bridge_cmd="$cmd"
  else
    bridge_cmd="@GATEWAY_PYTHON@ -m mcpgateway.translate --stdio \"$cmd\" --expose-streamable-http --port $port --host 127.0.0.1 --stateless --jsonResponse"
  fi
  if [[ -n "$env_vars" ]]; then
    bridge_cmd="env $env_vars $bridge_cmd"
  fi
  # Track the actual translator so a credential change can retire it cleanly.
  eval "exec $bridge_cmd" &
  pids[$name]=$!
  last_start[$name]="$(date +%s)"
  last_liveness[$name]="$(date +%s)"
  liveness_fails[$name]=0
  echo "bridge supervisor: $name started (pid ${pids[$name]})"
}

# readiness check — send valid JSON-RPC 2.0 ping (never '{}', which fatal-exits
# strict Go MCP SDK servers), then initialize mcpgateway.translate stdio bridges.
check_ready() {
  local name="$1"
  local port="$2"
  local elapsed=0
  local base_url="http://127.0.0.1:$port/mcp"
  local ping_body='{"jsonrpc":"2.0","method":"ping","id":0}'
  while (( elapsed < readiness_timeout )); do
    if curl -sf --max-time 2 -X POST \
        -H "Content-Type: application/json" \
        -H "Accept: application/json, text/event-stream" \
        -d "$ping_body" "$base_url" >/dev/null 2>&1; then
      if [[ "${bridge_native[$name]:-false}" == "true" ]]; then
        return 0
      fi
      # translate bridge http layer is up — send mcp initialize handshake so the
      # stdio subprocess is ready to respond to liveness pings.
      local init_body='{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"bridge-supervisor","version":"1.0"}},"id":0}'
      local notif_body='{"jsonrpc":"2.0","method":"notifications/initialized"}'
      if curl -sf --max-time 10 -X POST -H "Content-Type: application/json" -d "$init_body" "$base_url" >/dev/null 2>&1; then
        curl -sf --max-time 3 -X POST -H "Content-Type: application/json" -d "$notif_body" "$base_url" >/dev/null 2>&1 || true
        return 0
      fi
      # initialize failed — subprocess may not be ready yet, keep trying
    fi
    sleep 1
    (( elapsed++ )) || true
  done
  return 1
}

declare -A revisions
initial_revisions="$(bridge_inventory revisions)"
while read -r name revision; do
  [[ -n "$name" ]] || continue
  revisions[$name]="$revision"
done <<< "$initial_revisions"

refresh_settings() {
  local name revision previous pid
  while read -r name revision; do
    [[ -n "$name" ]] || continue
    previous="${revisions[$name]:-}"
    [[ "$revision" != "$previous" ]] || continue
    if [[ -n "${pids[$name]:-}" ]]; then
      pid="${pids[$name]}"
      kill "$pid" 2>/dev/null || true
      for _ in 1 2 3 4 5; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -9 "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
      unset 'pids[$name]'
    fi
    revisions[$name]="$revision"
    if [[ "$revision" == "missing" ]]; then
      echo "bridge supervisor: $name inactive (missing configuration)"
      continue
    fi
    echo "bridge supervisor: $name configuration changed"
    stopped[$name]=0
    fail_counts[$name]=0
    liveness_fails[$name]=0
    backoff_secs[$name]=$initial_backoff
    start_bridge "$name" "${bridge_cmds[$name]}" "${bridge_ports[$name]}" "${bridge_envs[$name]}" "${bridge_native[$name]}"
  done < <(bridge_inventory revisions)
}

# parse and start all bridges (env_vars is last so bash whitespace IFS never shifts columns when empty)
for entry in "${bridges[@]}"; do
  IFS=$'\t' read -r name port native cmd env_vars <<< "$entry"
  bridge_cmds[$name]="$cmd"
  bridge_ports[$name]="$port"
  bridge_envs[$name]="$env_vars"
  bridge_native[$name]="${native:-false}"
  fail_counts[$name]=0
  backoff_secs[$name]=$initial_backoff
  stopped[$name]=0
  stopped_at[$name]=0
  if [[ "${revisions[$name]:-}" == "missing" ]]; then
    echo "bridge supervisor: $name inactive (missing configuration)"
    continue
  fi
  start_bridge "$name" "$cmd" "$port" "$env_vars" "${bridge_native[$name]}"
done

# initial readiness checks (non-blocking — don't hold up the monitor loop)
for name in "${!pids[@]}"; do
  port="${bridge_ports[$name]}"
  (
    if check_ready "$name" "$port"; then
      echo "bridge supervisor: $name ready on port $port"
    else
      echo "bridge supervisor: $name not ready after ${readiness_timeout}s (may still be starting)"
    fi
  ) &
done

echo "bridge supervisor: monitoring ${#pids[@]} bridge(s)"

# monitor loop — check children, restart dead/hung ones
while true; do
  sleep 5
  if [[ -n "$initial_revisions" ]]; then
    refresh_settings
  fi
  for name in "${!pids[@]}"; do
    # retry stopped bridges after cooldown period
    if (( ${stopped[$name]} )); then
      now="$(date +%s)"
      sa="${stopped_at[$name]:-0}"
      if (( now - sa < retry_cooldown )); then
        continue
      fi
      echo "bridge supervisor: $name cooldown expired, retrying"
      stopped[$name]=0
      fail_counts[$name]=0
      backoff_secs[$name]=$initial_backoff
      liveness_fails[$name]=0
      start_bridge "$name" "${bridge_cmds[$name]}" "${bridge_ports[$name]}" "${bridge_envs[$name]}" "${bridge_native[$name]}"
      if check_ready "$name" "${bridge_ports[$name]}"; then
        echo "bridge supervisor: $name ready on port ${bridge_ports[$name]}"
      else
        echo "bridge supervisor: $name not ready after retry, will check again in ${retry_cooldown}s"
        stopped[$name]=1
        stopped_at[$name]="$(date +%s)"
      fi
      continue
    fi

    if kill -0 "${pids[$name]}" 2>/dev/null; then
      # process alive — for mcpgateway.translate bridges, check if its stdio
      # child is still running (translate stays alive with a dead child, serving
      # 500s on every request).
      now="$(date +%s)"
      started="${last_start[$name]:-0}"
      if [[ "${bridge_native[$name]:-false}" != "true" ]] && (( now - started >= readiness_timeout + 5 )); then
        bridge_pid="${pids[$name]}"
        if ! pgrep -P "$bridge_pid" >/dev/null 2>&1; then
          echo "bridge supervisor: $name (pid $bridge_pid) has no child process, restarting"
          kill "$bridge_pid" 2>/dev/null || true
          sleep 1
          kill -9 "$bridge_pid" 2>/dev/null || true
          start_bridge "$name" "${bridge_cmds[$name]}" "${bridge_ports[$name]}" "${bridge_envs[$name]}" "${bridge_native[$name]}"
          if check_ready "$name" "${bridge_ports[$name]}"; then
            echo "bridge supervisor: $name ready on port ${bridge_ports[$name]}"
            liveness_fails[$name]=0
            fail_counts[$name]=0
            backoff_secs[$name]=$initial_backoff
          fi
          continue
        fi
      fi

      # skip during startup grace period
      if (( now - started < readiness_timeout + 5 )); then
        continue
      fi

      last_check="${last_liveness[$name]:-0}"
      if (( now - last_check < liveness_interval )); then
        continue
      fi

      last_liveness[$name]="$now"
      port="${bridge_ports[$name]}"

      if ! curl -sf --max-time "$liveness_timeout" -X POST \
          -H "Content-Type: application/json" \
          -H "Accept: application/json, text/event-stream" \
          -d '{"jsonrpc":"2.0","method":"ping","id":0}' \
          "http://127.0.0.1:$port/mcp" >/dev/null 2>&1; then
        lf="${liveness_fails[$name]:-0}"
        (( lf++ )) || true
        liveness_fails[$name]=$lf

        if (( lf >= max_liveness_fails )); then
          echo "bridge supervisor: $name unresponsive $lf consecutive checks, backing off for ${retry_cooldown}s"
          stopped[$name]=1
          stopped_at[$name]="$(date +%s)"
          kill "${pids[$name]}" 2>/dev/null || true
          sleep 1
          kill -9 "${pids[$name]}" 2>/dev/null || true
          continue
        fi

        if (( lf < liveness_restart_after )); then
          # might just be a slow API call — warn but don't restart yet
          echo "bridge supervisor: $name slow on port $port ($lf/$liveness_restart_after before restart)"
          continue
        fi

        echo "bridge supervisor: $name unresponsive on port $port ($lf/$max_liveness_fails), restarting"
        kill "${pids[$name]}" 2>/dev/null || true
        sleep 1
        kill -9 "${pids[$name]}" 2>/dev/null || true

        start_bridge "$name" "${bridge_cmds[$name]}" "${bridge_ports[$name]}" "${bridge_envs[$name]}" "${bridge_native[$name]}"
        if check_ready "$name" "${bridge_ports[$name]}"; then
          echo "bridge supervisor: $name ready on port $port"
          liveness_fails[$name]=0
          fail_counts[$name]=0
          backoff_secs[$name]=$initial_backoff
        fi
      else
        liveness_fails[$name]=0
      fi
    else
      # process dead — restart with backoff
      fc="${fail_counts[$name]}"
      (( fc++ )) || true
      fail_counts[$name]=$fc
      bo="${backoff_secs[$name]}"

      if (( fc >= max_failures )); then
        echo "bridge supervisor: $name failed $fc times consecutively, backing off for ${retry_cooldown}s"
        stopped[$name]=1
        stopped_at[$name]="$(date +%s)"
        continue
      fi

      echo "bridge supervisor: $name (pid ${pids[$name]}) died (failure $fc/$max_failures), restarting in ${bo}s"
      sleep "$bo"

      # exponential backoff: double, capped at max_backoff
      new_bo=$(( bo * 2 ))
      if (( new_bo > max_backoff )); then
        new_bo=$max_backoff
      fi
      backoff_secs[$name]=$new_bo

      start_bridge "$name" "${bridge_cmds[$name]}" "${bridge_ports[$name]}" "${bridge_envs[$name]}" "${bridge_native[$name]}"

      # readiness check — reset failure count on success
      if check_ready "$name" "${bridge_ports[$name]}"; then
        echo "bridge supervisor: $name ready on port ${bridge_ports[$name]}"
        fail_counts[$name]=0
        backoff_secs[$name]=$initial_backoff
      fi
    fi
  done
done
