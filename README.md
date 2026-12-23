# MacBook Pro setup

**Who owns the Mac?** Both setups require Apple silicon.

| Owner | Choose | What changes |
| --- | --- | --- |
| You, even if you use it for work | [Personal MacBook](#personal-macbook) | System settings, apps and three profiles |
| Your employer | [Work MacBook](#work-macbook) | Work tools for your login only |

Start below on either Mac. For Windows, go to [Debian on WSL](#personal-windows-pc).

## Start here on either Mac

### 1. Check the Mac and install missing tools

Open **Terminal** and run these commands as your normal user.

```sh
uname -m
id -un
echo "$HOME"
xcode-select -p
nix --version
```

- Expect `arm64`. If you see `x86_64`, check for Rosetta or an Intel Mac.
- Missing developer tools? Run `xcode-select --install` and finish the installer.
- Missing Nix? Use [the macOS installer](https://nixos.org/download/) on your
  Mac or your employer's approved installation on a work Mac. Reopen Terminal
  and check `nix --version` again.

### 2. Get the files and check your login

Open your existing checkout or clone it with an authorized account.

```sh
mkdir -p "$HOME/.local/src"
git clone https://github.com/awill1988/dotfiles.git "$HOME/.local/src/dotfiles"
cd "$HOME/.local/src/dotfiles"
```

Stay in the checkout. Check the targets and enable flakes for this session.

```sh
grep -E '"macbook-(personal|work)" =' userinfo.nix
export NIX_CONFIG="${NIX_CONFIG-}
extra-experimental-features = nix-command flakes"
```

Expect `macbook-personal` and `macbook-work`. If either is missing, check
the revision before continuing. In [`userinfo.nix`](userinfo.nix#L41),
match your host's `username` and `homeDirectory` to step 1. The defaults
are `adam` and `/Users/adam`. Check your email and project paths too.

### 3. Protect existing files

Back up existing shell, Git and client settings privately. Include
`~/.config/profiles` and `~/.config/claude-secondary` if present. Personal
[activation can replace client folders with links](modules/home/developer/profiles.nix#L1198).
A rollback cannot recover deleted files.

## Platform activation & permissions

Choose **one** path. Stop if a command fails.

### Personal MacBook

Run `/opt/homebrew/bin/brew --version`. Install [Homebrew](https://brew.sh/)
if missing. The build uses GitHub SSH access to private dependencies such
as `awill1988/whip-it`.

**Build** without changing the running system.

```sh
nix build .#darwinConfigurations.macbook-personal.system
```

**Before switching**, review [system settings](docs/macos.md) and
[apps](system/darwin/homebrew.nix#L64). Keep a current Mac backup. If
nix-darwin is already installed, [save a checkpoint](docs/macos.md#save-a-personal-mac-checkpoint).

**Apply** with your administrator password, then check the result.

```sh
sudo ./result/sw/bin/darwin-rebuild switch --flake .#macbook-personal
./result/sw/bin/darwin-posture
```

Review [mismatches or unknown checks](docs/macos.md#activate-and-verify).
Skip to [verify your setup](#verify-your-setup).

### Work MacBook

**Build** as your work user. These steps require neither `sudo` nor Homebrew.

```sh
nix build --no-link .#checks.aarch64-darwin.work-profiles
nix build .#homeConfigurations.macbook-work.activationPackage --out-link result-work
./result-work/home-path/bin/profile-router --list-profiles
```

**Expect only `work`.** Already using Home Manager? [Save a checkpoint](docs/profiles.md#save-a-work-mac-checkpoint)
before applying the setup.

```sh
./result-work/activate
```

You get Zsh, Bash, Git, GitHub CLI, AWS CLI and `claude-secondary`.
Supply your approved `claude` executable, work signing key and
`~/projects/arro/.aws/config` separately. Use work accounts only.
The router refuses personal and business roots. [File isolation](docs/profiles.md#one-way-access)
requires separate setup.

## Verify your setup

Open a **new Terminal window** and run the following.

```sh
cd "$HOME"
profile-router --list-profiles
profile-router --show-profile
```

| Mac | Installed profiles | Selected at home |
| --- | --- | --- |
| Yours | `personal`, `work`, `yourmoodai` | `personal` |
| Employer's | `work` | `work` |

Changing folders selects your identity. If you have a work checkout,
try going there and back.

```sh
cd "$HOME/projects/arro" && profile-router --explain
cd "$HOME" && profile-router --show-profile
```

Expect `work`, then your default. On your Mac, `~/projects/yourmood.ai`
selects `yourmoodai`. See [all project paths](docs/profiles.md#project-paths).

In the project you plan to use, check your email, signing key and AWS configuration.

```sh
git var GIT_AUTHOR_IDENT
git config --get user.signingkey
profile-router --doctor
```

Configure any missing signing key before committing. The doctor checks AWS
file access. Sign in to each service separately.

## Update, retry or undo

- **Update** — review the changes, then repeat step 2 in your checkout and
  your Mac's build, checkpoint and activation steps.
- **Build failed** — check private dependency access if a fetch failed.
  Fix the error and retry the build.
- **Activation stopped** — keep your original checkpoint. Back up conflicting
  files before moving them aside, then retry activation.
- **Undo an update** — [restore your personal Mac snapshot](docs/macos.md#rollback)
  or run the saved `previous/activate` path as your work user. Verify again
  in a new Terminal window.

There is no full one-command uninstall. Restore changed files from backup
and review installed apps and credentials separately.

## Personal Windows PC

Run in Debian WSL 2 on x86-64 with Nix and flakes enabled. This installs
the Linux shell environment and WSL assets.
For Windows settings, Debian root setup and recovery, follow the
[WSL guide](docs/wsl.md#build-and-prepare-recovery) separately.

```sh
nix build .#homeConfigurations.wsl-debian-personal.activationPackage
./result/activate
```

## Development checks

```sh
nix fmt -- --check
nix flake check
```

Run full repository checks on a development machine with access to the pinned
inputs. `nix fmt` applies formatting. Editor tasks live in
[`.vscode/tasks.json`](.vscode/tasks.json).

## Shared instructions

[`awill1988/prompts`](https://github.com/awill1988/prompts) supplies pinned
engineering instructions. This repository owns installation, identity routing
and permissions. See [updates and recovery](docs/shared-instructions.md).

## Terminal demos

On a personal Mac or Debian WSL, run `demo` to see actions and examples.
Use `theme pick` to change colors. The next scripted render uses that palette.

```sh
demo render
demo list
```

The sample needs Chrome or Chromium on macOS. For your own script, run
`demo render walkthrough.tape`. Only run trusted tapes. For live recording,
[configure OBS](https://github.com/awill1988/terminal-demos#live-capture)
and run `demo live`. Clips stay under `~/.local/share/terminal-demos/clips`
unless you override `XDG_DATA_HOME`. Review them before sharing.

## Reference

- [Repository layout and roadmap](docs/repository.md) and [research](docs/research/)
- [ContextForge operations](modules/home/agents/agent-tools/contextforge/README.md)
  and [gateway registry](home/config/contextforge/mcp-servers.toml)
- [Grafana integration](docs/integrations/grafana.md)
