let
  lock = builtins.fromJSON (builtins.readFile ../../flake.lock);
  fetch_input = name: builtins.fetchTree lock.nodes.${lock.nodes.root.inputs.${name}}.locked;
  nixpkgs = fetch_input "nixpkgs";
  darwin = fetch_input "darwin";
  pkgs = import nixpkgs { system = builtins.currentSystem; };
  evaluate =
    modules:
    import "${darwin}/eval-config.nix" {
      inherit (pkgs) lib;
      modules = modules ++ [
        {
          nixpkgs.pkgs = pkgs;
          nixpkgs.source = nixpkgs;
        }
      ];
    };
  bootstrap = evaluate [
    ./bootstrap.nix
    ../../system/common.nix
  ];
  host = evaluate [
    ./bootstrap.nix
    ./system.nix
    ./homebrew.nix
    ../../system/common.nix
    ../../modules/users.nix
    { users.primaryUser.username = "policy-test"; }
  ];
in
import ./check.nix {
  inherit pkgs;
  darwin_config = host.config;
  bootstrap_config = bootstrap.config;
}
