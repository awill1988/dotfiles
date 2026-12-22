{ config, ... }:
let
  inherit (config.users.primaryUser) username;
in
{
  imports = [
    ./security.nix
    ./privacy.nix
    ./desktop.nix
    ./posture.nix
  ];

  # nix-darwin now needs a primary user for per-user system defaults
  assertions = [
    {
      assertion = username != null;
      message = "Set users.primaryUser.username so system.primaryUser can be configured.";
    }
  ];

  system.primaryUser = username;

  # Keep the Nix volume out of Spotlight without disabling user-file indexing.
  system.activationScripts.postActivation.text = ''
    touch /nix/.metadata_never_index
    /usr/bin/mdutil -i off -d /nix >/dev/null 2>&1 || true
  '';
}
