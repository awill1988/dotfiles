{
  pkgs,
  home_config,
  flake_inputs,
  home_manager_modules,
}:
let
  themeCfg = home_config.programs.theme;
  demoCfg = home_config.programs.terminal-demos;
  themeConfig =
    pkgs.writeText "theme-config.json"
      home_config.xdg.configFile."theme/config.json".text;
  pkgNames = map (p: p.pname or p.name or "") home_config.home.packages;
  sessionVarNames = builtins.attrNames home_config.home.sessionVariables;
  legacyNvimBaseVars = builtins.filter (
    name: pkgs.lib.hasPrefix "NVIM_THEME_BASE0" name
  ) sessionVarNames;
  christmasSlugs = [
    "evergreen-noel-dark"
    "evergreen-noel-light"
    "hearthside-dark"
    "hearthside-light"
    "winter-frost-dark"
    "winter-frost-light"
    "gingerbread-dark"
    "gingerbread-light"
  ];
in
# Single-controller invariants: no Stylix, no theme-switch, no competing Neovim palette controllers
assert !(flake_inputs ? stylix);
assert !(home_manager_modules ? home-stylix);
assert legacyNvimBaseVars == [ ];
assert !(builtins.elem "theme-switch" pkgNames);
assert builtins.elem "theme" pkgNames;
assert builtins.elem "terminal-demos" pkgNames;
assert demoCfg.settings.font == home_config.ext.fonts.monospace_family;
assert (home_config.programs.fzf.colors or { }) == { };
assert !(builtins.pathExists ./config/nvim/lua/plugins/themes.lua);
assert builtins.all (slug: builtins.hasAttr slug themeCfg.resolvedSchemes) christmasSlugs;
assert builtins.length (builtins.attrNames themeCfg.resolvedSchemes) >= 18;
pkgs.runCommand "theme-single-controller-contract"
  {
    nativeBuildInputs = [
      themeCfg.package
      demoCfg.package
      pkgs.jq
      pkgs.bat
      pkgs.neovim-unwrapped
      pkgs.fzf
      pkgs.tmux
    ];
  }
  ''
    set -euo pipefail
    export HOME="$TMPDIR/home"
    export XDG_CONFIG_HOME="$TMPDIR/home/.config"
    export TMUX_TMPDIR="$TMPDIR"
    mkdir -p "$XDG_CONFIG_HOME/theme" "$XDG_CONFIG_HOME/bat/themes"

    # 1. Verify Neovim colorscheme helper loads exclusively from theme.json and invokes `theme`
    HOME="$TMPDIR/nvim-home" nvim --clean --headless -n --cmd "set rtp+=${./config/nvim}" -l ${./config/nvim/tests/colorscheme_spec.lua}

    # 2. Rewrite target destinations into sandbox and test end-to-end CLI switching
    jq '.targets |= with_entries(.value = [("~/.config/test/" + .key)])' ${themeConfig} > "$XDG_CONFIG_HOME/theme/config.json"

    test "$(theme list --tag christmas | wc -l | tr -d ' ')" -eq 8
    test "$(theme init)" = "evergreen-noel-dark"
    test "$(theme current)" = "evergreen-noel-dark"

    # Verify Christmas dark/light switching & adapter outputs
    test "$(theme toggle-mode)" = "evergreen-noel-light"
    jq -e '.colors.bg == "#F6F0E2"' "$XDG_CONFIG_HOME/test/agy" >/dev/null
    jq -e '.overrides.claude == "#835E19"' "$XDG_CONFIG_HOME/test/claude" >/dev/null
    grep -q '#F6F0E2' "$XDG_CONFIG_HOME/test/codex"
    grep -q '#F6F0E2' "$XDG_CONFIG_HOME/test/alacritty"

    test "$(theme set-family hearthside)" = "hearthside-light"
    test "$(theme set winter-frost-dark)" = "winter-frost-dark"
    test "$(theme set gingerbread-dark)" = "gingerbread-dark"
    theme sync-host --quiet
    test "$(theme current)" = "gingerbread-dark"

    # Verify Zsh env, fzf opts, and bat theme cache integration
    source "$HOME/.local/state/theme/env.zsh"
    test "$ACTIVE_THEME" = "gingerbread-dark"
    test "$BAT_THEME" = "terminal-gingerbread-dark"
    echo example | fzf --filter example >/dev/null
    cp "${home_config.programs.bat.themes.terminal-gingerbread-dark.src}/gingerbread-dark.tmTheme" "$XDG_CONFIG_HOME/bat/themes/$BAT_THEME.tmTheme"
    bat cache --build
    bat --list-themes --color=never | grep -q "$BAT_THEME"

    demo > actions.txt
    demo --help > help.txt
    cmp actions.txt help.txt
    grep -q "demo render" actions.txt
    demo list
    test "$(theme current)" = "gingerbread-dark"

    touch "$out"
  ''
