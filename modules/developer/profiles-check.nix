{ pkgs, home_config }:
let
  inherit (pkgs) lib;
  profileRouter = home_config.developer.profileRouter;
  resolved = home_config.developer.resolvedProfiles;

  # Evaluate synthetic inheritance + host override + additive permission scenarios
  evalSynthetic = lib.evalModules {
    modules = [
      ./profiles.nix
      {
        developer = {
          hostName = "macbook-test";
          baseline = {
            identity.fullName = "Test Owner";
            agents.code = "agy";
            agents.permissions.commands.extraAllow = [ "custom-base *" ];
          };
          hosts."macbook-test" = {
            username = "tester";
            system = pkgs.stdenv.hostPlatform.system;
            homeDirectory = "/Users/tester";
            primaryProfile = "personal";
            profileOverrides.child = {
              agents.claude.effortLevel = "high";
              agents.permissions.commands.extraAllow = [ "host-only *" ];
            };
          };
          profiles = {
            personal = { };
            parent_work = {
              agents.code = "claude";
              aws.profile = "work-staging";
              aws.region = "us-west-2";
              agents.claude.enableOrganizationalMcp = true;
              agents.opencode.provider = "anthropic";
              agents.opencode.model = "anthropic/claude-3-7-sonnet";
              agents.permissions = {
                commands = {
                  extraAllow = [ "work-cli *" ];
                  allowedEnvPrefixes.aws = [ "AWS_PROFILE=work-staging" ];
                };
                mcp.extraAllow = [ "linear/*" ];
                filesystem.additionalDirectories = [ "~/.config/work" ];
              };
            };
            child = {
              inherits = "parent_work";
              aws.profile = "work-audit";
              agents.permissions = {
                commands = {
                  extraAllow = [ "audit-cli *" ];
                  allowedEnvPrefixes.aws = [ "AWS_PROFILE=work-audit" ];
                };
                mcp.extraAllow = [ "vanta/*" ];
              };
            };
          };
        };
      }
    ];
  };

  # Exercise the exact resolution pipeline via a minimal Home Manager-compatible shim
  permsLib = import ./permissions.nix { inherit lib; };
  synthCfg = evalSynthetic.config.developer;
  pickNonNull = lhs: rhs: if rhs != null then rhs else lhs;

  resolvedWorkJson = pkgs.writeText "resolved-work-perms.json" (
    builtins.toJSON (permsLib.toClaudePermissions resolved.work.agents.permissions)
  );
  synthRawJson = pkgs.writeText "synthetic-profiles.json" (
    builtins.toJSON {
      parentCode = synthCfg.profiles.parent_work.agents.code;
      childRawCode = synthCfg.profiles.child.agents.code;
      childRawEffort = synthCfg.profiles.child.agents.claude.effortLevel;
      hostOverrideEffort = synthCfg.hosts."macbook-test".profileOverrides.child.agents.claude.effortLevel;
      hostOverrideRawCode = synthCfg.hosts."macbook-test".profileOverrides.child.agents.code;
    }
  );
in
assert
  pickNonNull synthCfg.profiles.parent_work.agents.code synthCfg.profiles.child.agents.code
  == "claude";
assert
  home_config.home.sessionVariables.CODEX_HOME
  == "${home_config.home.homeDirectory}/.config/profiles/personal/codex";
pkgs.runCommand "developer-profiles-contracts"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.bash
      pkgs.git
      pkgs.coreutils
    ];
  }
  ''
    set -euo pipefail
    export PYTHONDONTWRITEBYTECODE=1

    # 1. Verify synthetic submodule null-safety and resolved work permissions
    python3 - "${resolvedWorkJson}" "${synthRawJson}" <<'PY'
    import json, pathlib, sys

    work_perms = json.loads(pathlib.Path(sys.argv[1]).read_text())
    synth = json.loads(pathlib.Path(sys.argv[2]).read_text())

    # Unset fields in child submodule and hostOverrides remain null instead of clobbering parent
    assert synth["parentCode"] == "claude"
    assert synth["childRawCode"] is None, f"Child submodule leaked eager default: {synth['childRawCode']}"
    assert synth["childRawEffort"] is None
    assert synth["hostOverrideEffort"] == "high"
    assert synth["hostOverrideRawCode"] is None

    # Work profile preserves baseline contextforge/* and includes work overrides
    assert "mcp__contextforge__*" in work_perms["allow"]
    assert work_perms.get("additionalDirectories") == ["~/.config/work"]
    assert "Bash(AWS_PROFILE=work-staging aws *)" in work_perms["allow"]
    for rule in work_perms["allow"]:
        assert "=*" not in rule, f"Wildcard env rule leaked into work allow: {rule}"
    PY

    # 2. Verify runtime profile-router CWD routing, folderOverrides, and local.env precedence
    tmphome="$(mktemp -d)"
    export HOME="$(cd "$tmphome" && pwd -P)"
    export XDG_CONFIG_HOME="$HOME/.config"
    unset DEVELOPER_PROFILE AWS_PROFILE AWS_REGION AWS_CONFIG_FILE DRIVE_ACCOUNT SECURITY_AUDIT_ACTIVE

    mkdir -p "$HOME/projects/awill1988/demo"
    mkdir -p "$HOME/projects/work/banking"
    mkdir -p "$HOME/projects/work/security-audit/nested"
    mkdir -p "$HOME/.local/share/linkedin-profile-manager/career/sources/personal"

    mkdir -p "$HOME/projects/yourmood.ai/demo" "$HOME/projects/yourmood" "$HOME/projects/yourmood-ai" "$HOME/projects/work-other"
    ln -s "$HOME/projects/work" "$HOME/work link"
    hook=${home_config.xdg.configFile."profile-router/activate.sh".source}
    direnvrc=${home_config.xdg.configFile."direnv/direnvrc".source}
    export GIT_AUTHOR_NAME="Test Owner"
    ${pkgs.zsh}/bin/zsh -f ${./test-routing.sh} "$hook" "$direnvrc"
    PROMPT_COMMAND="true;" ${pkgs.bash}/bin/bash --noprofile --norc ${./test-routing.sh} "$hook" "$direnvrc"
    ${pkgs.bash}/bin/bash --noprofile --norc -ec '
      PROMPT_COMMAND=(true :)
      source "$1"
      source "$1"
      test "''${PROMPT_COMMAND[*]}" = "true : _dotfiles_check_profile"
    ' bash "$hook"
    (
      cd "$HOME"
      export DEVELOPER_PROFILE=work
      test "$(${profileRouter}/bin/profile-router --show-profile)" = personal
      test "$(${profileRouter}/bin/profile)" = personal
      test "$(${profileRouter}/bin/profile --show)" = personal
      test "$(${profileRouter}/bin/profile --list)" = "$(${profileRouter}/bin/profile-router --list-profiles)"
      ${profileRouter}/bin/profile-router --explain | grep -q '^rule=host default$'
      if ${profileRouter}/bin/profile-router --doctor; then exit 1; fi
      mkdir -p "$XDG_CONFIG_HOME/aws"
      touch "$XDG_CONFIG_HOME/aws/config"
      ${profileRouter}/bin/profile-router --doctor
    )

    out_personal="$(cd "$HOME/projects/awill1988/demo" && "${profileRouter}/bin/profile-router" --show-env)"
    echo "$out_personal" | grep -q '^DEVELOPER_PROFILE=personal$'
    echo "$out_personal" | grep -q '^AWS_PROFILE=personal$'
    echo "$out_personal" | grep -q "^CODEX_HOME=$HOME/.config/profiles/personal/codex$"

    out_projects_root="$(cd "$HOME/projects" && "${profileRouter}/bin/profile-router" --show-env)"
    echo "$out_projects_root" | grep -q '^DEVELOPER_PROFILE=personal$'
    echo "$out_projects_root" | grep -q "^CODEX_HOME=$HOME/.config/profiles/personal/codex$"

    out_yourmoodai="$(cd "$HOME/projects/yourmood.ai/demo" && "${profileRouter}/bin/profile-router" --show-env)"
    echo "$out_yourmoodai" | grep -q '^DEVELOPER_PROFILE=yourmoodai$'
    echo "$out_yourmoodai" | grep -q "^CODEX_HOME=$HOME/.config/codex-secondary$"

    out_work="$(cd "$HOME/projects/work/banking" && "${profileRouter}/bin/profile-router" --show-env)"
    test "$(cd "$HOME/projects/work/banking" && "${profileRouter}/bin/profile")" = work
    test "$(cd "$HOME/projects/work/banking" && "${profileRouter}/bin/profile" printenv DEVELOPER_PROFILE)" = work
    echo "$out_work" | grep -q '^DEVELOPER_PROFILE=work$'
    echo "$out_work" | grep -q '^AWS_PROFILE=work-staging$'
    echo "$out_work" | grep -q '^AWS_REGION=us-west-2$'
    echo "$out_work" | grep -q '^CODEX_HOME=$'
    echo "$out_work" | grep -q '^CODEX_DISABLED=1$'

    # folderOverrides must override AWS_PROFILE and export folder-scoped env vars
    out_audit="$(cd "$HOME/projects/work/security-audit/nested" && "${profileRouter}/bin/profile-router" --show-env)"
    echo "$out_audit" | grep -q '^DEVELOPER_PROFILE=work$'
    echo "$out_audit" | grep -q '^AWS_PROFILE=work-audit-role$'

    audit_var="$(cd "$HOME/projects/work/security-audit/nested" && "${profileRouter}/bin/profile-router" env | grep '^SECURITY_AUDIT_ACTIVE=')"
    [ "$audit_var" = "SECURITY_AUDIT_ACTIVE=1" ]

    # Runtime local.env overrides base profile defaults, while folderOverrides still win in folder scope
    mkdir -p "$XDG_CONFIG_HOME/profiles/work"
    cat > "$XDG_CONFIG_HOME/profiles/work/local.env" <<'EOF'
    AWS_PROFILE=work-observability
    LOCAL_RUNTIME_MARKER=active
    EOF

    out_work_local="$(cd "$HOME/projects/work/banking" && "${profileRouter}/bin/profile-router" --show-env)"
    echo "$out_work_local" | grep -q '^AWS_PROFILE=work-observability$'
    local_marker="$(cd "$HOME/projects/work/banking" && "${profileRouter}/bin/profile-router" env | grep '^LOCAL_RUNTIME_MARKER=')"
    [ "$local_marker" = "LOCAL_RUNTIME_MARKER=active" ]

    out_audit_with_local="$(cd "$HOME/projects/work/security-audit/nested" && "${profileRouter}/bin/profile-router" --show-env)"
    echo "$out_audit_with_local" | grep -q '^AWS_PROFILE=work-audit-role$'

    out_drive="$(cd "$HOME/.local/share/linkedin-profile-manager/career/sources/personal" && "${profileRouter}/bin/profile-router" --show-drive-account)"
    [ "$out_drive" = "owner@example.org" ]

    touch "$out"
  ''
