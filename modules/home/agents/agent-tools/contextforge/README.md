# contextforge

Home-manager module for the [ContextForge MCP gateway](https://github.com/IBM/mcp-context-forge) — a local MCP aggregation server that exposes multiple tool servers behind profile-scoped virtual-server endpoints.

## Architecture

```mermaid
flowchart TD
  Config[mcp-servers.toml] --> Bridges[bridge supervisor]
  Config --> Sync[contextforge-mcp-sync]
  Setup[setup service] --> Sync
  Sync --> Work[contextforge-work]
  Sync --> Personal[contextforge-personal]
  Sync --> Credentials[profile client credentials]
  Claude --> Wrapper[mcpgw-wrapper]
  Wrapper --> Router[profile-router: physical cwd]
  Credentials --> Wrapper
  Wrapper --> Work
  Wrapper --> Personal
  Work --> Custom[custom work gateways]
  Work --> Shared[shared gateways]
  Personal --> Shared
  Bridges --> Custom
  Bridges --> Shared
```

## Zero-touch setup

After enabling the module, a single `darwin-rebuild switch` or `home-manager switch` brings up the full stack with no manual steps:

1. **Activation** creates data and cache directories, rotates logs (darwin: truncates to last 5000 lines)
2. **Pre-agent bootout** (darwin) unloads existing launchd agents so new plists can be loaded cleanly
3. **Gateway service** starts and binds to the configured host/port
4. **Bridge supervisor** reads `mcp-servers.toml`, spawns `mcpgateway.translate` per stdio server with a `bridge.port`
5. **Setup service** (one-shot) waits for gateway health, acquires a management token, and runs `contextforge-mcp-sync`, which registers gateways and reconciles profile virtual servers and scoped client credentials
6. **Post-activation ensure** re-bootstraps any launchd agents that failed to load during the home-manager lifecycle

All stages are idempotent. Subsequent rebuilds skip directory creation and server creation if artifacts already exist.

## Profile access

`mcpgw-wrapper` resolves the physical working directory with `profile-router`
on connection. An inherited `DEVELOPER_PROFILE` cannot select another profile.
Each client receives a token scoped to its profile's virtual server and MCP
permissions; management credentials stay in the setup and sync processes.
Concurrent sessions select independent views. Reconnect after changing a
session's working directory or applying this migration.



Server definitions can declare `profiles = ["work"]`. Omitted `profiles`
means shared access; an empty list grants no profile access. Sync associates
tools by gateway ID and applies `exclude_tools` within each view. Undeclared
gateways are excluded. Profile policy is reconciled even when no upstream
registration changes. Bridges restricted to profiles absent from the host
are neither launched nor registered.

```mermaid
sequenceDiagram
  participant Client as Claude
  participant Wrapper as mcpgw-wrapper
  participant Router as profile-router
  participant Gateway as ContextForge
  Client->>Wrapper: connect from cwd
  Wrapper->>Router: resolve profile
  Router-->>Wrapper: work
  Wrapper->>Gateway: profile endpoint + scoped token
  Gateway-->>Client: permitted tool catalog
  Client->>Gateway: call tool
  Gateway->>Gateway: enforce server scope and tool association
```

Grafana, Langfuse staging and production, Temporal, Snowflake, and Postgres
are work-only gateway registrations. Langfuse refreshes perimeter and Basic
authentication headers through `ava-mcp headers` for each upstream HTTP
request. Temporal and Postgres retain their service-specific AWS profiles.
Snowflake credentials belong in `mcpgw-bridge.env`; its service configuration
is installed at `~/.config/mcp/snowflake-mcp-config.yaml`.

```mermaid
stateDiagram-v2
  [*] --> Resolve: client connects
  Resolve --> Denied: routing fails or profile credentials missing
  Resolve --> Scoped: profile credentials available
  Scoped --> Allowed: associated tool
  Scoped --> Denied: another server or unassociated tool
  Allowed --> Scoped: subsequent request
  Scoped --> Resolve: reconnect from a new cwd
```

Claude retains ContextForge as its only managed local work MCP and keeps
organizational connectors enabled. Activation removes the retired direct
work registrations, preserving unrelated state and creating a mode `0600`
`.claude.json.pre-contextforge` backup before the first removal. Sync empties
the legacy `contextforge-all` view. Restart existing clients after activation.

Profile routing isolates managed client access under the same local OS user;
it does not isolate files or credentials from other processes owned by that
user.

## MCP server definitions

Servers are defined in [`home/config/contextforge/mcp-servers.toml`](../../../../../home/config/contextforge/mcp-servers.toml) and deployed to `~/.config/contextforge/mcp-servers.toml` via `xdg.configFile`. After a rebuild, run:

```bash
contextforge-mcp-sync
```

This parses the TOML, resolves environment variable references in headers, auto-derives bridge URLs from bridge ports, writes `~/.config/contextforge/mcp-servers.json`, registers servers with the gateway, and associates all discovered tools with the virtual server so clients can use them via the `/mcp` endpoint.

### TOML schema

```toml
# HTTP servers — registered directly with the gateway
[[servers]]
name = "context7"
transport = "http"
url = "https://mcp.context7.com/mcp"
headers = { CONTEXT7_API_KEY = "$CONTEXT7_API_KEY" }

# stdio servers — bridged to HTTP via mcpgateway.translate
[[servers]]
name = "aws-docs"
transport = "stdio"
command = "uvx"
args = ["awslabs.aws-documentation-mcp-server@latest"]
bridge = { port = 4451 }
gateway_register = true
```

Use `platforms = ["wsl"]` for a server that can only run through WSL interop. It is omitted from bridge startup and gateway registration on other hosts.

The WSL Windows development bridge reads its allowed root from `programs.contextforge.windows_dev.workspace_root`. It accepts an absolute Windows path or a WSL path; the WSL launcher converts the latter to a Windows UNC path. Home Manager writes the setting to `~/.config/contextforge/windows-dev.env` when the profile activates; it is not stored with bridge secrets.

Field reference:

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | string | required | unique server identifier |
| `transport` | `"http"` or `"stdio"` | `"http"` | transport type |
| `url` | string | — | upstream HTTP endpoint |
| `headers` | table | `{}` | headers with `$ENV_VAR` expansion |
| `command` | string | — | stdio command (e.g. `uvx`, `npx`) |
| `args` | list | `[]` | stdio command arguments |
| `env` | table | `{}` | extra env vars for stdio servers |
| `required_env` | list of names | `[]` | require each value to be present and nonblank before starting or enabling the server |
| `platforms` | list | all platforms | hosts that may start and register the server (`linux`, `darwin`, or `wsl`) |
| `profiles` | list | all installed profiles | developer profiles permitted to access this gateway's tools |
| `bridge.port` | int | — | HTTP bridge port (auto-derives URL as `http://127.0.0.1:{port}/mcp`) |
| `bridge.url` | string | — | explicit bridge URL (overrides port-derived URL) |
| `gateway_register` | bool | auto | register with gateway (true for http, bridge-dependent for stdio) |

Top-level (outside `[[servers]]`):

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `exclude_tools` | list of strings | `[]` | glob patterns for tools to hide from the virtual server |

Header and OAuth settings support `$VAR` and `${VAR}` references. The local
inventory records unresolved references and the names of missing settings
in `missing_headers` and `missing_env`. Keep literal secrets out of TOML.

### Tool policy

The top-level `exclude_tools` list controls which tools are hidden from the virtual server. Patterns use glob syntax (`fnmatch`). Tools matching any pattern are discovered by the gateway but not associated with the virtual server, so clients never see them.

```toml
exclude_tools = [
  "*-delete-*",
  "*-create-repository",
  "*-fork-repository",
  "*-merge-pull-request",
]
```

The policy is applied every time `contextforge-mcp-sync` runs. The sync output shows excluded tools:

```
virtual server: 39 tools associated
  excluded: github-create-repository, github-delete-file, github-fork-repository, github-merge-pull-request
```

### Port convention

- Gateway: **4444**
- Reserved: 4445-4449
- Bridges: **4450+**, stable assignments per server

Current assignments:

| Port | Server |
|------|--------|
| 4450 | aws |
| 4451 | aws-docs |
| 4452 | opnsense |
| 4454 | yourmood-ai-mercury |
| 4455 | yourmood-ai-gyst |
| 4457 | drawio |
| 4458 | windows-dev |
| 4459 | grafana |
| 4460 | qgis |
| 4462 | inkscape |
| 4463 | firefox-devtools |
| 4464 | langfuse-staging |
| 4465 | langfuse-production |
| 4466 | postgres |
| 4467 | snowflake |
| 4468 | temporal |

### Server settings

For a server with `required_env`, keep credentials in a private file at
`~/.config/contextforge/servers/<name>.env`. A dedicated file supplies the
entire set of required values. When the file is absent, the server uses
the service environment. Interactive shell exports do not update launchd.

For example, `opnsense` belongs to the personal profile. Create the file
once and edit it locally. Use an HTTPS address with a trusted certificate.

```sh
mkdir -p -m 700 ~/.config/contextforge/servers
(umask 077 && touch ~/.config/contextforge/servers/opnsense.env)
chmod 600 ~/.config/contextforge/servers/opnsense.env
"${EDITOR:-vi}" ~/.config/contextforge/servers/opnsense.env
```

Use one literal assignment per line. Omit shell quotes and `export`.
Replace all three example values. Blank lines and comments are allowed.

```dotenv
OPNSENSE_HOST=https://router.example
OPNSENSE_API_KEY=
OPNSENSE_API_SECRET=
```

The supervisor watches for private file changes. It stops a bridge when
settings disappear and starts it again when the file is ready. Shared
settings in `~/.config/contextforge/mcpgw-bridge.env` are sourced as shell
at service startup and can reach other bridges. Restart the supervisor
after editing that shared file.

### Gateway availability

Run `contextforge-mcp-sync --reconcile` for an immediate check, then
`mcpgw-bridges`. The setup service also reconciles periodically.
In the ContextForge admin UI, select **MCP Servers & Federated Gateways**
and **Show Inactive**.

| Condition | Result |
| --- | --- |
| Missing settings before registration | The catalog lists the server and the missing variable names. |
| Missing settings after registration | The gateway becomes inactive with the `missing-config` tag. Its tools leave profile views. |
| Configuration restored | Sync reactivates a gateway it disabled. The gateway ID stays the same. |
| Manually disabled | Sync leaves the gateway inactive until you explicitly enable it. |
| Configured but unreachable | ContextForge reports reachability separately. Check connectivity and authentication. |

The catalog and sync output contain names only for missing settings.
A configured value does not prove that the upstream service accepts it.
Reconnect clients that cache tools after a change.

### Sync flags

| Flag | Behavior |
|------|----------|
| (none) | write JSON + register with gateway |
| `--dry-run` | write JSON, skip gateway registration |
| `--print` | write and print the inventory with environment references intact |
| `--reconcile` | apply the declared configuration and refresh profile views |
| `--disable NAME` | deactivate an existing gateway without deleting its registration |
| `--enable NAME` | activate a configured gateway or register it if absent |

## Files

| Path | Owner | Purpose |
|------|-------|---------|
| `~/.config/contextforge/gateway.env` | nix (xdg.configFile) | gateway runtime config |
| `~/.config/contextforge/plugins.yaml` | nix (xdg.configFile) | plugin definitions (caching layers) |
| `~/.config/contextforge/mcp-servers.toml` | nix (xdg.configFile) | server definitions |
| `~/.config/contextforge/mcp-servers.json` | contextforge-mcp-sync | resolved server inventory |
| `~/.config/contextforge/mcpgw-bridge.env` | user | shared settings for bridge processes |
| `~/.config/contextforge/servers/<name>.env` | user | private server settings, mode `0600` |
| `~/.local/share/contextforge/mcp-catalog.json` | sync | missing settings for servers awaiting registration |
| `~/.local/share/contextforge/gateway.db` | gateway process | sqlite database |
| `~/.local/share/contextforge/gateway-token` | setup service | management JWT used by setup and sync |
| `~/.local/share/contextforge/profiles/<profile>.json` | sync | virtual server ID and scoped client token, mode `0600` |
| `~/.cache/contextforge/npm/` | bridge supervisor | npx package cache |
| `~/.cache/contextforge/uv/` | bridge supervisor | uv package cache |

## Services

### Gateway (long-running)

| Platform | Mechanism | Label/Unit |
|----------|-----------|------------|
| darwin | launchd agent | `com.contextforge.gateway` |
| linux | systemd user service | `contextforge-gateway.service` |

Sources `gateway.env` and locally generated `gateway-secrets.env`, runs Alembic migrations via `mcpgateway.bootstrap_db`, then execs the Nix-built (`uv2nix`) `mcpgateway` virtualenv binary. Authentication is enabled (`AUTH_REQUIRED=true`); setup and wrapper authenticate using the locally signed JWT token. Inbound `_meta` limits (`META_MAX_DEPTH`, `META_MAX_KEYS`, `META_MAX_BYTES`), observability/telemetry lockdown (`OBSERVABILITY_ENABLED=false`, `OTEL_SDK_DISABLED=true`, `CPEX_CONTROL_TELEMETRY_ENABLED=false`), and `MCPGATEWAY_A2A_ENABLED` are configured declaratively through `programs.contextforge`.

### Bridge supervisor (long-running)

| Platform | Mechanism | Label/Unit |
|----------|-----------|------------|
| darwin | launchd agent | `com.contextforge.bridge-supervisor` |
| linux | systemd user service | `contextforge-bridge-supervisor.service` |

Reads `mcp-servers.toml`, extracts stdio servers with `bridge.port`, spawns `mcpgateway.translate` per server. Sources `mcpgw-bridge.env` for secrets. If no bridges are configured, idles with `sleep infinity` to prevent launchd spin-restart.

Resilience features:

- **Readiness check**: after starting each bridge, POSTs to its `/mcp` endpoint for up to 15s; resets failure state on success
- **Exponential backoff**: restarts dead bridges with 3s initial delay, doubling each time up to a 5-minute cap
- **Crash loop detection**: after 5 consecutive failures (without a successful readiness check), stops restarting the bridge and logs a diagnostic message; other bridges are unaffected
- **Monitor loop**: checks child processes every 5s; only restarts bridges that haven't hit the failure limit

### Setup (one-shot)

| Platform | Mechanism | Label/Unit |
|----------|-----------|------------|
| darwin | launchd agent (`KeepAlive = false`) | `com.contextforge.setup` |
| linux | systemd user service (`Type = oneshot`) | `contextforge-setup.service` |

Waits for the gateway health endpoint (60s timeout), creates a virtual server if one doesn't exist, and generates a non-expiring JWT token for the wrapper. The token is minted locally using the gateway's known secret (`my-test-key` / HS256) — no login endpoint dependency and no expiry to manage.

## Shell commands

| Command | Purpose |
|---------|---------|
| `mcpgw-diag` | inspect package versions, `_meta` limits, privacy flags, health, bridges, and recent errors |
| `mcpgw-status` | check gateway health and print connection info |
| `mcpgw-setup` | manual repair — re-creates virtual server and acquires token |
| `mcpgw-bridges` | check bridge health and missing settings |
| `mcpgw-disable NAME` | manually deactivate a gateway |
| `mcpgw-enable NAME` | enable a configured gateway |
| `mcpgw-wrapper` | stdio MCP bridge for AI clients (not called directly) |
| `contextforge-mcp-sync` | sync MCP servers from toml and register with gateway |

## Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `programs.contextforge.enable` | bool | `true` | enable the module |
| `programs.contextforge.host` | str | `"127.0.0.1"` | gateway bind address |
| `programs.contextforge.port` | port | `4444` | gateway bind port |
| `programs.contextforge.ui_enabled` | bool | `true` | enable admin web UI |
| `programs.contextforge.admin_api_enabled` | bool | `true` | enable admin REST API |
| `programs.contextforge.a2a_routing` | enum | `"disabled"` | A2A cross-gateway routing (`disabled` or `enabled`) |
| `programs.contextforge.log_level` | enum | `"INFO"` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `programs.contextforge.environment` | enum | `"development"` | `development`, `staging`, `production` |
| `programs.contextforge.meta_limits.max_depth` | int | `8` | inbound MCP `_meta` max nesting depth (`META_MAX_DEPTH`) |
| `programs.contextforge.meta_limits.max_keys` | int | `64` | inbound MCP `_meta` max keys (`META_MAX_KEYS`) |
| `programs.contextforge.meta_limits.max_bytes` | int | `16384` | inbound MCP `_meta` max serialized bytes (`META_MAX_BYTES`) |
| `programs.contextforge.protocol.client_connect_mode` | enum | `"legacy"` | `auto` or `legacy` (`MCP_CLIENT_CONNECT_MODE`) |
| `programs.contextforge.protocol.inbound_protocol_mode` | enum | `"legacy"` | `auto` or `legacy` (`MCP_INBOUND_PROTOCOL_MODE`) |

## Caching

Four caching layers reduce redundant tool invocations, speed up registry lookups, and lower latency for repeated queries. All are enabled automatically via nix — `darwin-rebuild switch` activates them with no manual steps.

### Layer overview

| Layer | Scope | TTL | Config |
|-------|-------|-----|--------|
| **In-memory cache** | gateway-level request/response | — | `CACHE_TYPE=memory` in `gateway.env` |
| **Registry cache** | tool/prompt/resource/agent/server/gateway lookups | 15-20s | `REGISTRY_CACHE_*` env vars in `gateway.env` |
| **Admin stats cache** | system and observability stats | 30-60s | `ADMIN_STATS_CACHE_*` env vars in `gateway.env` |
| **Plugin caches** | tool invocation results | LRU (no TTL) | `plugins.yaml` (two plugins below) |

### Plugin caches

Defined in `~/.config/contextforge/plugins.yaml` (managed by nix, deployed via `xdg.configFile`). Plugin source files are from [IBM/mcp-context-forge](https://github.com/IBM/mcp-context-forge/tree/main/plugins) and assembled into a nix derivation that the gateway script adds to `PYTHONPATH`.

**ResponseCacheByPrompt** (priority 120, LRU, max 1000/tool) — semantic similarity caching for search/query tools. Compares input fields using a 0.92 cosine similarity threshold. Entries are evicted by least-recent access when the per-tool limit is reached. Cached tools: `context7-query-docs`, `context7-resolve-library-id`, `aws-docs-*`, `github-search-*`.

**CachedToolResult** (priority 110, LRU, max 5000) — deterministic caching for idempotent read-only tools. Exact argument match via SHA256 key. Uses `OrderedDict` with move-to-end on access; oldest entries are evicted when the limit is reached. Cached tools: `context7-resolve-library-id`, `github-get-*`, `github-list-branches`, `github-list-tags`, `github-list-releases`, `github-list-issue-types`, `aws-docs-*`.

Both plugins default to `ttl: 0` (no time-based expiration). Set `ttl` to a positive value in `plugins.yaml` to add TTL on top of LRU.

**Excluded from both caches**: all write/mutate tools, rapidly-changing list endpoints (issues, PRs, commits), and stateful servers (slack, postgres, opnsense).

### Disabling caches

Each layer can be disabled independently:

| Layer | How to disable |
|-------|----------------|
| Registry cache | `REGISTRY_CACHE_ENABLED=false` in `gateway.env` |
| Admin stats cache | `ADMIN_STATS_CACHE_ENABLED=false` in `gateway.env` |
| Plugin framework | `PLUGINS_ENABLED=false` in `gateway.env` |
| Individual plugin | `mode: "disabled"` in `plugins.yaml` |

After changing values, run `darwin-rebuild switch` to regenerate configs, then restart the gateway.

## Verification

After a rebuild:

```bash
# gateway running
mcpgw-status

# bridges running
mcpgw-bridges

# profile virtual server configured (do not print client tokens)
profile_name="$(profile-router --show-profile)"
jq -r .server_id "$HOME/.local/share/contextforge/profiles/$profile_name.json"
ls -la ~/.local/share/contextforge/gateway-token

# sync servers and register with gateway
contextforge-mcp-sync

# check registered gateways
curl -s http://127.0.0.1:4444/gateways | jq '.[].name'

# print resolved server inventory
contextforge-mcp-sync --print
```

Service logs (darwin) — rotated on each rebuild, kept to ~3 days of output:

```bash
tail ~/Library/Logs/contextforge-gateway.log
tail ~/Library/Logs/contextforge-setup.log
tail ~/Library/Logs/contextforge-bridge.log
```

Service logs (linux) — managed by journald:

```bash
journalctl --user -u contextforge-gateway
journalctl --user -u contextforge-setup
journalctl --user -u contextforge-bridge-supervisor
```

## Disaster recovery

The gateway stores all state in a single SQLite DB (`gateway.db`). If the DB is lost or corrupted (unclean shutdown, disk I/O error, version migration), three things go stale:

1. **Profile virtual servers** — saved IDs no longer exist in the new DB
2. **Gateway registrations** — all registered MCP servers are gone
3. **JWT token** — still valid (minted from a static secret, not stored in DB)

### Automatic recovery (on service restart)

The setup service runs `contextforge-mcp-sync` on every start. Sync registers
missing gateways, discovers tools, recreates missing profile virtual servers,
and atomically replaces their client credentials. The management token remains
valid while the configured signing secret and local administrator identity
remain unchanged.

The setup service runs at boot (`RunAtLoad=true`). Reconnect clients after
recovery so they load the current profile server ID and scoped token.

### Manual recovery (mid-session)

If the DB is lost while the machine is running (no reboot), the setup service won't re-run automatically. Use:

```bash
mcpgw-setup
```

This unconditionally clears stale state, recreates the virtual server and token, and re-runs `contextforge-mcp-sync` to re-register all gateways and associate their tools with the virtual server. One command, full recovery.

### Clean slate

Wipe all state, caches, and logs, then let the next rebuild recreate everything from scratch.

darwin:

```bash
# stop all services
uid="$(id -u)"
launchctl bootout "gui/$uid/com.contextforge.gateway" 2>/dev/null
launchctl bootout "gui/$uid/com.contextforge.bridge-supervisor" 2>/dev/null
launchctl bootout "gui/$uid/com.contextforge.setup" 2>/dev/null
pkill -f mcpgateway 2>/dev/null

# remove state, cache, and logs
rm -rf ~/.local/share/contextforge
rm -rf ~/.cache/contextforge
rm -f ~/Library/Logs/contextforge-*.log

# rebuild — services come back automatically
darwin-rebuild switch --flake .
```

linux:

```bash
# stop all services
systemctl --user stop contextforge-gateway contextforge-bridge-supervisor contextforge-setup

# remove state, cache, and logs
rm -rf ~/.local/share/contextforge
rm -rf ~/.cache/contextforge
journalctl --user --unit='contextforge-*' --rotate && \
journalctl --user --unit='contextforge-*' --vacuum-time=0

# rebuild — services come back automatically
home-manager switch --flake .
```

After the rebuild, the setup service creates a new virtual server and token, and syncs all MCP servers. Verify with `mcpgw-status` and `mcpgw-bridges`.

## Troubleshooting

**`mcpgw-wrapper` stalls or exits with "authentication failed"**
The JWT token is missing or the gateway secret changed. Run `mcpgw-setup` to regenerate it. Check that `~/.local/share/contextforge/gateway-token` exists. The token does not expire.

**`mcpgw-wrapper` exits with "virtual server not configured"**
The setup service hasn't completed yet, or failed. Check setup logs. Run `mcpgw-setup` to repair manually.

**Gateway not reachable**
Check that the gateway service is running and that nothing else is bound to port 4444. On darwin: `launchctl list | grep contextforge`. On linux: `systemctl --user status contextforge-gateway`.

**Bridge not reachable / sync shows "bridge not reachable"**
Check bridge supervisor logs (`~/Library/Logs/contextforge-bridge.log`). Run `mcpgw-bridges` to see per-bridge status. Common causes: missing `mcpgw-bridge.env`, missing env vars, stale process on the bridge port.

**Sync reports missing settings**
Check the variable names in the sync output. Use the [server settings](#server-settings)
file for private values, then run `contextforge-mcp-sync --reconcile`.

**Sync fails with "gateway not healthy"**
The gateway must be running before sync can register servers. Check `mcpgw-status`.

**SQLite disk I/O error / corrupted gateway DB**
The setup service self-heals on restart: it validates the saved UUID against the live gateway and recreates the virtual server + token if the DB was lost. If you need to force a full reset: kill all mcpgateway processes, delete `~/.local/share/contextforge/gateway.db`, restart the gateway service, then run `mcpgw-setup` (which clears stale state, recreates everything, and re-syncs).

**Launchd agents not loading after rebuild**
The post-activation ensure hook handles most cases. If agents are still missing, check `launchctl list | grep contextforge` and manually bootstrap: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.contextforge.gateway.plist`.

**UI shows login page**
The gateway bootstraps with a default admin password. If the DB was created before auth settings were configured, reset it: `sqlite3 ~/.local/share/contextforge/gateway.db "UPDATE email_users SET password_change_required = 0"`. Or delete the DB and restart.
