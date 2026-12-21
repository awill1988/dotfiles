{
  config,
  lib,
  pkgs,
  ...
}:
with lib;
let
  cfg = config.modules.security.audit;
  default_repo = "${config.home.homeDirectory}/projects/awill1988/dotfiles";
  flake_audit_pkg = pkgs.writeShellApplication {
    name = "flake-audit";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      has_repo=0
      for arg in "$@"; do
        case "$arg" in
          --repo|--repo=*) has_repo=1 ;;
        esac
      done
      if [[ "$has_repo" -eq 0 && ! -f "$PWD/flake.nix" && -f "${default_repo}/flake.nix" ]]; then
        exec python3 "${../../../../scripts/flake-audit/flake_audit.py}" --repo "${default_repo}" "$@"
      fi
      exec python3 "${../../../../scripts/flake-audit/flake_audit.py}" "$@"
    '';
  };
in
{
  options.modules.security.audit = {
    enable = mkOption {
      type = types.bool;
      default = true;
      description = "Enable auditing and secret scanning tools.";
    };
    enableTrufflehog = mkOption {
      type = types.bool;
      default = true;
      description = "Install trufflehog secret scanner.";
    };
    enableNiro = mkOption {
      type = types.bool;
      default = true;
      description = "Install Niro CLI tool.";
    };
    enableFlakeAudit = mkOption {
      type = types.bool;
      default = true;
      description = "Install flake-audit shell-history and package bloat auditing tool.";
    };
  };

  config = mkIf cfg.enable {
    home.packages =
      (optional cfg.enableTrufflehog pkgs.trufflehog)
      ++ (optional cfg.enableNiro pkgs.niro)
      ++ (optional cfg.enableFlakeAudit flake_audit_pkg);

    home.sessionVariables = mkIf cfg.enableNiro {
      NIRO_STATE_ROOT = mkDefault "${config.xdg.configHome}/niro";
      NIRO_HARNESS = mkDefault "harness2";
      NIRO_OFFLINE = mkDefault "1";
      NIRO_PROVIDER = mkDefault "openai";
      OPENAI_API_BASE = mkDefault "http://127.0.0.1:11434/v1";
      OPENAI_API_KEY = mkDefault "ollama";
      NIRO_MODEL = mkDefault "qwen2.5-coder:32b";
      HARNESS2_SOLVER_MODEL = mkDefault "ollama/qwen2.5-coder:32b";
      HARNESS2_IMPROVER_MODEL = mkDefault "ollama/qwen2.5-coder:32b";
      HARNESS2_JUDGE_MODEL = mkDefault "ollama/qwen2.5-coder:32b";
      HARNESS2_JUDGE_BASE_URL = mkDefault "http://127.0.0.1:11434/v1";
      HARNESS2_JUDGE_API_KEY = mkDefault "ollama";
    };

    home.shellAliases = mkIf cfg.enableNiro {
      niro = "NIRO_HARNESS=harness2 NIRO_OFFLINE=1 niro";
    };
  };
}
