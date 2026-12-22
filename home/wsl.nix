{
  config,
  pkgs,
  lib,
  ...
}:
let
  cfg = config.wsl;
  unit = pkgs.writeText "pcscd-wsl.service" ''
    [Unit]
    Description=pcscd for the Debian WSL smart-card workflow
    After=multi-user.target

    [Service]
    Type=simple
    Environment=PCSCLITE_HP_DROPDIR=${pkgs.ccid}/pcsc/drivers
    ExecStart=${pkgs.pcsclite}/bin/pcscd --foreground
    Restart=on-failure
    RestartSec=5

    [Install]
    WantedBy=multi-user.target
  '';
  manifest = pkgs.writeText "wsl-policy.json" (
    builtins.toJSON {
      username = config.home.username;
      home_directory = config.home.homeDirectory;
      network_mode = cfg.network_mode;
      resource_budget = "windows-first";
      unit_source = unit;
    }
  );
  bundle = pkgs.runCommand "wsl-windows-bundle" { } ''
    mkdir -p "$out"
    cp ${./wsl/windows}/* "$out/"
    cp ${manifest} "$out/policy.json"
    cp -RL ${pkgs.nerd-fonts.sauce-code-pro}/share/fonts "$out/fonts"
  '';
  system_tool = pkgs.writeShellApplication {
    name = "wsl-system";
    runtimeInputs = [
      pkgs.python3
      pkgs.nix
      pkgs.iproute2
    ];
    text = ''
      exec python3 ${./wsl/linux}/system.py --manifest ${manifest} "$@"
    '';
  };
  posture = pkgs.writeShellApplication {
    name = "wsl-posture";
    runtimeInputs = [
      pkgs.python3
      pkgs.iproute2
    ];
    text = ''
      exec python3 ${./wsl/linux}/system.py --manifest ${manifest} inspect "$@"
    '';
  };
  host_tool = pkgs.writeShellApplication {
    name = "wsl-host";
    runtimeInputs = [
      pkgs.wslu
      pkgs.coreutils
    ];
    text = ''
      if [ -z "''${WSL_DISTRO_NAME:-}" ]; then
        echo "wsl-host requires an explicit WSL distribution context" >&2
        exit 2
      fi
      powershell_path="$(command -v powershell.exe)" || {
        echo "windows powershell is unavailable; check WSL interoperability" >&2
        exit 2
      }
      host_script="$(wslpath -w ${bundle}/host.ps1)"
      exec "$powershell_path" -NoProfile -NonInteractive -File "$host_script" \
        -DistroName "$WSL_DISTRO_NAME" -NetworkMode ${lib.escapeShellArg cfg.network_mode} "$@"
    '';
  };
in
{
  options.wsl.network_mode = lib.mkOption {
    type = lib.types.enum [
      "mirrored"
      "nat"
    ];
    default = "mirrored";
    description = "explicit Windows WSL networking profile";
  };

  config = {
    assertions = [
      {
        assertion = pkgs.stdenv.isLinux;
        message = "the Debian WSL integration must only be imported by Linux home targets";
      }
    ];

    home.packages = [
      pkgs.wslu
      pkgs.pcsclite
      pkgs.pcsc-tools
      pkgs.ccid
      system_tool
      posture
      host_tool
    ];
    xdg.dataFile."wsl-policy/windows".source = bundle;
    # Activation only installs assets; host and root changes require named commands.
  };
}
