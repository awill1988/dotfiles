{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (lib) mkIf mkOption types;
  cfg = config.programs.agent-mux;

  launch_mode_type = types.enum [
    "mux"
    "workspace"
    "ide"
    "nvim"
    "direct"
  ];

  rendered_script =
    builtins.replaceStrings
      [
        "@DEFAULT_MODE@"
        "@NVIM_SPLIT_PERCENT@"
        "@SHELL_SPLIT_PERCENT@"
        "@SHELL_BIN@"
        "@NVIM_BIN@"
      ]
      [
        cfg.default_mode
        (toString cfg.nvim_split_percent)
        (toString cfg.shell_split_percent)
        "${pkgs.zsh}/bin/zsh"
        "${pkgs.neovim}/bin/nvim"
      ]
      (builtins.readFile ./agent_mux.sh);

  agent_mux_pkg = pkgs.writeShellApplication {
    name = "agent-mux";
    runtimeInputs = with pkgs; [
      coreutils
      gnused
      tmux
      neovim
      zsh
    ];
    text = rendered_script;
  };

  ws_pkg = pkgs.writeShellApplication {
    name = "ws";
    runtimeInputs = [
      pkgs.coreutils
      agent_mux_pkg
    ];
    text = ''
      target_dir="."
      agent_name=""

      if [ $# -gt 0 ] && [ -d "$1" ]; then
        target_dir="$1"
        shift
      fi

      cd "$target_dir"

      if [ $# -gt 0 ] && command -v "$1" >/dev/null 2>&1; then
        agent_name="$1"
        shift
      else
        if command -v profile-router >/dev/null 2>&1; then
          # shellcheck disable=SC2016
          agent_name="$(profile-router sh -c 'printf "%s" "''${CODE_AGENT:-}"' 2>/dev/null || true)"
        fi
        [ -n "$agent_name" ] || agent_name="''${CODE_AGENT:-agy}"
      fi

      candidate="$HOME/.local/bin/$agent_name"
      if [ -x "$candidate" ]; then
        export AGENT_LAUNCH_MODE="workspace"
        exec "$candidate" "$@"
      fi

      exec "${agent_mux_pkg}/bin/agent-mux" exec --name "$agent_name" --mode workspace -- "$agent_name" "$@"
    '';
  };
in
{
  options.programs.agent-mux = {
    enable = mkOption {
      type = types.bool;
      default = true;
      description = "Enable universal tmux and Neovim breakout harness for interactive agent CLIs.";
    };

    package = mkOption {
      type = types.package;
      default = agent_mux_pkg;
      readOnly = true;
      description = "Resolved agent-mux package.";
    };

    default_mode = mkOption {
      type = launch_mode_type;
      default = "mux";
      description = "Default interactive launch mode for wrapped agent CLIs.";
    };

    nvim_split_percent = mkOption {
      type = types.ints.between 20 80;
      default = 60;
      description = "Width percentage allocated to the left Neovim pane in workspace mode.";
    };

    shell_split_percent = mkOption {
      type = types.ints.between 15 60;
      default = 25;
      description = "Height percentage allocated to the bottom shell drawer.";
    };
  };

  config = mkIf cfg.enable {
    home.packages = [
      agent_mux_pkg
      ws_pkg
    ];
  };
}
