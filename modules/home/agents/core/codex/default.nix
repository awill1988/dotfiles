{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.programs.codex;
  codex_config_dir = "${config.xdg.configHome}/codex";
  default_profile_name = config.developer.defaultProfile or null;
  default_profile =
    if
      default_profile_name != null && (config.developer.resolvedProfiles or { }) ? ${default_profile_name}
    then
      config.developer.resolvedProfiles.${default_profile_name}
    else
      null;
  default_codex_home =
    if default_profile != null && (default_profile.agents.codex.enable or true) then
      if default_profile.agents.codex.configDir != null then
        builtins.replaceStrings
          [
            "~/"
            "$HOME/"
            "\${HOME}/"
          ]
          [
            "${config.home.homeDirectory}/"
            "${config.home.homeDirectory}/"
            "${config.home.homeDirectory}/"
          ]
          default_profile.agents.codex.configDir
      else
        "${config.xdg.configHome}/profiles/${default_profile.name}/codex"
    else
      codex_config_dir;
  local_skills_dir = "${config.home.homeDirectory}/.local/share/agent-skills";
  config_source = ./config.toml;
  permsLib = import ../../../../developer/permissions.nix { inherit lib; };
  baseline_permissions =
    if config ? developer && (config.developer.resolvedBaseline or null) != null then
      config.developer.resolvedBaseline.agents.permissions
    else if config ? developer && config.developer ? baseline then
      config.developer.baseline.agents.permissions
    else
      permsLib.defaultPermissions;
  default_rules = permsLib.toCodexRules baseline_permissions;
  codex_wrapper = pkgs.writeShellApplication {
    name = "codex";
    runtimeInputs = with pkgs; [
      coreutils
    ];
    text = ''
      run_codex() {
        if [[ "''${CODEX_DISABLED:-0}" == "1" ]]; then
          echo "codex is disabled in developer profile ''${DEVELOPER_PROFILE:-unknown}" >&2
          exit 1
        fi

        active_config_dir="''${CODEX_HOME:-''${CODEX_CONFIG_DIR:-${default_codex_home}}}"
        export CODEX_HOME="$active_config_dir"
        export CODEX_CONFIG_DIR="$active_config_dir"
        target_dir="$active_config_dir/skills"

        if [[ -d "${local_skills_dir}" ]]; then
          mkdir -p "$target_dir"
          for source in "${local_skills_dir}"/*; do
            [[ -f "$source/SKILL.md" ]] || continue
            target="$target_dir/$(basename "$source")"
            if [[ -e "$target" && ! -L "$target" ]]; then
              echo "preserving unmanaged skill $target" >&2
              continue
            fi
            ln -sfnT "$source" "$target"
          done
        fi

        export CODEX_DISABLE_TELEMETRY=1
        export CODEX_DISABLE_ANALYTICS=1
        export CODEX_DISABLE_FEEDBACK=1
        export CODEX_DISABLE_AUTO_UPDATE=1
        export CODEX_DISABLE_UPDATE_CHECK=1
        export CODEX_DISABLE_ERROR_REPORTING=1
        export CODEX_DISABLE_ANIMATIONS=1
        export OPENAI_LOG=error
        export RUST_BACKTRACE=0
        export GOTELEMETRY=off
        export SENTRY_DSN=""
        export OTEL_SDK_DISABLED=true
        export OTEL_TRACES_EXPORTER=none
        export OTEL_METRICS_EXPORTER=none
        export OTEL_LOGS_EXPORTER=none
        export OTEL_TRACES_SAMPLER=always_off
        export DO_NOT_TRACK=1

        if [[ -r "$active_config_dir/themes/terminal-current.tmTheme" ]]; then
          set -- -c 'tui.theme="terminal-current"' "$@"
        fi

        exec "${cfg.package}/bin/codex" "$@"
      }

      ${lib.optionalString (config.programs.agent-mux.enable or false) ''
        if [[ "''${AGENT_LAUNCH_MODE:-}" != "direct" ]]; then
          if [[ "''${PROFILE_ROUTER_ACTIVE:-0}" != "1" ]]; then
            ${
              if config.developer.profileRouter != null then
                ''
                  # shellcheck disable=SC2016
                  "${config.developer.profileRouter}/bin/profile-router" sh -c '
                    if [ "''${CODEX_DISABLED:-0}" = "1" ]; then
                      echo "codex is disabled in developer profile ''${DEVELOPER_PROFILE:-unknown}" >&2
                      exit 1
                    fi
                  '
                ''
              else
                ''
                  if command -v profile-router >/dev/null 2>&1; then
                    # shellcheck disable=SC2016
                    profile-router sh -c '
                      if [ "''${CODEX_DISABLED:-0}" = "1" ]; then
                        echo "codex is disabled in developer profile ''${DEVELOPER_PROFILE:-unknown}" >&2
                        exit 1
                      fi
                    '
                  fi
                ''
            }
          fi
          exec "${config.programs.agent-mux.package}/bin/agent-mux" exec --name "''${AGENT_MUX_NAME:-codex}" -- "$0" "$@"
        fi
      ''}

      if [[ "''${PROFILE_ROUTER_ACTIVE:-0}" != "1" ]]; then
        export PROFILE_ROUTER_ACTIVE=1
        ${
          if config.developer.profileRouter != null then
            ''exec "${config.developer.profileRouter}/bin/profile-router" "$0" "$@"''
          else
            ''
              if command -v profile-router >/dev/null 2>&1; then
                exec profile-router "$0" "$@"
              fi
            ''
        }
      fi

      unset PROFILE_ROUTER_ACTIVE
      run_codex "$@"
    '';
  };
in
{
  config = lib.mkMerge [
    {
      programs.codex.enable = lib.mkDefault true;
    }
    (lib.mkIf cfg.enable {
      upgrade.targets.codex = pkgs.codex.passthru.upgrade // {
        declaration_paths = [
          "overlays/codex.nix"
          "modules/home/agents/core/codex/default.nix"
          "modules/home/agents/core/codex/config.toml"
        ];
        runtime_config_paths = [
          "~/.config/codex/config.toml"
        ];
        probe = {
          kind = "binary-surface";
          binaries = [
            "codex"
          ];
        };
        policy = {
          release_channel = "stable_only";
          telemetry = "lockdown";
          dev_mode = "safe_auto_enable";
          mutable_config = "prune_stale";
        };
        verification = {
          flake_checks = [
            "developer-profiles"
            "agent-permissions"
            "upgrade-catalog"
          ];
          smoke_commands = [
            "codex --version"
          ];
        };
      };

      programs.codex.package = lib.mkDefault pkgs.codex;
      home.sessionVariables.CODEX_HOME = lib.mkDefault default_codex_home;

      # Keep private skills outside the Nix store. This wrapper materializes them
      # into Codex's native discovery directory at every invocation.
      home.file.".local/bin/codex".source = "${codex_wrapper}/bin/codex";
      home.file.".local/bin/codex-code-mode-host".source = "${cfg.package}/bin/codex-code-mode-host";

      home.activation.ensureCodexConfig = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        set -euo pipefail

        config_target="${codex_config_dir}/config.toml"
        rules_target="${codex_config_dir}/rules/default.rules"

        mkdir -p "${codex_config_dir}/rules"

        # Replace read-only nix store symlinks with writable files managed in user space.
        if [[ -L "$config_target" ]]; then
          rm -f "$config_target"
        fi
        if [[ -L "$rules_target" ]]; then
          rm -f "$rules_target"
        fi

        install -m 600 "${config_source}" "$config_target"
        install -m 600 "${pkgs.writeText "codex-default.rules" default_rules}" "$rules_target"
      '';
    })
  ];
}
