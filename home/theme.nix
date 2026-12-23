{
  config,
  pkgs,
  lib,
  ...
}:
with lib;
let
  active = import ./active-theme.nix;
  theme-switch = config.programs.terminal-themes.package;
  schemes = {
    catppuccin = [
      "catppuccin-mocha"
      "catppuccin-latte"
    ];
    gruvbox = [
      "gruvbox-dark"
      "gruvbox-light"
    ];
    rose-pine = [
      "rose-pine"
      "rose-pine-dawn"
    ];
    tokyo-night = [ "tokyo-night-storm" ];
    dracula = [ "dracula" ];
    nord = [ "nord" ];
    everforest = [ "everforest" ];
    atelier = [
      "atelier-dark"
      "atelier-light"
    ];
    bauhaus = [
      "bauhaus-dark"
      "bauhaus-light"
    ];
    evergreen-noel = [
      "evergreen-noel-dark"
      "evergreen-noel-light"
    ];
  };
  accents = {
    atelier-dark = "#C5A3E6";
    atelier-light = "#744A94";
    evergreen-noel-dark = "#E0BC74";
    evergreen-noel-light = "#835E19";
  };
  agentTargets =
    agent: filename:
    unique (
      map (
        profile:
        let
          override = profile.agents.${agent}.configDir;
          dir =
            if override != null then override else "${config.xdg.configHome}/profiles/${profile.name}/${agent}";
        in
        "${dir}/themes/${filename}"
      ) (attrValues config.developer.resolvedProfiles)
    );

  # Native macOS Swift theme listener daemon
  darkModeListenerScript = pkgs.writeText "dark-mode-listener.swift" ''
    import Foundation

    func runSync() {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "${theme-switch}/bin/theme-switch")
        task.arguments = ["sync-host", "--quiet"]
        try? task.run()
    }

    runSync()

    DistributedNotificationCenter.default().addObserver(
        forName: Notification.Name("AppleInterfaceThemeChangedNotification"),
        object: nil,
        queue: nil
    ) { _ in
        runSync()
    }

    RunLoop.main.run()
  '';

  darwinThemeListenerRunner = pkgs.writeShellScriptBin "darwin-theme-listener" ''
    set -eu
    SRC="${darkModeListenerScript}"
    BIN="$HOME/.local/state/theme/$(basename "$SRC").bin"
    mkdir -p "$HOME/.local/state/theme"
    if [ ! -x "$BIN" ]; then
      if command -v /usr/bin/swiftc >/dev/null 2>&1; then
        /usr/bin/swiftc -O -o "$BIN" "$SRC" 2>/dev/null || rm -f "$BIN"
      fi
    fi
    if [ -x "$BIN" ]; then
      exec "$BIN" "$@"
    else
      exec /usr/bin/swift "$SRC" "$@"
    fi
  '';

in
{
  programs.terminal-themes = {
    initial = active;
    schemes = listToAttrs (
      concatLists (
        mapAttrsToList (
          family: names:
          map (
            name:
            nameValuePair name {
              inherit family;
              file = ./themes + "/${name}.yaml";
              accent = accents.${name} or null;
            }
          ) names
        ) schemes
      )
    );
    targets = {
      alacritty = [ "${config.xdg.configHome}/alacritty/current-theme.toml" ];
      claude = agentTargets "claude" "terminal-current.json";
      codex = agentTargets "codex" "terminal-current.tmTheme";
      agy = [ "~/.gemini/antigravity-cli/themes/terminal-current.json" ];
    };
  };

  programs.terminal-demos.settings = {
    font = config.ext.fonts.monospace_family;
    annotation = if pkgs.stdenv.isDarwin then "local" else "manual";
  };
  programs.bat.enable = true;

  stylix = {
    enable = true;
    base16Scheme = ./themes + "/${active}.yaml";
    polarity =
      if
        elem active [
          "rose-pine-dawn"
          "catppuccin-latte"
        ]
        || hasSuffix "-light" active
      then
        "light"
      else
        "dark";

    opacity.terminal = 0.9;

    fonts = {
      monospace = {
        package = pkgs.nerd-fonts.sauce-code-pro;
        name = config.ext.fonts.monospace_family;
      };
      serif = {
        package = pkgs.dejavu_fonts;
        name = "DejaVu Serif";
      };
      sansSerif = {
        package = pkgs.dejavu_fonts;
        name = "DejaVu Sans";
      };
      emoji = {
        package = pkgs.noto-fonts-color-emoji;
        name = "Noto Color Emoji";
      };
      sizes = {
        applications = builtins.floor config.ext.fonts.monospace_size;
        terminal = builtins.floor config.ext.fonts.monospace_size;
        desktop = 11;
        popups = 11;
      };
    };

    targets = {
      # Alacritty colors are decoupled from immutable Stylix to allow live reload via current-theme.toml
      alacritty.enable = false;
      neovim.enable = true;
      tmux.enable = false;
      fzf.enable = false;
      bat.enable = false;
      starship.enable = false;
    };
  };

  # Background event listener on macOS
  launchd.agents.dark-mode-listener = lib.mkIf pkgs.stdenv.isDarwin {
    enable = true;
    config = {
      ProgramArguments = [ "${darwinThemeListenerRunner}/bin/darwin-theme-listener" ];
      KeepAlive = true;
      RunAtLoad = true;
      StandardOutPath = "${config.home.homeDirectory}/.cache/theme/listener.stdout.log";
      StandardErrorPath = "${config.home.homeDirectory}/.cache/theme/listener.stderr.log";
    };
  };

  home.sessionVariables = {
    ACTIVE_THEME = active;
    THEME_POLARITY = config.stylix.polarity;
  };
}
