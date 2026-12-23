{ pkgs, home_config }:
let
  pathCommandsPkg =
    pkgs.lib.findSingle (p: (p.pname or p.name or "") == "path-commands")
      (throw "path-commands missing from home.packages")
      (throw "duplicate path-commands in home.packages")
      home_config.home.packages;
  zshInit = home_config.programs.zsh.initContent;
  tmuxExtra = home_config.programs.tmux.extraConfig;
  starshipConfig = home_config.xdg.configFile."starship.toml".source;
in
assert home_config.home.shellAliases.cmds == "__path_commands_interactive";
assert home_config.home.shellAliases.commands == "__path_commands_interactive";
assert home_config.home.shellAliases.ll == "ls -lh";
assert home_config.home.shellAliases.l == "ls -lah";
assert !(home_config.home.shellAliases ? aprs);
assert !(home_config.home.shellAliases ? switch-yubikey);
assert pkgs.lib.hasInfix "zstyle ':omz:*' aliases no"
  home_config.programs.zsh.oh-my-zsh.extraConfig;
assert pkgs.lib.hasInfix "__path_commands_dump_zsh" zshInit;
assert !(pkgs.lib.hasInfix "function vid2gif" zshInit);
assert !(pkgs.lib.hasInfix "function trim_history" zshInit);
assert pkgs.lib.hasInfix "setw -g remain-on-exit off" tmuxExtra;
assert !(pkgs.lib.hasInfix "remain-on-exit failed" tmuxExtra);
pkgs.runCommand "shell-commands-contracts"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.zsh
      pkgs.coreutils
      pkgs.git
      pkgs.starship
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

    cat > "$tmpdir/home/.zsh_history" <<'EOF'
    : 1765000000:0;sample-script
    EOF

    TMP_OUT="$tmpdir" HOME="$tmpdir/home" HISTFILE="$tmpdir/home/.zsh_history" PATH="$tmpdir/bin:${pathCommandsPkg}/bin:${pkgs.zsh}/bin:${pkgs.coreutils}/bin" \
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
        eval "cmds --all --json > \"$TMP_OUT/out_all.json\""
        eval "commands --stats --no-pager > \"$TMP_OUT/stats.txt\""
      '

    python3 - "$tmpdir/out.json" "$tmpdir/out_all.json" "$tmpdir/stats.txt" <<'PY'
    import json, pathlib, sys

    payload = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    all_payload = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
    stats_txt = pathlib.Path(sys.argv[3]).read_text(encoding="utf-8")
    by_name_kind = {(c["name"], c["kind"]): c for c in payload["commands"]}

    assert payload["total"] < payload["total_available"], f"expected top-35% filtering: {payload['total']} vs {payload['total_available']}"
    assert payload["top_percent"] == 35.0
    assert all_payload["total"] >= payload["total_available"]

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
    assert by_name_kind[("sample-script", "shell-script")]["hits"] == 1
    assert "Thematic Distribution" in stats_txt
    assert "top 35%" in stats_txt
    PY

    # 3. Verify Starship git_status and cmd_duration spacing across clean, stashed, and dirty states
    repo_dir="$tmpdir/savior"
    mkdir -p "$repo_dir" "$tmpdir/starship-cache"
    git -C "$repo_dir" init -q -b main
    git -C "$repo_dir" config user.email "test@example.com"
    git -C "$repo_dir" config user.name "Test"
    git -C "$repo_dir" commit -q --allow-empty -m "init"

    render_prompt() {
      (
        cd "$repo_dir"
        HOME="$tmpdir/home" \
        STARSHIP_CONFIG="${starshipConfig}" \
        STARSHIP_CACHE="$tmpdir/starship-cache" \
        STARSHIP_SHELL="zsh" \
          starship prompt --terminal-width=120 --status=0 --cmd-duration="$1" --jobs=0
      )
    }

    render_prompt 84908000 > "$tmpdir/prompt_clean.txt"

    echo "stashed" > "$repo_dir/stash.txt"
    git -C "$repo_dir" add stash.txt
    git -C "$repo_dir" stash push -q -m "wip"
    render_prompt 84908000 > "$tmpdir/prompt_stashed.txt"
    render_prompt 0 > "$tmpdir/prompt_stashed_nodur.txt"

    echo "dirty" > "$repo_dir/dirty.txt"
    render_prompt 84908000 > "$tmpdir/prompt_dirty_stashed.txt"

    python3 - "$tmpdir" <<'PY'
    import pathlib, re, sys

    base = pathlib.Path(sys.argv[1])

    def first_line(name: str) -> str:
        raw = (base / name).read_text(encoding="utf-8")
        stripped = re.sub(r"%\{.*?\}", "", raw)
        stripped = re.sub(r"\x1b\[[0-9;]*m", "", stripped).replace("\u200b", "")
        lines = [line for line in stripped.splitlines() if line.strip()]
        return lines[0].strip()

    clean = first_line("prompt_clean.txt")
    stashed = first_line("prompt_stashed.txt")
    stashed_nodur = first_line("prompt_stashed_nodur.txt")
    dirty_stashed = first_line("prompt_dirty_stashed.txt")

    assert clean == "savior main 23h35m8s", f"unexpected clean prompt: {clean!r}"
    assert stashed == "savior main ≡ 23h35m8s", f"unexpected stashed prompt: {stashed!r}"
    assert stashed_nodur == "savior main ≡", f"unexpected stashed no-duration prompt: {stashed_nodur!r}"
    assert dirty_stashed == "savior main* ≡ 23h35m8s", f"unexpected dirty+stashed prompt: {dirty_stashed!r}"
    PY

    touch "$out"
  ''
