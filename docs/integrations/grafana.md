# Grafana MCP via `ava-mcp`

Grafana MCP at your configured `GRAFANA_URL` authenticates through the AWS Verified Access (AVA) perimeter using [`github:awill1988/ava-mcp`](https://github.com/awill1988/ava-mcp) and your Google Workspace session cookie — no client VPN daemon or shared static Grafana service-account token is required.

## Declarative Wiring

`ava-mcp` is installed via the `ava-mcp` flake input in [`flake.nix`](../../flake.nix) and wired into two pathways:

1. **`work` profile direct stdio (`claude-secondary`)** — [`userinfo.nix`](../../userinfo.nix) runs `ava-mcp exec` to harvest or refresh `IDCSessionToken` from Firefox (the configured work browser profile) or `~/.config/ava-mcp/session-cookie`, inject `GRAFANA_EXTRA_HEADERS='{"Cookie":"..."}'`, unset conflicting token env vars, and `exec` `uvx mcp-grafana@2.2.0` with read-only observability flags.
2. **ContextForge HTTP bridge (`port 4459`)** — [`home/config/contextforge/mcp-servers.toml`](../../home/config/contextforge/mcp-servers.toml) runs `ava-mcp exec --watch-cookie` with `AVA_MCP_AUTO_SIGN_IN=0` so background `launchd` never opens unsolicited browser tabs and recycles `mcp-grafana` automatically whenever `~/.config/ava-mcp/session-cookie` rotates or expires.

## Day-to-Day Commands

Inside a directory matched by `profiles.work.pathPrefixes` in `userinfo.nix`, `work` profile environment defaults (`AVA_MCP_PERIMETER`, `AVA_MCP_PROBE_PATH`, `AVA_MCP_FIREFOX_PROFILE`) are active automatically:

```bash
# Check AVA session cookie, matched Firefox profile, and optional Langfuse keys
ava-mcp status \
  --basic-check langfuse-staging:/ops/langfuse/api/public/projects \
  --basic-check langfuse-production:/ops/langfuse/api/public/projects

# Re-authenticate in your matched Firefox profile (foreground or detached)
ava-mcp login
ava-mcp login --detach

# Clear saved AVA session cookie (keeps saved *.basic key files)
ava-mcp logout
```

After refreshing an expired session, reconcile ContextForge if bridge `4459` is in backoff:

```bash
contextforge-mcp-sync
mcpgw-bridges
```

## Troubleshooting

- **`session: expired http 303`**: Your AWS Verified Access `IDCSessionToken` TTL expired. Run `ava-mcp login` (or let an interactive `claude` session trigger background sign-in in Firefox) and complete Google Workspace SSO in the opened tab.
- **`grafana 4459 unreachable` in `mcpgw-bridges`**: Verify `ava-mcp status` shows `session: valid`, then restart or wait for `com.contextforge.bridge-supervisor` (`launchctl kickstart -k gui/$(id -u)/com.contextforge.bridge-supervisor && contextforge-mcp-sync`).
- **404 from Grafana API**: Confirm `GRAFANA_URL` has no trailing slash and matches your configured Grafana endpoint.
