{ pkgs, home_config }:
let
  themes = home_config.programs.terminal-themes;
  demos = home_config.programs.terminal-demos;
  themeConfig =
    pkgs.writeText "terminal-themes.json"
      home_config.xdg.configFile."terminal-themes/config.json".text;
in
assert builtins.length (builtins.attrNames themes.schemes) == 16;
assert demos.settings.font == home_config.ext.fonts.monospace_family;
pkgs.runCommand "terminal-tools-integration"
  {
    nativeBuildInputs = [
      themes.package
      demos.package
      pkgs.jq
      pkgs.bat
      pkgs.neovim-unwrapped
      pkgs.fzf
      pkgs.tmux
    ];
  }
  ''
    export HOME="$TMPDIR/home" XDG_CONFIG_HOME="$TMPDIR/home/.config" TMUX_TMPDIR="$TMPDIR"
    export THEME_TEST_HOME="$HOME"
    mkdir -p "$XDG_CONFIG_HOME/terminal-themes" "$XDG_CONFIG_HOME/bat/themes"
    nvim --clean --headless -n --cmd "set rtp+=${./config/nvim}" -l ${./config/nvim/tests/colorscheme_spec.lua}
    jq '.targets |= with_entries(.value = [("~/.config/test/" + .key)])' ${themeConfig} > "$XDG_CONFIG_HOME/terminal-themes/config.json"
    test "$(theme-switch init)" = atelier-light
    theme-switch set evergreen-noel-dark
    theme-switch sync-host --quiet
    test "$(theme-switch current)" = evergreen-noel-dark
    test "$(theme-switch toggle-mode)" = evergreen-noel-light
    test "$(theme-switch set-family atelier)" = atelier-light
    jq -e '.colors.bg == "#F4EDE4"' "$XDG_CONFIG_HOME/test/agy"
    jq -e '.overrides.claude == "#744A94"' "$XDG_CONFIG_HOME/test/claude"
    grep -q '#F4EDE4' "$XDG_CONFIG_HOME/test/codex"
    grep -q '#F4EDE4' "$XDG_CONFIG_HOME/test/alacritty"
    source "$HOME/.local/state/theme/env.zsh"
    echo example | fzf --filter example
    cp "${home_config.programs.bat.themes.terminal-atelier-light.src}/atelier-light.tmTheme" "$XDG_CONFIG_HOME/bat/themes/$BAT_THEME.tmTheme"
    bat cache --build
    bat --list-themes --color=never | grep "$BAT_THEME"
    demo --help
    demo list
    touch "$out"
  ''
