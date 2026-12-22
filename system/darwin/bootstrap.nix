{
  config,
  lib,
  pkgs,
  ...
}:
{
  # Ordinary daemon access does not require Nix's root-equivalent trusted role.
  # Retain nix-darwin's root-only trusted-users default, including at bootstrap.

  # Add shells installed by nix to /etc/shells file
  environment.shells = with pkgs; [
    bashInteractive
    zsh
  ];

  environment.variables.SHELL = "${pkgs.zsh}/bin/zsh";

  programs.zsh.enable = true;

  system.stateVersion = 5;
}
