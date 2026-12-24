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

    # Work integrations are provided by native organization connectors or the
    # profile-scoped gateway, never duplicated as direct client registrations.
    assert work["mcpServers"] == {"contextforge": cf}, work["mcpServers"]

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
    python3 ${../home/developer}/test_reconcile_claude_mcp.py -v
    touch "$out"
  ''
