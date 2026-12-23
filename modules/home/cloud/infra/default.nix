{
  config,
  lib,
  pkgs,
  ...
}:
with lib;
let
  cfg = config.modules.cloud.infra;
in
{
  options.modules.cloud.infra = {
    enable = mkOption {
      type = types.bool;
      default = true;
      description = "Enable cloud infrastructure, database, container management, and API tooling.";
    };
  };

  config = mkIf cfg.enable {
    home.packages =
      with pkgs;
      [
        pkgs-unstable.opentofu
        lazydocker
        sqlite
        mariadb.client
        postgresql
        protobuf
        openssl
      ]
      ++ optionals pkgs.stdenv.isLinux [ onnxruntime ];
  };
}
