{
  config,
  lib,
  pkgs,
  ...
}:
let
  posture = pkgs.writeShellApplication {
    name = "darwin-posture";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      exec python3 ${../../scripts/darwin-posture/posture.py} \
        --expected-user ${lib.escapeShellArg config.users.primaryUser.username} "$@"
    '';
  };
in
{
  environment.systemPackages = [ posture ];
}
