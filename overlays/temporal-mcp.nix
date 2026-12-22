final: prev:
let
  version = "0.0.8";

  platform_map = {
    "x86_64-linux" = {
      suffix = "linux_amd64";
      hash = "sha256-k8pkXp6Q3m2RtpqGzNeNUKPuc4wNB55Ouaz+9Cs2x7o=";
    };
    "aarch64-linux" = {
      suffix = "linux_arm64";
      hash = "sha256-OCIVJtKCYPp7UV7zQTjVde9QZ7xiapPaPV+74Uhx+NY=";
    };
    "x86_64-darwin" = {
      suffix = "darwin_amd64";
      hash = "sha256-9IWw3CsR5xZAfB7wr0J7RRx/gs428ntFoDe2QNEIG4g=";
    };
    "aarch64-darwin" = {
      suffix = "darwin_arm64";
      hash = "sha256-d16u7vO1/52UIc02wU+QOvZLPWN+745eNfQjn6YW4Gw=";
    };
  };

  platform =
    platform_map.${final.stdenv.hostPlatform.system}
      or (throw "unsupported platform: ${final.stdenv.hostPlatform.system}");

  src = final.fetchzip {
    url = "https://github.com/temporalio/temporal-mcp/releases/download/v${version}/temporal-mcp_${version}_${platform.suffix}.tar.gz";
    hash = platform.hash;
    stripRoot = false;
  };
in
{
  temporal-mcp = final.stdenv.mkDerivation {
    pname = "temporal-mcp";
    inherit version src;

    dontConfigure = true;
    dontBuild = true;

    installPhase = ''
      runHook preInstall
      install -Dm755 temporal-mcp $out/bin/temporal-mcp
      runHook postInstall
    '';

    passthru.upgrade = {
      display_name = "Temporal MCP Server";
      purpose = "Temporal workflow inspection MCP server";
      tags = [
        "mcp-servers"
        "mcp"
        "agent-tools"
        "temporal-mcp"
      ];
      update_strategy = "nix-overlay-github";
      pinned_version = version;
      upstream = {
        ecosystem = "github";
        repo = "temporalio/temporal-mcp";
        tag_prefix = "v";
        changelog_paths = [ "CHANGELOG.md" ];
      };
    };

    meta = with final.lib; {
      description = "Official Temporal Model Context Protocol (MCP) server";
      homepage = "https://github.com/temporalio/temporal-mcp";
      license = licenses.mit;
      mainProgram = "temporal-mcp";
      platforms = builtins.attrNames platform_map;
      maintainers = [ ];
    };
  };
}
