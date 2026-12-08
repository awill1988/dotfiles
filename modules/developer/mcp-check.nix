{ pkgs, home_config }:
let
  personalJson = home_config.developer.claudeUserConfigs.personal;
  workJson = home_config.developer.claudeUserConfigs.work;
  failedAssertions = builtins.filter (a: !a.assertion) home_config.assertions;

  verifyScript = pkgs.writeText "verify-claude-mcp.py" ''
    import json
    import pathlib
    import sys

    personal = json.loads(pathlib.Path(sys.argv[1]).read_text())
    work = json.loads(pathlib.Path(sys.argv[2]).read_text())
    failed_assertions = json.loads(sys.argv[3])

    assert failed_assertions == [], f"Unexpected failed Home Manager assertions: {failed_assertions}"

    # 1. Personal profile keeps baseline stdio contextforge entry cleanly
    assert "mcpServers" in personal
    cf = personal["mcpServers"]["contextforge"]
    assert cf == {"command": "mcpgw-wrapper", "args": [], "env": {}}, f"Unexpected contextforge: {cf}"

    # 2. Work profile migrates all 5 remote OAuth servers to native HTTP transport
    expected_http = {
        "atlassian": "https://mcp.atlassian.com/v2/mcp",
        "linear": "https://mcp.linear.app/mcp",
        "posthog": "https://mcp.posthog.com/mcp",
        "sentry": "https://mcp.sentry.dev/mcp",
        "customerio": "https://mcp.customer.io/mcp",
    }
    work_servers = work["mcpServers"]
    for name, url in expected_http.items():
        assert name in work_servers, f"Work profile missing HTTP MCP server {name}"
        entry = work_servers[name]
        assert entry == {"type": "http", "url": url}, (
            f"Expected exact native HTTP config for {name}, got {entry}"
        )
        for forbidden in ("command", "args", "env", "disabledTools"):
            assert forbidden not in entry, f"Cross-transport key {forbidden} leaked into {name}"
        for k, v in entry.items():
            assert v is not None, f"Null key {k} serialized into {name}"

    # 3. Work profile stdio servers remain valid stdio definitions with no HTTP keys
    for stdio_name in ("contextforge", "vanta", "figma", "google-docs", "grafana", "snowflake", "postgres"):
        assert stdio_name in work_servers, f"Work profile missing stdio MCP server {stdio_name}"
        entry = work_servers[stdio_name]
        assert isinstance(entry.get("command"), str) and len(entry["command"]) > 0, (
            f"Invalid stdio command for {stdio_name}: {entry}"
        )
        assert entry["command"] != "mcp-remote-wrapper", f"Obsolete mcp-remote-wrapper still used by {stdio_name}"
        assert isinstance(entry.get("args"), list), f"Missing args list for {stdio_name}"
        assert isinstance(entry.get("env"), dict), f"Missing env dict for {stdio_name}"
        for forbidden in ("url", "headers", "oauth", "disabledTools"):
            assert forbidden not in entry, f"HTTP key {forbidden} leaked into stdio server {stdio_name}"
        for k, v in entry.items():
            assert v is not None, f"Null key {k} serialized into {stdio_name}"

    print("claude-mcp schema check passed")
  '';
in
pkgs.runCommand "claude-mcp-check"
  {
    nativeBuildInputs = [ pkgs.python3 ];
    failedAssertionsJson = builtins.toJSON (map (a: a.message) failedAssertions);
  }
  ''
    python3 "${verifyScript}" "${personalJson}" "${workJson}" "$failedAssertionsJson"
    touch "$out"
  ''
