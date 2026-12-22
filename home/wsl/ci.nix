let
  lock = builtins.fromJSON (builtins.readFile ../../flake.lock);
  fetch_input = name: builtins.fetchTree lock.nodes.${lock.nodes.root.inputs.${name}}.locked;
  nixpkgs = fetch_input "nixpkgs";
  home_manager.lib = import "${fetch_input "home-manager"}/lib" { inherit (pkgs) lib; };
  pkgs = import nixpkgs { system = builtins.currentSystem; };
in
import ./check.nix { inherit pkgs home_manager; }
