{
  config,
  lib,
  pkgs,
  ...
}:
let
  permsLib = import ../../../../developer/permissions.nix { inherit lib; };
  cfg = config.programs.agy;
  home_dir = config.home.homeDirectory;
  agy_home = "${config.xdg.configHome}/antigravity";
  agy_restricted_home = "${config.xdg.configHome}/antigravity-restricted";

  # Unrestricted: Standard peer suite
  primary_settings_src = pkgs.writeText "agy-settings-primary.json" (
    builtins.toJSON {
      agentEcosystem = {
        orchestrator = "agy";
        peers = [
          {
            name = "claude";
            bin = "claude";
            enabled = true;
          }
          {
            name = "codex";
            bin = "codex";
            enabled = true;
          }
        ];
      };
      privacy = {
        enableTelemetry = false;
        interactionCollection = "off";
        usageStatisticsEnabled = false;
        telemetry = false;
      };
      general = {
        enableAutoUpdate = false;
        enableNotifications = false;
      };
      ui = {
        enableAnimations = false;
        showSpinner = false;
        seasonalThemes = false;
      };
      usageIndicators = [ "context" ];
      agentMode = "plan";
      colorScheme = "terminal-current";
      model = "Gemini 4 Carbon (Medium)";
      permissions = permsLib.toAgyPermissions (
        if config ? developer && (config.developer.resolvedBaseline or null) != null then
          config.developer.resolvedBaseline.agents.permissions
        else if config ? developer && config.developer ? baseline then
          config.developer.baseline.agents.permissions
        else
          permsLib.defaultPermissions
      );
      mcpServers = {
        contextforge = {
          command = "mcpgw-wrapper";
        };
      };
    }
  );

  # Restricted (Arro): Claude Secondary ONLY
  restricted_settings_src = pkgs.writeText "agy-settings-restricted.json" (
    builtins.toJSON {
      agentEcosystem = {
        orchestrator = "agy";
        peers = [
          {
            name = "claude-secondary";
            bin = "claude-secondary";
            enabled = true;
          }
        ];
      };
      privacy = {
        enableTelemetry = false;
        interactionCollection = "off";
        usageStatisticsEnabled = false;
        telemetry = false;
      };
      general = {
        enableAutoUpdate = false;
        enableNotifications = false;
      };
      ui = {
        enableAnimations = false;
        showSpinner = false;
        seasonalThemes = false;
      };
      usageIndicators = [ "context" ];
      agentMode = "plan";
      colorScheme = "terminal-current";
      model = "Gemini 4 Carbon (Medium)";
      permissions = permsLib.toAgyPermissions (
        if config ? developer && config.developer.resolvedProfiles ? work then
          config.developer.resolvedProfiles.work.agents.permissions
        else if config ? developer && config.developer.profiles ? work then
          config.developer.profiles.work.agents.permissions
        else
          permsLib.defaultPermissions
      );
      mcpServers = {
        contextforge = {
          command = "mcpgw-wrapper";
        };
      };
    }
  );

  agy_settings_reset = pkgs.writeShellScriptBin "agy-settings-reset" ''
    set -euo pipefail

    usage() {
      echo "usage: agy-settings-reset [primary|restricted|all]" >&2
      exit 2
    }

    reset_settings() {
      local source="$1"
      local target="$2"
      local backup

      mkdir -p "$(dirname "$target")"

      if [[ -e "$target" || -L "$target" ]]; then
        backup="''${target}.backup-$(${pkgs.coreutils}/bin/date +%Y%m%d%H%M%S)"
        ${pkgs.coreutils}/bin/cp -L --preserve=mode "$target" "$backup"
        echo "backed up $target to $backup"
      fi

      ${pkgs.coreutils}/bin/install -m 600 "$source" "$target"
      echo "reset $target"
    }

    case "''${1:-all}" in
      primary)
        reset_settings "${primary_settings_src}" "${agy_home}/settings.json"
        ;;
      restricted)
        reset_settings "${restricted_settings_src}" "${agy_restricted_home}/settings.json"
        ;;
      all)
        reset_settings "${primary_settings_src}" "${agy_home}/settings.json"
        reset_settings "${restricted_settings_src}" "${agy_restricted_home}/settings.json"
        ;;
      *)
        usage
        ;;
    esac
  '';

  # The Identity-Routing Wrapper
  agy_wrapper = pkgs.writeShellScriptBin "agy" ''
    set -euo pipefail

    # Privacy Lockdown (Mandatory Dark Mode)
    export AGY_TELEMETRY_ENABLED=false
    export AGY_TELEMETRY_DISABLED=1
    export ANTIGRAVITY_TELEMETRY_ENABLED=false
    export ANTIGRAVITY_DATA_COLLECTION=opt-out
    export GEMINI_TELEMETRY_ENABLED=false
    export GEMINI_TELEMETRY_LOG_PROMPTS=false
    export GOTELEMETRY=off
    export AGY_CLI_DISABLE_TELEMETRY=true
    export AGY_CLI_DISABLE_UPDATE_CHECK=true
    export AGY_CLI_DISABLE_AUTO_UPDATE=true
    export AGY_DISABLE_AUTO_UPDATE=1
    export AGY_NO_UPDATE_NOTIFIER=1
    export NO_UPDATE_NOTIFIER=1
    export GOOGLE_CLOUD_SDK_TELEMETRY_DISABLED=1
    export CLOUDSDK_CORE_DISABLE_USAGE_REPORTING=true
    export NEXT_TELEMETRY_DISABLED=1
    export ANTIGRAVITY_SENTRY_SAMPLE_RATE=0
    export PROFILING_TELEMETRY_SAMPLE_RATE=0
    export SENTRY_DSN=""
    export AGY_UI_ANIMATIONS_DISABLED=true
    export AGY_CLI_FAST_PROMPT_EDITOR=true
    export OTEL_SDK_DISABLED=true
    export OTEL_TRACES_EXPORTER=none
    export OTEL_METRICS_EXPORTER=none
    export OTEL_LOGS_EXPORTER=none
    export DO_NOT_TRACK=1
    export CASCADE_DEFAULT_MODEL_OVERRIDE="gemini-4-carbon-medium"

    run_agy() {
      if [ -n "''${AGY_CONFIG_DIR:-}" ] && [ -f "''${AGY_CONFIG_DIR}/settings.json" ]; then
        target="${home_dir}/.gemini/antigravity-cli/settings.json"
        mkdir -p "$(dirname "$target")"
        if [ ! -f "$target" ]; then
          ${pkgs.coreutils}/bin/install -m 600 "''${AGY_CONFIG_DIR}/settings.json" "$target"
        else
          ${pkgs.jq}/bin/jq -s '
            .[0] as $target | .[1] as $source | ($target * $source)
            | .permissions = $source.permissions
          ' "$target" "''${AGY_CONFIG_DIR}/settings.json" > "$target.tmp"
          ${pkgs.coreutils}/bin/chmod 600 "$target.tmp"
          ${pkgs.coreutils}/bin/mv "$target.tmp" "$target"
        fi
      fi
      exec "${cfg.package}/bin/agy" "$@"
    }

    ${lib.optionalString (config.programs.agent-mux.enable or false) ''
      if [[ "''${AGENT_LAUNCH_MODE:-}" != "direct" ]]; then
        if [[ "''${PROFILE_ROUTER_ACTIVE:-0}" != "1" ]]; then
          ${
            if config.developer.profileRouter != null then
              ''"${config.developer.profileRouter}/bin/profile-router" --show-profile >/dev/null''
            else
              ''
                if command -v profile-router >/dev/null 2>&1; then
                  profile-router --show-profile >/dev/null
                fi
              ''
          }
        fi
        exec "${config.programs.agent-mux.package}/bin/agent-mux" exec --name "''${AGENT_MUX_NAME:-agy}" -- "$0" "$@"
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
    run_agy "$@"
  '';
in
{
  options.programs.agy = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Enable Antigravity CLI (agy)";
    };
    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.agy;
      description = "Antigravity CLI package to install.";
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [
      agy_wrapper
      agy_settings_reset
    ];

    # Primary and restricted settings are mutable runtime state: AGY updates them
    # through /config and peer toggles. Activation seeds them from the Nix store
    # if absent, and migrates any pre-existing read-only symlink to a writable file.
    home.activation.ensureAgyConfig = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      seed_agy_settings() {
        local source="$1"
        local target="$2"

        mkdir -p "$(dirname "$target")"

        # Migrate the previous Home Manager symlink to a writable runtime file.
        if [[ -L "$target" ]]; then
          rm -f "$target"
        fi

        # Install or refresh settings if target does not exist or merge with source
        if [[ ! -e "$target" ]]; then
          install -m 600 "$source" "$target"
        else
          ${pkgs.jq}/bin/jq -s '
            .[0] as $target | .[1] as $source | ($target * $source)
            | .permissions = $source.permissions
          ' "$target" "$source" > "$target.tmp"
          chmod 600 "$target.tmp"
          mv "$target.tmp" "$target"
        fi
      }

      seed_agy_settings "${primary_settings_src}" "${agy_home}/settings.json"
      seed_agy_settings "${restricted_settings_src}" "${agy_restricted_home}/settings.json"
      seed_agy_settings "${primary_settings_src}" "${home_dir}/.gemini/antigravity-cli/settings.json"
    '';

    home.sessionVariables = {
      ANTIGRAVITY_AGENT = "1";
      AGY_MISSION_CONTROL = "1";
      CASCADE_DEFAULT_MODEL_OVERRIDE = "gemini-4-carbon-medium";
    };

    upgrade.targets.agy = pkgs.agy.passthru.upgrade // {
      declaration_paths = [
        "overlays/agy.nix"
        "modules/home/agents/core/agy/default.nix"
      ];
      runtime_config_paths = [
        "~/.config/antigravity/settings.json"
        "~/.config/antigravity-restricted/settings.json"
        "~/.gemini/antigravity-cli/settings.json"
      ];
      probe = {
        kind = "binary-surface";
        binaries = [
          "agy"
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
          "agy --version"
        ];
      };
    };

    programs.zsh.shellAliases = {
      gemini = "agy";
    };
  };
}
