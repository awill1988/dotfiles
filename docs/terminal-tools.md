# Terminal themes and demos

Both personal targets pull pinned Home Manager modules from
[terminal-themes](https://github.com/awill1988/terminal-themes) and
[terminal-demos](https://github.com/awill1988/terminal-demos).
Dotfiles supplies the Base16 YAML, agent profile paths, shortcuts and recording
font in `home/theme.nix` and `modules/home/terminal/`.

## Change themes

| Alacritty shortcut | Command |
| --- | --- |
| `Ctrl+Alt+Shift+Left` | `theme-switch previous` |
| `Ctrl+Alt+Shift+Right` | `theme-switch next` |
| `Ctrl+Alt+Shift+T` | `theme-switch pick` |
| `Ctrl+Alt+Shift+D` | `theme-switch toggle-mode` |

Use Option for Alt on macOS. In tmux, press the prefix then `T` to open the
picker. Arrow keys preview, Enter applies and Escape cancels. Windows Terminal
users can use the tmux binding or CLI inside Debian.

Try `theme-switch set atelier-dark`, `theme-switch set bauhaus-light` or
`theme-switch set evergreen-noel-dark`. All three families have light and dark
variants. `theme-switch list` lists all configured schemes. The initial theme
is Catppuccin Mocha. Existing selections survive activation if still configured.

Manual selections persist. Run `theme-switch follow-host` for OS appearance
sync. A picker choice, explicit `set` or mode toggle returns to manual mode.
Use `theme-switch init` to restore the selected theme files.

The runtime snapshot is `~/.local/state/theme/theme.json`. Alacritty imports
its generated TOML. Starship uses terminal colors. Neovim watches the snapshot
directory. Zsh updates bat and fzf at the next prompt. Profile-specific
Claude and Codex themes use the dedicated `terminal-current` filename.
Antigravity uses its CLI theme directory. Restart clients that cache theme
files. Codex custom colors apply to syntax highlighting.

## Record and narrate

```sh
theme-switch set evergreen-noel-dark
demo render ~/.config/terminal-demos/scripts/example.tape
demo list
demo reveal ID
demo transcribe ID narrated-export.mov
```

Use the ID from `demo list`. Scripted capture runs trusted VHS commands
in a new clip directory. On macOS it requires Chrome or Chromium. Rerender
the saved `source.tape` after switching palettes for another colorway.

For `demo live`, follow the [OBS setup](https://github.com/awill1988/terminal-demos#live-capture).
Verify the selected window and audio before recording. Use an opaque terminal
for consistent colors. Live video retains its recorded colors.

Settings live under `~/.config/terminal-demos`. Retrieve the MP4 from
`~/.local/share/terminal-demos/clips`. Review the local narration outline,
edit and narrate the video, then transcribe the final export to SRT and VTT.
Apple metadata and transcription need macOS 26, Swift tools and available
on-device models. WSL uses manual annotation. Transfer media to macOS and
use `demo ingest` for local annotation there.

## Update

Run `nix flake update terminal-themes terminal-demos`, inspect the lockfile
and run `nix flake check`. Build the target before activation. Roll back by
restoring the previous pins and rebuilding. Recordings and mutable theme state
live outside the Nix generation.
