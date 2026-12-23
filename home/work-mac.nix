{ config, pkgs, ... }:
let
  host = config.developer.hosts.macbook-work;
  work = config.developer.resolvedProfiles.work;
  claude = pkgs.writeShellScriptBin "claude-secondary" ''
    exec ${config.developer.profileRouter}/bin/profile-router claude "$@"
  '';
in
{
  home = {
    inherit (host) username homeDirectory;
    stateVersion = "25.05";
    packages = [
      pkgs.gh
      pkgs.awscli2
      claude
    ];
  };
  programs.zsh.enable = true;
  programs.bash.enable = true;
  programs.git = {
    enable = true;
    settings = {
      user = {
        name = work.identity.fullName;
        email = work.identity.email;
      };
      commit.gpgSign = true;
      gpg.format = "ssh";
    };
  };
}
