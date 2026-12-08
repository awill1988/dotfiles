{ pkgs, home_config }:
pkgs.runCommand "savior-refresh-contracts"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.git
    ];
    module_manifest = pkgs.writeText "savior-module-contract.json" (
      builtins.toJSON {
        enabled = home_config.programs.savior.enable;
        activation = home_config.home.activation.refreshSavior;
        package = toString home_config.programs.savior.package;
        claude = toString home_config.home.file.".local/bin/claude".source;
        secondary = toString home_config.home.file.".local/bin/claude-secondary".source;
        state_dir = home_config.programs.savior.stateDirectory;
        replacement_strategy = home_config.programs.savior.replacementStrategy;
        replacement = home_config.programs.savior.replacement;
        home_dir = home_config.home.homeDirectory;
        system = pkgs.stdenv.hostPlatform.system;
      }
    );
  }
  ''
    export HOME="$TMPDIR/home"
    mkdir -p "$HOME"
    cp ${./savior.py} savior.py
    cp ${./test_savior.py} test_savior.py
    python3 -m unittest -v test_savior
    python3 ${./verify_module.py} "$module_manifest"
    touch "$out"
  ''
