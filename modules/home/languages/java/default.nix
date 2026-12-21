{
  config,
  lib,
  pkgs,
  ...
}:
with lib;
let
  cfg = config.modules.languages.java;
in
{
  options.modules.languages.java = {
    enable = mkOption {
      type = types.bool;
      default = true;
      description = "Enable JDK runtime.";
    };
  };

  config = mkIf cfg.enable {
    home.packages = with pkgs; [
      jdk
    ];
  };
}
