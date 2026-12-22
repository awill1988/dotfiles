{ pkgs, home_manager }:
let
  linux_pkgs = import pkgs.path { system = "x86_64-linux"; };
  home = home_manager.lib.homeManagerConfiguration {
    pkgs = linux_pkgs;
    modules = [
      ../wsl.nix
      {
        home.username = "policy-test";
        home.homeDirectory = "/home/policy-test";
        home.stateVersion = "24.11";
      }
    ];
  };
  custom_activations = builtins.attrNames home.config.home.activation;
  forbidden = builtins.filter (
    name: pkgs.lib.hasInfix "wsl" (pkgs.lib.toLower name)
  ) custom_activations;
in
assert home.config.wsl.network_mode == "mirrored";
assert forbidden == [ ];
assert builtins.all (item: item.assertion) home.config.assertions;
pkgs.runCommand "wsl-policy-check"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.powershell
    ];
  }
  ''
    export HOME="$TMPDIR"
    export DOTNET_CLI_TELEMETRY_OPTOUT=1
    cp -R ${./linux} linux
    python3 -m unittest discover -s linux -v
    pwsh -NoProfile -File ${./windows}/test-policy.ps1
    mkdir "$out"
    ${pkgs.lib.optionalString pkgs.stdenv.isLinux ''
      ln -s ${home.activationPackage} "$out/synthetic-home"
    ''}
    touch "$out/passed"
  ''
