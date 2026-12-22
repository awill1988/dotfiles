{
  pkgs,
  darwin_config,
  bootstrap_config,
}:
let
  policy = pkgs.writeText "darwin-policy.json" (
    builtins.toJSON {
      firewall = darwin_config.networking.applicationFirewall;
      ssh = darwin_config.services.openssh.enable;
      defaults = {
        inherit (darwin_config.system.defaults)
          LaunchServices
          screensaver
          loginwindow
          SoftwareUpdate
          NSGlobalDomain
          finder
          CustomSystemPreferences
          ;
        dock = builtins.removeAttrs darwin_config.system.defaults.dock [ "expose-group-by-app" ];
      };
      trusted_users = darwin_config.nix.settings.trusted-users;
      bootstrap_trusted_users = bootstrap_config.nix.settings.trusted-users;
      require_signatures = darwin_config.nix.settings.require-sigs;
      optimise_store = darwin_config.nix.optimise.automatic;
      brew_activation = darwin_config.homebrew.onActivation;
      brew_environment = darwin_config.environment.etc."homebrew/brew.env".text;
      user_defaults = darwin_config.system.activationScripts.userDefaults.text;
      system_defaults = darwin_config.system.activationScripts.defaults.text;
      networking = darwin_config.system.activationScripts.networking.text;
      power = darwin_config.system.activationScripts.power.text;
      services = darwin_config.system.activationScripts.launchd.text;
      primary_user = darwin_config.system.primaryUser;
    }
  );
in
pkgs.runCommand "darwin-policy-contracts" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  export PYTHONDONTWRITEBYTECODE=1
  python3 -m unittest discover -s ${../../scripts/darwin-posture} -p 'test_*.py' -v
  python3 ${../../scripts/darwin-posture}/verify_policy.py ${policy}
  python3 ${../../scripts/darwin-posture}/test_generated_policy.py ${policy}
  touch "$out"
''
