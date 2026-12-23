{ pkgs, home_config }:
let
  pathCommandsPkg =
    pkgs.lib.findSingle (p: (p.pname or p.name or "") == "path-commands")
      (throw "path-commands missing from home.packages")
      (throw "duplicate path-commands in home.packages")
      home_config.home.packages;
  zshInit = home_config.programs.zsh.initContent;
  tmuxExtra = home_config.programs.tmux.extraConfig;
in
assert home_config.home.shellAliases.cmds == "__path_commands_interactive";
assert home_config.home.shellAliases.commands == "__path_commands_interactive";
assert pkgs.lib.hasInfix "__path_commands_dump_zsh" zshInit;
assert pkgs.lib.hasInfix "setw -g remain-on-exit off" tmuxExtra;
assert !(pkgs.lib.hasInfix "remain-on-exit failed" tmuxExtra);
pkgs.runCommand "shell-commands-contracts"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.zsh
      pkgs.coreutils
    ];
    PATH_COMMANDS_BIN = "${pathCommandsPkg}/bin/path-commands";
  }
  ''
    set -euo pipefail
    export PYTHONDONTWRITEBYTECODE=1

    # 1. Run unit test suite
    python3 ${./.}/test_cmds.py -v

    # 2. Verify live Zsh state dump + packaged path-commands integration
    tmpdir="$(mktemp -d)"
    mkdir -p "$tmpdir/bin" "$tmpdir/home"
    cat > "$tmpdir/bin/sample-script" <<'EOF'
    #!/bin/sh
    # Summarize synthetic build artifacts
    echo ok
    EOF
    chmod +x "$tmpdir/bin/sample-script"

    TMP_OUT="$tmpdir" HOME="$tmpdir/home" PATH="$tmpdir/bin:${pathCommandsPkg}/bin:${pkgs.zsh}/bin:${pkgs.coreutils}/bin" \
      zsh -f -c '
        set -euo pipefail
        source "${./shell-helpers.zsh}"
        alias cmds="__path_commands_interactive"
        alias commands="__path_commands_interactive"
        alias gst="git status -sb"
        function single_line_fn() { docker ps --format "{{.Names}}" }
        function _hidden_widget() { return 0 }

        setopt aliases
        eval "cmds --json > \"$TMP_OUT/out.json\""
        eval "commands --stats --no-pager > \"$TMP_OUT/stats.txt\""
      '

    python3 - "$tmpdir/out.json" "$tmpdir/stats.txt" <<'PY'
    import json, pathlib, sys

    payload = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    stats_txt = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")
    by_name_kind = {(c["name"], c["kind"]): c for c in payload["commands"]}

    assert ("cmds", "alias") in by_name_kind
    assert ("commands", "alias") in by_name_kind
    assert ("gst", "alias") in by_name_kind
    assert by_name_kind[("gst", "alias")]["theme"] == "Version Control & Code Review"

    assert ("single_line_fn", "function") in by_name_kind
    fn_entry = by_name_kind[("single_line_fn", "function")]
    assert "docker" in fn_entry["target"], f"Single-line function body truncated: {fn_entry}"
    assert fn_entry["theme"] == "Cloud, Containers & Infrastructure"

    assert ("_hidden_widget", "function") not in by_name_kind
    assert ("sample-script", "shell-script") in by_name_kind
    assert by_name_kind[("sample-script", "shell-script")]["purpose"] == "Summarize synthetic build artifacts"
    assert "Thematic Distribution" in stats_txt
    PY

    touch "$out"
  ''
