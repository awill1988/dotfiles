{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.programs.savior;
  rust = pkgs.rust-bin.stable.latest.default.override {
    extensions = [
      "clippy"
      "rustfmt"
    ];
  };
  build_tools = [
    pkgs.nodejs_24
    rust
    pkgs.stdenv.cc
    pkgs.pkg-config
    pkgs.git
  ];
  settings = pkgs.writeText "savior-settings.json" (
    builtins.toJSON {
      state_dir = cfg.stateDirectory;
      repository = cfg.repository;
      claude = "${pkgs.claude}/bin/claude";
      replacement_strategy = cfg.replacementStrategy;
      replacement = cfg.replacement;
      build_id = builtins.hashString "sha256" (
        lib.makeBinPath build_tools + lib.optionalString pkgs.stdenv.isDarwin (toString pkgs.libiconv)
      );
    }
  );
  refresh_package = pkgs.writeShellApplication {
    name = "savior-refresh";
    runtimeInputs = build_tools ++ [
      pkgs.python3
      pkgs.coreutils
      pkgs.claude
    ];
    text = ''
      ${lib.optionalString pkgs.stdenv.isDarwin ''
        export NIX_LDFLAGS="''${NIX_LDFLAGS:-} -L${lib.getLib pkgs.libiconv}/lib"
        export RUSTFLAGS="''${RUSTFLAGS:-} -L native=${lib.getLib pkgs.libiconv}/lib"
      ''}
      ${lib.optionalString pkgs.stdenv.isLinux ''
        export LD_LIBRARY_PATH="${
          lib.makeLibraryPath [ pkgs.stdenv.cc.cc.lib ]
        }''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
      ''}
      exec ${pkgs.python3}/bin/python3 ${./savior.py} ${settings} "$@"
    '';
  };
  package = pkgs.writeShellApplication {
    name = "savior";
    runtimeInputs = [
      pkgs.nodejs_24
      pkgs.python3
      pkgs.coreutils
    ];
    text = ''
      if [[ "''${1:-}" == refresh ]]; then
        exec ${refresh_package}/bin/savior-refresh "$@"
      fi
      ${lib.optionalString pkgs.stdenv.isLinux ''
        export LD_LIBRARY_PATH="${
          lib.makeLibraryPath [ pkgs.stdenv.cc.cc.lib ]
        }''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
      ''}
      exec ${pkgs.python3}/bin/python3 ${./savior.py} ${settings} "$@"
    '';
  };
in
{
  options.programs.savior = {
    enable = lib.mkEnableOption "Savior development plugin for the routed Claude launchers" // {
      default = config.programs.claude.enable;
    };
    repository = lib.mkOption {
      type = lib.types.str;
      default = "https://github.com/yourmoodai/savior.git";
      description = "Repository whose main branch is refreshed during user activation.";
    };
    stateDirectory = lib.mkOption {
      type = lib.types.str;
      default = "${config.xdg.stateHome}/savior";
      description = "Private writable development builds, receipts, and setup logs.";
    };
    replacementStrategy = lib.mkOption {
      type = lib.types.enum [
        "omit"
        "fixed_phrase"
      ];
      default = "omit";
      description = "Default replacement strategy passed to Savior unless overridden in the environment.";
    };
    replacement = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Optional custom replacement phrase when replacementStrategy is fixed_phrase.";
    };
    package = lib.mkOption {
      type = lib.types.package;
      readOnly = true;
      default = package;
      description = "Savior refresh, status, doctor, and Claude launcher command.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = !(cfg.replacementStrategy == "omit" && cfg.replacement != null);
        message = "programs.savior.replacement cannot be set when programs.savior.replacementStrategy is omit.";
      }
    ];
    home.packages = [ package ];
    home.activation.refreshSavior = lib.hm.dag.entryAfter [ "writeBoundary" "linkGeneration" ] ''
      if ! run ${package}/bin/savior refresh; then
        echo "savior: refresh failed; active build unchanged; run savior refresh to retry" >&2
      fi
    '';
  };
}
