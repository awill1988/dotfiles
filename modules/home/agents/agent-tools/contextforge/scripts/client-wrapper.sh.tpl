#!@BASH@
set -euo pipefail
export PATH="@PATH@:$PATH"

# read virtual server uuid — fail fast, no polling
uuid_file="@DATA_DIR@/virtual-server-id"
if [[ ! -f "$uuid_file" ]]; then
  echo "error: virtual server not configured." >&2
  echo "the contextforge-setup service should create it automatically." >&2
  echo "check service logs or run mcpgw-setup to repair manually." >&2
  exit 1
fi
uuid="$(cat "$uuid_file")"

export MCP_SERVER_URL="http://@GATEWAY_HOST@:@GATEWAY_PORT@/servers/$uuid/mcp/"

# load jwt token for virtual server auth (acquired by setup service)
token_file="@DATA_DIR@/gateway-token"
if [[ -f "$token_file" ]]; then
  export MCP_AUTH="Bearer $(cat "$token_file")"
else
  echo "error: gateway token missing; run mcpgw-setup" >&2
  exit 1
fi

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
