{
  config,
  lib,
  ...
}:
let
  inherit (lib) attrValues unique;

  active = import ./active-theme.nix;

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
in
{
  programs.theme = {
    enable = true;
    initial = active;
    hostSync.enable = true;

    integrations = {
      alacritty = {
        enable = true;
        keybindings = true;
      };
      tmux = {
        enable = true;
        keybinding = "T";
      };
      zsh.enable = true;
      bat.enable = true;
      fzf.enable = true;
      neovim.enable = true;
    };

    targets = {
      claude = agentTargets "claude" "terminal-current.json";
      codex = agentTargets "codex" "terminal-current.tmTheme";
      agy = [ "~/.gemini/antigravity-cli/themes/terminal-current.json" ];
    };
  };
}
