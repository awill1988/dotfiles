#!@BASH@
set -euo pipefail
umask 077
export PATH="@PATH@:$PATH"

config_file="@CONFIG_DIR@/mcp-servers.toml"
output_file="@CONFIG_DIR@/mcp-servers.json"
dry_run=0
print_only=0
reconcile=0

usage() {
  echo "usage: contextforge-mcp-sync [--dry-run] [--print] [--reconcile]"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      dry_run=1
      ;;
    --print)
      print_only=1
      ;;
    --reconcile)
      reconcile=1
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "error: unknown argument $1" >&2
      usage >&2
      exit 1
      ;;
  esac
  shift
done

if [[ ! -f "$config_file" ]]; then
  echo "sync: config file missing at $config_file" >&2
  exit 1
fi

mkdir -p "@CONFIG_DIR@"

temp_file="$(mktemp)"
python3 "@PARSE_TOML_PY@" "$config_file" "$temp_file"

chmod 600 "$temp_file"
mv "$temp_file" "$output_file"
echo "sync: wrote $output_file"

if [[ "$print_only" -eq 1 ]]; then
  cat "$output_file"
  exit 0
fi

if [[ "$dry_run" -eq 1 ]]; then
  echo "sync: dry-run enabled, skipping gateway registration"
  exit 0
fi

gateway_url="@GATEWAY_URL@"

if ! curl -sf --max-time 5 "$gateway_url/health" >/dev/null 2>&1; then
  echo "gateway sync: gateway not healthy"
  exit 1
fi

token_file="@DATA_DIR@/gateway-token"
if [[ ! -s "$token_file" ]]; then
  echo "error: gateway token missing; run mcpgw-setup" >&2
  exit 1
fi

gateway_curl() {
  command curl -H "Authorization: Bearer $(cat "$token_file")" "$@"
}

list_resources() {
  python3 "@LIST_RESOURCES_PY@" "$gateway_url" "$1" "$token_file"
}

is_http_transport() {
  case "$1" in
    http|streamablehttp|streamable_http|sse)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

gateway_array_filter='if type == "object" then .gateways // [] else . end'

refresh_gateway_state() {
  gateways_json="$(list_resources gateways)"
  all_tools_json="$(list_resources tools)"
}

probe_mcp_endpoint() {
  local target_url="$1"
  local auth_headers_json="$2"
  local -a curl_args

  curl_args=(-sf --max-time 3 -X POST -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d '{"jsonrpc":"2.0","method":"ping","id":0}')
  while IFS= read -r header; do
    [[ -n "$header" ]] || continue
    curl_args+=(-H "$header")
  done < <(echo "$auth_headers_json" | @JQ@ -r '.[] | "\(.key): \(.value)"')

  curl "${curl_args[@]}" "$target_url" >/dev/null 2>&1
}

# poll until total tool count stabilizes (gateway discovers tools async after registration)
wait_for_stable_tools() {
  local max_polls="${1:-15}"
  local prev_count=0 stable_rounds=0
  for _ in $(seq 1 "$max_polls"); do
    cur_count="$(list_resources tools \
      | @JQ@ 'length' 2>/dev/null || echo 0)"
    if (( cur_count > 0 && cur_count == prev_count )); then
      (( stable_rounds++ )) || true
      if (( stable_rounds >= 2 )); then
        break
      fi
    else
      stable_rounds=0
    fi
    prev_count="$cur_count"
    sleep 2
  done
}

gateways_json="$(list_resources gateways)"
if [[ -z "$gateways_json" ]]; then
  echo "gateway sync: failed to fetch gateways"
  exit 1
fi

all_tools_json="$(list_resources tools)"

bridge_fail_marker="$(mktemp)"
rm -f "$bridge_fail_marker"

new_reg_marker="$(mktemp)"
rm -f "$new_reg_marker"

@JQ@ -c '.[]' "$output_file" | while read -r server; do
  name="$(echo "$server" | @JQ@ -r '.name')"
  transport="$(echo "$server" | @JQ@ -r '.transport')"
  gateway_transport="$(echo "$server" | @JQ@ -r '.gateway_transport // empty')"
  url="$(echo "$server" | @JQ@ -r '.url // empty')"
  bridge_url="$(echo "$server" | @JQ@ -r '.bridge_url // empty')"
  register="$(echo "$server" | @JQ@ -r '.gateway_register')"
  missing_count="$(echo "$server" | @JQ@ -r '.missing_headers | length')"
  auth_type="$(echo "$server" | @JQ@ -r '.auth_type // empty')"
  auth_headers="$(echo "$server" | @JQ@ -c '.auth_headers // []')"
  oauth_config="$(echo "$server" | @JQ@ -c '.oauth_config // {}')"
  passthrough_headers="$(echo "$server" | @JQ@ -c '.passthrough_headers // []')"

  if [[ "$register" != "true" ]]; then
    echo "  $name: skip (register=false)"
    continue
  fi

  if [[ "$missing_count" -gt 0 ]]; then
    missing_names="$(echo "$server" | @JQ@ -r '.missing_headers | join(", ")')"
    echo "  $name: skip (missing: $missing_names)"
    continue
  fi

  register_url="$url"
  if ! is_http_transport "$transport"; then
    register_url="$bridge_url"
  fi

  if [[ -z "$register_url" ]]; then
    echo "  $name: skip (no url)"
    continue
  fi

  existing_gateway_count="$(echo "$gateways_json" | @JQ@ \
    --arg name "$name" \
    --arg url "$register_url" \
    "($gateway_array_filter | map(select(.name == \$name and .url == \$url))) | length")"

  # fallback for legacy entries that may not have an exact url match
  if (( existing_gateway_count == 0 )); then
    existing_gateway_count="$(echo "$gateways_json" | @JQ@ \
      --arg name "$name" \
      "($gateway_array_filter | map(select(.name == \$name))) | length")"
  fi

  if (( existing_gateway_count > 0 )); then
    gw_id="$(echo "$gateways_json" | @JQ@ -r \
      --arg name "$name" \
      --arg url "$register_url" \
      --argjson tools "$all_tools_json" \
      "
      ($gateway_array_filter
      | map(select(.name == \$name and ((.url // \"\") == \$url or \$url == \"\"))) ) as \$matches
      | (if (\$matches | length) > 0
          then \$matches
          else ($gateway_array_filter | map(select(.name == \$name)))
        end)
      | map(. as \$gw | . + {tool_count: (\$tools | map(select(.gatewayId == \$gw.id)) | length)})
      | sort_by(-.tool_count, .id)
      | .[0].id // empty
      ")"

    if [[ -n "$gw_id" ]]; then
      duplicate_ids="$(echo "$gateways_json" | @JQ@ -r \
        --arg name "$name" \
        --arg url "$register_url" \
        --arg keep_id "$gw_id" \
        "
        ($gateway_array_filter
        | map(select(.name == \$name and ((.url // \"\") == \$url or \$url == \"\")))) as \$matches
        | (if (\$matches | length) > 0
            then \$matches
            else ($gateway_array_filter | map(select(.name == \$name)))
          end)
        | .[] | select(.id != \$keep_id) | .id
        ")"

      if [[ -n "$duplicate_ids" ]]; then
        while IFS= read -r dup_id; do
          [[ -n "$dup_id" ]] || continue
          gateway_curl -sf --max-time 5 -X DELETE "$gateway_url/v1/gateways/$dup_id" >/dev/null 2>&1 || true
        done <<< "$duplicate_ids"
        refresh_gateway_state
        echo "  $name: removed duplicate gateway entries"
      fi
    fi

    if [[ -n "$gw_id" ]]; then
      gw_tool_count="$(echo "$all_tools_json" | @JQ@ \
        --arg gid "$gw_id" '[.[] | select(.gatewayId == $gid)] | length')"
    else
      gw_tool_count=0
    fi

    if (( gw_tool_count > 0 )); then
      if [[ -n "$gw_id" ]]; then
        current_pt="$(echo "$gateways_json" | @JQ@ -c \
          --arg gid "$gw_id" \
          "($gateway_array_filter | map(select(.id == \$gid)) | .[0].passthroughHeaders // .[0].passthrough_headers // [])")"
        if [[ "$current_pt" != "$passthrough_headers" ]]; then
          gateway_curl -sf --max-time 5 -X PUT -H "Content-Type: application/json" \
            -d "{\"passthrough_headers\": $passthrough_headers}" \
            "$gateway_url/v1/gateways/$gw_id" >/dev/null 2>&1 || true
          echo "  $name: updated passthrough_headers"
        fi
      fi
      echo "  $name: ok ($gw_tool_count tools)"
      continue
    fi

    # 0 tools — check if endpoint is healthy before re-registering
    check_url="$register_url"
    if [[ "$transport" == "stdio" && -n "$bridge_url" ]]; then
      check_url="$bridge_url"
    fi

    if [[ -n "$check_url" ]] && probe_mcp_endpoint "$check_url" "$auth_headers"; then
      if [[ -n "$gw_id" ]]; then
        gateway_curl -sf --max-time 5 -X DELETE "$gateway_url/v1/gateways/$gw_id" >/dev/null 2>&1 || true
      fi
      refresh_gateway_state
      echo "  $name: stale (0 tools), re-registering"
      # fall through to registration
    else
      if [[ "$transport" == "stdio" ]]; then
        echo "  $name: ok (0 tools, bridge down)"
      else
        echo "  $name: ok (0 tools, endpoint down)"
      fi
      continue
    fi
  fi

  # pre-check: verify bridge is reachable for stdio servers (POST — bridges reject GET)
  if [[ "$transport" == "stdio" && -n "$bridge_url" ]]; then
    if ! curl -sf --max-time 3 -X POST -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d '{"jsonrpc":"2.0","method":"ping","id":0}' "$bridge_url" >/dev/null 2>&1; then
      echo "  $name: bridge down ($bridge_url)"
      touch "$bridge_fail_marker"
      continue
    fi
  fi

  body="$(echo "$server" | @JQ@ -c \
    --arg name "$name" \
    --arg url "$register_url" \
    --arg auth_type "$auth_type" \
    --arg transport "$gateway_transport" \
    --argjson auth_headers "$auth_headers" \
    --argjson oauth_config "$oauth_config" \
    --argjson passthrough_headers "$passthrough_headers" \
    '{
      name: $name,
      url: $url,
      initialize_timeout: null
    }
    + (if $transport != "" then {transport: $transport} else {} end)
    + (if $auth_type != "" then {auth_type: $auth_type} else {} end)
    + (if ($auth_headers | length) > 0 then {auth_headers: $auth_headers} else {} end)
    + (if ($oauth_config | type) == "object" and ($oauth_config | length) > 0 then {oauth_config: $oauth_config} else {} end)
    + (if ($passthrough_headers | length) > 0 then {passthrough_headers: $passthrough_headers} else {} end)
    ' )"

  resp_file="$(mktemp)"
  http_code="$(gateway_curl -s --max-time 30 -o "$resp_file" -w '%{http_code}' \
    -X POST \
    -H "Content-Type: application/json" \
    -d "$body" \
    "$gateway_url/v1/gateways" 2>&1)" || http_code="000"
  resp_body="$(cat "$resp_file" 2>/dev/null || true)"
  rm -f "$resp_file"

  if [[ "$http_code" =~ ^2[0-9][0-9]$ ]]; then
    echo "  $name: ok (registered)"
    touch "$new_reg_marker"
  elif [[ "$http_code" == "409" ]]; then
    echo "  $name: conflict (registration rejected; inspect gateway diagnostics)" >&2
  elif [[ "$http_code" == "503" ]]; then
    reason="$(echo "$resp_body" | @JQ@ -r '.message // empty' 2>/dev/null)"
    echo "  $name: unreachable${reason:+ — $reason}"
  else
    reason="$(echo "$resp_body" | @JQ@ -r '.message // .detail // empty' 2>/dev/null)"
    echo "  $name: failed (http $http_code)${reason:+ — $reason}"
  fi
done

# single hint block for bridge failures
if [[ -f "$bridge_fail_marker" ]]; then
  rm -f "$bridge_fail_marker"
  echo ""
  echo "some bridges are down. check:"
  echo "  mcpgw-bridges"
  echo "  tail ~/Library/Logs/contextforge-bridge.log"
fi

# in reconcile mode, skip tool discovery when no new servers were registered
if [[ "$reconcile" -eq 1 && ! -f "$new_reg_marker" ]]; then
  echo "reconcile: all servers registered, skipping tool discovery"
  rm -f "$new_reg_marker"
  exit 0
fi
rm -f "$new_reg_marker"

# associate discovered tools with the virtual server, applying exclude_tools policy.
# waits for tool discovery to stabilize after registering new gateways.
uuid_file="@DATA_DIR@/virtual-server-id"
if [[ -f "$uuid_file" ]]; then
  uuid="$(cat "$uuid_file")"

  wait_for_stable_tools 15

  # retry gateways that ended up with 0 tools — bridge subprocess may have been
  # initializing when the gateway tried async discovery during registration.
  # deleting and re-registering triggers a fresh discovery attempt.
  retry_gateways_json="$(list_resources gateways)"
  retry_tools_json="$(list_resources tools)"
  retry_marker="$(mktemp)"
  rm -f "$retry_marker"

  @JQ@ -c '.[]' "$output_file" | while read -r server; do
    name="$(echo "$server" | @JQ@ -r '.name')"
    bridge_url="$(echo "$server" | @JQ@ -r '.bridge_url // empty')"
    [[ -n "$bridge_url" ]] || continue

    gw_id="$(echo "$retry_gateways_json" | @JQ@ -r --arg name "$name" \
      '(if type == "object" then .gateways // [] else . end)[] | select(.name == $name) | .id // empty')"
    [[ -n "$gw_id" ]] || continue

    gw_tools="$(echo "$retry_tools_json" | @JQ@ \
      --arg gid "$gw_id" '[.[] | select(.gatewayId == $gid)] | length')"

    if (( gw_tools == 0 )); then
      # only retry if bridge is actually reachable now
      if curl -sf --max-time 3 -X POST -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d '{"jsonrpc":"2.0","method":"ping","id":0}' \
          "$bridge_url" >/dev/null 2>&1; then
        echo "  $name: retry (0 tools, bridge healthy)"
        gateway_curl -sf --max-time 5 -X DELETE "$gateway_url/v1/gateways/$gw_id" >/dev/null 2>&1 || true

        register_url="$bridge_url"
        gateway_transport="$(echo "$server" | @JQ@ -r '.gateway_transport // empty')"
        auth_type="$(echo "$server" | @JQ@ -r '.auth_type // empty')"
        auth_headers="$(echo "$server" | @JQ@ -c '.auth_headers // []')"
        passthrough_headers="$(echo "$server" | @JQ@ -c '.passthrough_headers // []')"

        body="$(echo "$server" | @JQ@ -c \
          --arg name "$name" \
          --arg url "$register_url" \
          --arg auth_type "$auth_type" \
          --arg transport "$gateway_transport" \
          --argjson auth_headers "$auth_headers" \
          --argjson passthrough_headers "$passthrough_headers" \
          '{name: $name, url: $url, initialize_timeout: null}
          + (if $transport != "" then {transport: $transport} else {} end)
          + (if $auth_type != "" then {auth_type: $auth_type} else {} end)
          + (if ($auth_headers | length) > 0 then {auth_headers: $auth_headers} else {} end)
          + (if ($passthrough_headers | length) > 0 then {passthrough_headers: $passthrough_headers} else {} end)')"

        http_code="$(gateway_curl -s --max-time 30 -o /dev/null -w '%{http_code}' \
          -X POST -H "Content-Type: application/json" -d "$body" \
          "$gateway_url/v1/gateways" 2>&1)" || http_code="000"

        if [[ "$http_code" =~ ^2[0-9][0-9]$ ]]; then
          echo "  $name: re-registered"
          touch "$retry_marker"
        fi
      fi
    fi
  done

  if [[ -f "$retry_marker" ]]; then
    rm -f "$retry_marker"
    sleep 3
    wait_for_stable_tools 10
  fi

  tool_output="$(list_resources tools | python3 "@FILTER_TOOLS_PY@" "$config_file")"

  tool_ids="$(echo "$tool_output" | @JQ@ -c '.ids')"
  tool_count="$(echo "$tool_output" | @JQ@ '.ids | length')"
  excluded_list="$(echo "$tool_output" | @JQ@ -r '.excluded | join(", ")')"

  if [[ -n "$tool_ids" ]]; then
    http_code="$(gateway_curl -s --max-time 10 -o /dev/null -w '%{http_code}' \
      -X PUT -H "Content-Type: application/json" \
      -d "{\"associatedTools\": $tool_ids}" \
      "$gateway_url/v1/servers/$uuid" 2>/dev/null)" || http_code="000"
    if [[ "$http_code" =~ ^2[0-9][0-9]$ ]]; then
      echo ""
      echo "virtual server: $tool_count tools associated"
      if [[ -n "$excluded_list" ]]; then
        echo "  excluded: $excluded_list"
      fi
    else
      echo ""
      echo "virtual server: failed to associate tools (http $http_code)"
    fi
  fi
fi
