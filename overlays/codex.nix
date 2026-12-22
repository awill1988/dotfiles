final: prev:
let
  version = "0.179.0";

  # platform-specific package info
  # upstream switched from bare binary tarballs to complete package bundles in rust-v0.157.0+
  platform_info = {
    aarch64-darwin = {
      suffix = "aarch64-apple-darwin";
      hash = "sha256-9d2vfUYHnAEpyWp/M4qqRXINwB/wwnNUwhHnvu7MkzM=";
    };
    x86_64-darwin = {
      suffix = "x86_64-apple-darwin";
      hash = "sha256-UBDZn/dmQFkigO8amvS3hOp90DW63coDiUvDKJLAP2E=";
    };
    x86_64-linux = {
      suffix = "x86_64-unknown-linux-musl";
      hash = "sha256-QVvdEVKZm21Uw2mG+48Lb88O1t/R/eq28xNyc88es88=";
    };
    aarch64-linux = {
      suffix = "aarch64-unknown-linux-musl";
      hash = "sha256-LgMSSnO9BeMy/KHYK+zNzcBYkOw2KfupGapARL7H0Xk=";
    };
  };

  system = final.stdenv.hostPlatform.system;
  info = platform_info.${system} or (throw "unsupported system: ${system}");

  src = final.fetchurl {
    url = "https://github.com/openai/codex/releases/download/rust-v${version}/codex-package-${info.suffix}.tar.gz";
    hash = info.hash;
  };

in
{
  codex = final.stdenv.mkDerivation {
    pname = "codex";
    inherit version;

    inherit src;
    sourceRoot = ".";
    dontConfigure = true;
    dontBuild = true;

    installPhase = ''
      runHook preInstall
      mkdir -p $out
      cp -R * $out/
      chmod -R u+w $out
      chmod 755 $out/bin/*
      if [ -d $out/codex-path ]; then
        chmod 755 $out/codex-path/*
      fi
      ln -sf bin/codex $out/codex
      runHook postInstall
    '';

    passthru.upgrade = {
      display_name = "OpenAI Codex CLI";
      purpose = "Interactive coding agent CLI";
      tags = [
        "agents"
        "ai-agents"
        "codex"
      ];
      update_strategy = "nix-overlay-github";
      pinned_version = version;
      upstream = {
        ecosystem = "github";
        repo = "openai/codex";
        tag_prefix = "rust-v";
        changelog_paths = [ "CHANGELOG.md" ];
      };
    };

    meta = with final.lib; {
      description = "OpenAI Codex CLI (prebuilt binary)";
      homepage = "https://github.com/openai/codex";
      license = licenses.asl20;
      mainProgram = "codex";
      platforms = [
        "aarch64-darwin"
        "x86_64-darwin"
        "x86_64-linux"
        "aarch64-linux"
      ];
      maintainers = [ ];
    };
  };
}
