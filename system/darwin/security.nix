{ ... }:
{
  services.openssh.enable = false;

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
