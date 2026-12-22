{
  config,
  lib,
  pkgs,
  ...
}:
let
  defaults = config.system.defaults;
  selected_keys = attrs: builtins.attrNames (lib.filterAttrs (_: value: value != null) attrs);
  manifest = pkgs.writeText "darwin-recovery-manifest.json" (
    builtins.toJSON {
      primary_user = config.users.primaryUser.username;
      preferences = [
        {
          scope = "user";
          domain = "NSGlobalDomain";
          keys = selected_keys defaults.NSGlobalDomain;
        }
        {
          scope = "user";
          domain = "com.apple.LaunchServices";
          keys = selected_keys defaults.LaunchServices;
        }
        {
          scope = "user";
          domain = "com.apple.screensaver";
          keys = selected_keys defaults.screensaver;
        }
        {
          scope = "user";
          domain = "com.apple.finder";
          keys = selected_keys defaults.finder;
        }
        {
          scope = "user";
          domain = "com.apple.dock";
          keys = selected_keys (builtins.removeAttrs defaults.dock [ "expose-group-by-app" ]);
        }
        {
          scope = "system";
          domain = "/Library/Preferences/com.apple.loginwindow";
          keys = selected_keys defaults.loginwindow;
        }
        {
          scope = "system";
          domain = "/Library/Preferences/com.apple.SoftwareUpdate";
          keys = lib.unique (
            (selected_keys defaults.SoftwareUpdate)
            ++ (builtins.attrNames
              defaults.CustomSystemPreferences."/Library/Preferences/com.apple.SoftwareUpdate"
            )
          );
        }
      ];
    }
  );
  posture = pkgs.writeShellApplication {
    name = "darwin-posture";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      exec python3 ${../../scripts/darwin-posture}/posture.py \
        --expected-user ${lib.escapeShellArg config.users.primaryUser.username} "$@"
    '';
  };
  recovery = pkgs.writeShellApplication {
    name = "darwin-policy-recovery";
    runtimeInputs = [
      pkgs.python3
      pkgs.nix
      pkgs.coreutils
    ];
    text = ''
      recovery_executable="$(realpath "$0")"
      exec python3 ${../../scripts/darwin-posture}/recovery.py \
        --manifest ${manifest} \
        --recovery-package "''${recovery_executable%/bin/*}" "$@"
    '';
  };
in
{
  environment.systemPackages = [
    posture
    recovery
  ];
}
