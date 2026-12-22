{ lib, pkgs, ... }:
{
  services.openssh.enable = false;

  # Make the disabled override explicit even when Remote Login was already off.
  system.activationScripts.launchd.text = lib.mkAfter ''
    ${pkgs.python3}/bin/python3 ${../../scripts/darwin-posture}/native.py disable-ssh
  '';

  # Apply the same finite display-idle interval on every power source.
  system.activationScripts.power.text = lib.mkAfter ''
    /usr/bin/pmset -a displaysleep 5
  '';

  security.pam.services.sudo_local = {
    touchIdAuth = true;
    reattach = true; # support Touch ID from tmux and screen sessions
  };

  # Keep application exceptions available for device and LAN development.
  # Downloaded signatures alone do not grant inbound network access.
  networking.applicationFirewall = {
    enable = true;
    enableStealthMode = true;
    blockAllIncoming = false;
    allowSigned = true;
    allowSignedApp = false;
  };

  system.defaults = {
    SoftwareUpdate.AutomaticallyInstallMacOSUpdates = true;
    CustomSystemPreferences."/Library/Preferences/com.apple.SoftwareUpdate" = {
      AutomaticCheckEnabled = true;
      AutomaticDownload = true;
      ConfigDataInstall = true;
      CriticalUpdateInstall = true;
    };
    LaunchServices.LSQuarantine = true;
    finder.FXEnableExtensionChangeWarning = true;
    screensaver = {
      askForPassword = true;
      askForPasswordDelay = 0;
    };
    loginwindow = {
      GuestEnabled = false;
      DisableConsoleAccess = true;
    };
  };
}
