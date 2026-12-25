#!@BASH@
set -euo pipefail
umask 077
export PATH="@PATH@:$PATH"

config_file="@CONFIG_DIR@/mcp-servers.toml"
output_file="@CONFIG_DIR@/mcp-servers.json"
dry_run=0
print_only=0
operation=sync
target=""

usage() {
  echo "usage: contextforge-mcp-sync [--dry-run] [--print] [--reconcile | --enable NAME | --disable NAME]"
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
      operation=reconcile
      ;;
    --enable|--disable)
      operation="${1#--}"
      target="${2:?server name required}"
      shift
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

# Use the same inputs for interactive and scheduled reconciliation.
for env_file in "$HOME/.env" "@CONFIG_DIR@/mcpgw-bridge.env"; do
  if [[ -f "$env_file" ]]; then
    set -a
    set +u
    # shellcheck disable=SC1090
    . "$env_file"
    set -u
    set +a
  fi
done

temp_file="$(mktemp "@CONFIG_DIR@/inventory.XXXXXX")"
trap 'rm -f "$temp_file"' EXIT
python3 "@PARSE_TOML_PY@" "$config_file" "$temp_file" "@PROFILES_JSON@"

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

set -a
. "@CONFIG_DIR@/gateway.env"
. "@CONFIG_DIR@/gateway-secrets.env"
set +a
@GATEWAY_PYTHON@ "@SYNC_PY@" "$gateway_url" "@DATA_DIR@" "$config_file" "$output_file" "@PROFILES_JSON@" "$operation" "$target"
