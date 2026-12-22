final: prev:
let
  inherit (prev) lib;

  version = "1.6.1";
  base_url = "https://github.com/google-antigravity/antigravity-cli/releases/download/${version}";

  platform_info = {
    aarch64-darwin = {
      url = "${base_url}/agy_cli_mac_arm64.tar.gz";
      hash = "sha256-kwi79gamUah7zjqlVMKarU9OP3zsOvDBsQmadEbfzK8=";
    };
    x86_64-darwin = {
      url = "${base_url}/agy_cli_mac_x64.tar.gz";
      hash = "sha256-CcRYr/1zvOUvsTNr2UeVQB36+iyNutsXbOSN+JBytaI=";
    };
    x86_64-linux = {
      url = "${base_url}/agy_cli_linux_x64.tar.gz";
      hash = "sha256-dz1+a9zUjV1SLgn/oQC1bTJHqV1XD0Gtcv5M5N0vljs=";
    };
    aarch64-linux = {
      url = "${base_url}/agy_cli_linux_arm64.tar.gz";
      hash = "sha256-ylB1redWA1wRHE56lDh+KKpR0H4uun883r1EoBrolao=";
    };
  };

  system = final.stdenv.hostPlatform.system;
  info = platform_info.${system} or (throw "unsupported system for agy: ${system}");

  src = prev.fetchurl {
    url = info.url;
    hash = info.hash;
  };
in
{
  agy = prev.stdenv.mkDerivation {
    pname = "agy";
    inherit version src;

    # The tarball expands to a single top-level file named `antigravity`, not a directory.
    sourceRoot = ".";

    nativeBuildInputs = lib.optionals prev.stdenv.isLinux [ prev.autoPatchelfHook ];

    buildInputs = lib.optionals prev.stdenv.isLinux [
      prev.stdenv.cc.cc.lib
      prev.zlib
    ];

    dontConfigure = true;
    dontBuild = true;
    dontStrip = true;

    installPhase = ''
      runHook preInstall
      install -Dm755 antigravity "$out/bin/agy"
      runHook postInstall
    '';

    passthru.upgrade = {
      display_name = "Google Antigravity CLI";
      purpose = "Primary coding agent orchestrator CLI";
      tags = [
        "agents"
        "ai-agents"
        "agy"
      ];
      update_strategy = "nix-overlay-github";
      pinned_version = version;
      upstream = {
        ecosystem = "github";
        repo = "google-antigravity/antigravity-cli";
        tag_prefix = "";
        changelog_paths = [ "CHANGELOG.md" ];
      };
    };

    meta = {
      description = "Google Antigravity CLI (agy)";
      homepage = "https://antigravity.google";
      license = lib.licenses.unfree;
      platforms = builtins.attrNames platform_info;
      mainProgram = "agy";
    };
  };
}
