#!@BASH@
set -euo pipefail
export PATH="@PATH@:$PATH"

# Resolve the physical cwd each time; inherited profile variables are not an
# authority for selecting gateway access. Never fall back to the shared token.
profile="$("@PROFILE_ROUTER@" --show-profile)"
case "$profile" in
  ''|*[!a-zA-Z0-9_-]*) echo "error: invalid resolved profile" >&2; exit 1 ;;
esac
client_file="@DATA_DIR@/profiles/$profile.json"
if [[ ! -s "$client_file" ]]; then
  echo "error: profile gateway access not configured; run contextforge-mcp-sync" >&2
  exit 1
fi
uuid="$(jq -er '.server_id | strings | select(length > 0)' "$client_file")"
MCP_AUTH="Bearer $(jq -er '.token | strings | select(length > 0)' "$client_file")"
export MCP_AUTH
export MCP_SERVER_URL="http://@GATEWAY_HOST@:@GATEWAY_PORT@/servers/$uuid/mcp/"

if [[ -x "@PROFILE_ROUTER@" ]]; then
  DRIVE_ACCOUNT="$("@PROFILE_ROUTER@" --show-client-drive-account)"
elif command -v profile-router >/dev/null 2>&1; then
  DRIVE_ACCOUNT="$(profile-router --show-client-drive-account)"
fi

extra_args=()
if [[ -n "${DRIVE_ACCOUNT:-}" ]]; then
  export DRIVE_ACCOUNT
  extra_args+=(--header 'X-Drive-Account: ${DRIVE_ACCOUNT}')
fi

# Suppress proxy telemetry and unsolicited OTEL trace-context injection into _meta.
export DO_NOT_TRACK=1
export OTEL_SDK_DISABLED=true
export OTEL_TRACES_EXPORTER=none
export OTEL_METRICS_EXPORTER=none
export OTEL_LOGS_EXPORTER=none
export FASTMCP_ENABLE_TELEMETRY=false

exec @REMOTE_BIN@ "$MCP_SERVER_URL" --auth none --header 'Authorization: ${MCP_AUTH}' "${extra_args[@]}"
