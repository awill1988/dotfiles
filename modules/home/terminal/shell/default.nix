{
  config,
  pkgs,
  lib,
  ...
}:
with lib;
let
  cfg = config.modules.terminal.shell;
  primaryProfile = config.developer.resolvedProfiles.${config.developer.defaultProfile} or null;
  font_family = config.ext.fonts.monospace_family;

  path-commands = pkgs.writeShellApplication {
    name = "path-commands";
    runtimeInputs = with pkgs; [
      python3
      less
      fzf
    ];
    text = ''
      exec python3 "${./cmds.py}" "$@"
    '';
  };
in
{
  options.modules.terminal.shell = {
    enable = mkOption {
      type = types.bool;
      default = true;
      description = "Enable Zsh, oh-my-zsh, Starship, Alacritty, and shell environment.";
    };
  };

  config = mkIf cfg.enable {
    programs = {
      alacritty = {
        enable = true;
        settings = {
          window = {
            padding.x = 12;
            padding.y = 12;
            dynamic_title = true;
            opacity = 0.9;
            option_as_alt = "Both";
          };
          general = {
            working_directory = "${config.home.homeDirectory}/projects";
            import = [
              "${config.xdg.configHome}/alacritty/current-theme.toml"
            ];
          };
          scrolling.history = 10000;
          keyboard.bindings = [
            {
              key = "Q";
              mods = "Control";
              chars = "\\u0011";
            }
          ];
          terminal.shell = {
            program = "${pkgs.zsh}/bin/zsh";
            args = [ "-l" ];
          };
          font = {
            normal = {
              family = font_family;
              style = "Regular";
            };
            bold = {
              family = font_family;
              style = "Bold";
            };
            italic = {
              family = font_family;
              style = "Italic";
            };
            bold_italic = {
              family = font_family;
              style = "Bold Italic";
            };
          };
        };
      };

      starship = {
        enable = true;
        enableBashIntegration = false;
        enableZshIntegration = true;
      };

      bash = {
        enable = true;
        enableCompletion = true;
        bashrcExtra = ''
          __path_commands_dump_bash() {
            local line rest name val
            while IFS= read -r line; do
              rest="''${line#alias }"
              name="''${rest%%=*}"
              val="''${rest#*=}"
              val="''${val#\'}"
              val="''${val%\'}"
              printf 'alias\0%s\0alias\0%s\0' "$name" "$val"
            done < <(alias -p 2>/dev/null || true)
            while IFS= read -r line; do
              name="''${line##* }"
              [ -n "$name" ] && printf 'function\0%s\0\0\0' "$name"
            done < <(declare -F 2>/dev/null || true)
          }
          __path_commands_interactive() {
            path-commands --shell-state <(__path_commands_dump_bash) "$@"
          }
        '';
      };

      zsh = {
        enable = true;
        enableCompletion = true;
        autosuggestion.enable = true;
        syntaxHighlighting.enable = true;
        completionInit = ''
          autoload bashcompinit && bashcompinit
          autoload -Uz compinit && compinit
          compinit
        '';
        cdpath = [
          "."
          "~"
        ];
        dotDir = "${config.xdg.configHome}/zsh";
        history = {
          size = 50000;
          save = 500000;
          expireDuplicatesFirst = true;
          ignoreDups = true;
          share = true;
          extended = true;
        };
        oh-my-zsh = {
          enable = true;
          extraConfig = ''
            zstyle ':omz:*' aliases no
          '';
          plugins = [
            "sudo"
            "gcloud"
            "rust"
            "docker"
            "pip"
            "command-not-found"
            "npm"
            "history-substring-search"
          ];
        };
        initContent = ''
          if [ -t 0 ]; then
            export GPG_TTY="$(${pkgs.coreutils}/bin/tty 2>/dev/null || true)"
          fi
          export SSH_AUTH_SOCK="''${SSH_AUTH_SOCK:-$(${pkgs.gnupg}/bin/gpgconf --list-dirs agent-ssh-socket 2>/dev/null || true)}"

          if [ -f "$HOME/.local/state/theme/env.zsh" ]; then
            source "$HOME/.local/state/theme/env.zsh"
          fi

          if command -v theme-switch >/dev/null 2>&1; then
            theme-switch sync-host --quiet 2>/dev/null || true
          fi

          TRAPUSR1() {
            if [ -f "$HOME/.local/state/theme/env.zsh" ]; then
              source "$HOME/.local/state/theme/env.zsh"
            fi
            if (( $+functions[zle] )) && [ -n "''${WIDGET:-}" ]; then
              zle reset-prompt 2>/dev/null || true
            fi
          }

          _check_active_theme() {
            local state_dir="$HOME/.local/state/theme"
            if [[ -r "$state_dir/active-theme" && -r "$state_dir/polarity" && -r "$state_dir/env.zsh" ]] &&
               [[ "$(<"$state_dir/active-theme")" != "''${ACTIVE_THEME:-}" || "$(<"$state_dir/polarity")" != "''${THEME_POLARITY:-}" ]]; then
              source "$state_dir/env.zsh"
            fi
          }
          autoload -Uz add-zsh-hook
          add-zsh-hook precmd _check_active_theme

          if [ -t 0 ] && command -v ${pkgs.pass}/bin/pass >/dev/null 2>&1; then
            if [ -n "''${PASSWORD_STORE_DIR:-}" ] && [ ! -f "''${PASSWORD_STORE_DIR}/.gpg-id" ] && [ -n "''${KEY_ID:-}" ]; then
              mkdir -p "''${PASSWORD_STORE_DIR}"
              ${pkgs.pass}/bin/pass init "''${KEY_ID}" || true
            fi
          fi

          function ls() {
            ${pkgs.coreutils}/bin/ls --color=auto --group-directories-first "$@"
          }

          if [[ -n "''${GITHUB_TOKEN:-}" ]]; then
            _codex_nix_token="access-tokens = github.com=''${GITHUB_TOKEN}"
            if [[ -n "''${NIX_CONFIG:-}" ]]; then
              export NIX_CONFIG="$NIX_CONFIG"$'\n'"$_codex_nix_token"
            else
              export NIX_CONFIG="$_codex_nix_token"
            fi
            unset _codex_nix_token
          fi

          if test -f "$HOME/.env"; then
            set -a
            source "$HOME/.env"
            set +a
          fi

          function tf() {
            if [[ -n "''${AWS_PROFILE:-}" ]]; then
              aws-vault exec "''${AWS_PROFILE}" -- tofu "$@"
            else
              tofu "$@"
            fi
          }

          autoload -U promptinit; promptinit

          function git-prune-local() {
            local dry_run=true

            for arg in "$@"; do
              case "$arg" in
                --dry-run)    dry_run=true ;;
                --no-dry-run) dry_run=false ;;
                *)
                  echo "usage: git-prune-local [--dry-run|--no-dry-run]"
                  return 1
                  ;;
              esac
            done

            git fetch --prune

            local branches
            branches="$(git branch -vv | awk '/: gone]/{print $1}')"

            if [[ -z "$branches" ]]; then
              echo "no stale local branches found"
              return 0
            fi

            if [[ "$dry_run" == true ]]; then
              echo "[dry-run] branches that would be deleted:"
              echo "$branches"
              echo ""
              echo "run with --no-dry-run to delete"
            else
              echo "deleting stale local branches:"
              echo "$branches"
              echo "$branches" | xargs git branch -D
            fi
          }

          ${builtins.readFile ./shell-helpers.zsh}
        '';
      };
    };

    home.packages = [
      path-commands
    ];

    home.sessionVariables = {
      XDG_CONFIG_HOME = config.xdg.configHome;
      XDG_DATA_HOME = config.xdg.dataHome;
      XDG_CACHE_HOME = config.xdg.cacheHome;
      PASSWORD_STORE_DIR = "${config.xdg.dataHome}/password-store";
      KEY_ID =
        if primaryProfile != null && primaryProfile.identity.signingKey != null then
          primaryProfile.identity.signingKey
        else
          "";
      LC_CTYPE = "en_US.UTF-8";
      LEDGER_COLOR = "true";
      LESS = "-FRSXM";
      LESSCHARSET = "utf-8";
      EDITOR = "${pkgs.vim}/bin/vim";
      PAGER = "${pkgs.less}/bin/less";
      TERM = "xterm-256color";
      VISUAL = "${pkgs.vim}/bin/vim";
      CLICOLOR = "true";
      LOCAL_BIN = "$HOME/.local/bin";
      GO111MODULE = "on";
      GOPATH = "$HOME/go";
      ANDROID_HOME = if pkgs.stdenv.isDarwin then "$HOME/Library/Android/sdk" else "$HOME/Android/Sdk";
      ANDROID_JAVA_HOME = "${pkgs.jdk.home}";
      ALLOW_NINJA_ENV = "true";
      USE_CCACHE = 1;
      RUSTUP_HOME = "${config.xdg.dataHome}/rustup";
      CARGO_HOME = "${config.xdg.dataHome}/cargo";
      MISE_DATA_DIR = "${config.xdg.dataHome}/mise";
      MISE_CACHE_DIR = "${config.xdg.cacheHome}/mise";
      MISE_STATE_DIR = "${config.xdg.stateHome}/mise";
      CP_HOME_DIR = "${config.xdg.dataHome}/cocoapods";
      AWS_CONFIG_FILE = "${config.xdg.configHome}/aws/config";
      AWS_SHARED_CREDENTIALS_FILE = "${config.xdg.configHome}/aws/credentials";
      AWS_SSO_SESSION_CACHE_DIR = "${config.xdg.cacheHome}/aws/sso/cache";
      AWS_VAULT_PASS_CMD = "${pkgs.pass}/bin/pass";
      PATH = "$LOCAL_BIN:/opt/homebrew/bin:/opt/homebrew/sbin:$GOPATH/bin:$HOME/google-cloud-sdk/bin:$ANDROID_HOME/emulator:$ANDROID_HOME/platform-tools:$PATH:$CARGO_HOME/bin";
    };

    home.shellAliases = {
      cmds = "__path_commands_interactive";
      commands = "__path_commands_interactive";
      ll = "ls -lh";
      l = "ls -lah";
      terraform = "tofu";
      wanip4 = "dig @resolver4.opendns.com myip.opendns.com +short -4";
    };

    home.activation.ensureCryptoDirs = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      set -euo pipefail
      mkdir -p "${config.xdg.dataHome}/gnupg" "${config.xdg.dataHome}/password-store" "${config.xdg.configHome}/gpg"
      chmod 700 "${config.xdg.dataHome}/gnupg" "${config.xdg.dataHome}/password-store" "${config.xdg.configHome}/gpg"
    '';
  };
}
