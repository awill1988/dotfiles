{
  config,
  lib,
  pkgs,
  ...
}:
with lib;
let
  cfg = config.modules.agents.agent-tools;

  # snowflake mcp service config (enables query_manager for sql execution)
  # alter: true allows ALTER SESSION; command: true allows EXPLAIN; describe/show allow schema inspection
  snowflake_mcp_config = pkgs.writeText "snowflake-mcp-config.yaml" ''
    sql_statement_permissions:
      - select: true
      - describe: true
      - show: true
      - command: true
      - alter: true
    other_services:
      query_manager: true
  '';

  harness2_pkg =
    if (config.programs.agent-mux.enable or false) then
      pkgs.writeShellApplication {
        name = "harness2";
        text = ''
          exec "${config.programs.agent-mux.package}/bin/agent-mux" exec --name harness2 -- "${pkgs.harness2}/bin/harness2" "$@"
        '';
      }
    else
      pkgs.harness2;
in
{
  imports = [
    ./contextforge
    ./blender-mcp
    ./drive-mcp
  ];

  options.modules.agents.agent-tools = {
    enable = mkOption {
      type = types.bool;
      default = true;
      description = "Enable agent MCP tools, sidecars, and gateway infrastructure.";
    };
    enableDrawioMcp = mkOption {
      type = types.bool;
      default = true;
      description = "Install drawio-mcp tool.";
    };
    enableFivetranMcp = mkOption {
      type = types.bool;
      default = true;
      description = "Install fivetran-mcp-server tool.";
    };
    enableGithubMcp = mkOption {
      type = types.bool;
      default = true;
      description = "Install github-mcp-server tool.";
    };
    enableHarness2 = mkOption {
      type = types.bool;
      default = true;
      description = "Install harness2 recursive agent harnessing CLI tools.";
    };
  };

  config = mkIf cfg.enable {
    programs.contextforge.enable = true;
    programs.blender-mcp = {
      enable = true;
      blenderAddonVersions = [ ];
    };
    programs.drive-mcp.enable = true;

    xdg.configFile."mcp/snowflake-mcp-config.yaml" = {
      source = snowflake_mcp_config;
      force = true;
    };

    home.packages =
      (optional cfg.enableDrawioMcp pkgs.drawio-mcp)
      ++ (optional cfg.enableFivetranMcp pkgs.fivetran-mcp-server)
      ++ (optional cfg.enableGithubMcp pkgs.github-mcp-server)
      ++ (optional cfg.enableHarness2 harness2_pkg);

    upgrade.targets =
      (optionalAttrs cfg.enableDrawioMcp {
        drawio-mcp = pkgs.drawio-mcp.passthru.upgrade // {
          declaration_paths = [
            "overlays/drawio-mcp.nix"
            "modules/home/agents/agent-tools/default.nix"
            "home/config/contextforge/mcp-servers.toml"
          ];
          probe = {
            kind = "cli-help";
            binaries = [ "drawio-mcp" ];
          };
          verification.flake_checks = [ "upgrade-catalog" ];
        };
      })
      // (optionalAttrs cfg.enableGithubMcp {
        github-mcp-server = pkgs.github-mcp-server.passthru.upgrade // {
          declaration_paths = [
            "overlays/github-mcp-server.nix"
            "modules/home/agents/agent-tools/default.nix"
            "home/config/contextforge/mcp-servers.toml"
          ];
          probe = {
            kind = "cli-help";
            binaries = [ "github-mcp-server" ];
          };
          verification.flake_checks = [ "upgrade-catalog" ];
        };
      })
      // (optionalAttrs cfg.enableFivetranMcp {
        fivetran-mcp-server = pkgs.fivetran-mcp-server.passthru.upgrade // {
          declaration_paths = [
            "overlays/fivetran-mcp-server.nix"
            "modules/home/agents/agent-tools/default.nix"
          ];
          probe = {
            kind = "none";
            binaries = [ "fivetran-mcp-server" ];
          };
          verification.flake_checks = [ "upgrade-catalog" ];
        };
      })
      // {
        temporal-mcp = pkgs.temporal-mcp.passthru.upgrade // {
          declaration_paths = [
            "overlays/temporal-mcp.nix"
            "modules/home/agents/agent-tools/contextforge/default.nix"
          ];
          probe = {
            kind = "cli-help";
            binaries = [ "temporal-mcp" ];
          };
          verification.flake_checks = [ "upgrade-catalog" ];
        };
        blender-mcp = pkgs.blender-mcp.passthru.upgrade // {
          declaration_paths = [
            "overlays/blender-mcp.nix"
            "modules/home/agents/agent-tools/blender-mcp/default.nix"
          ];
          probe = {
            kind = "none";
            binaries = [ "blender-mcp" ];
          };
          verification.flake_checks = [ "upgrade-catalog" ];
        };
      };
  };
}
