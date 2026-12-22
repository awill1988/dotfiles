# builds a virtualenv containing mcp-contextforge-gateway
# from a uv.lock pinned in the repo.  replaces runtime `uvx` compilation.
{
  uv2nix,
  pyproject-nix,
  pyproject-build-systems,
}:
final: prev:
let
  inherit (final) lib;

  workspace = uv2nix.lib.workspace.loadWorkspace {
    workspaceRoot = ../modules/home/agents/agent-tools/contextforge/pyproject;
  };

  overlay = workspace.mkPyprojectOverlay { sourcePreference = "wheel"; };

  python = final.python313;

  pythonSet =
    (final.callPackage pyproject-nix.build.packages {
      inherit python;
    }).overrideScope
      (
        lib.composeManyExtensions [
          pyproject-build-systems.overlays.wheel
          overlay
        ]
      );
  gateway_env = pythonSet.mkVirtualEnv "contextforge-gateway-env" {
    mcp-contextforge-gateway = [ ];
    fastmcp-remote = [ ];
  };
in
{
  # install only the real packages, not the dummy contextforge-nix wrapper
  contextforge-gateway-env = gateway_env // {
    passthru = (gateway_env.passthru or { }) // {
      upgrade = {
        display_name = "ContextForge MCP Gateway";
        purpose = "Local MCP aggregation gateway, stdio bridge supervisor, and remote proxy";
        tags = [
          "contextforge"
          "mcp-gateway"
          "mcp"
          "agent-tools"
        ];
        update_strategy = "uv2nix-pyproject";
        pinned_version = pythonSet.mcp-contextforge-gateway.version;
        upstream = {
          ecosystem = "pypi";
          repo = "IBM/mcp-context-forge";
          tag_prefix = "v";
          changelog_paths = [ "CHANGELOG.md" ];
          packages = [
            {
              name = "mcp-contextforge-gateway";
              ecosystem = "pypi";
              pinned_version = pythonSet.mcp-contextforge-gateway.version;
              repo = "IBM/mcp-context-forge";
              tag_prefix = "v";
              changelog_paths = [ "CHANGELOG.md" ];
            }
            {
              name = "fastmcp-remote";
              ecosystem = "pypi";
              pinned_version = pythonSet.fastmcp-remote.version;
              repo = "PrefectHQ/fastmcp";
              tag_prefix = "v";
              changelog_paths = [ "CHANGELOG.md" ];
            }
          ];
        };
      };
    };
  };
}
