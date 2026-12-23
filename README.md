# dotfiles

Pick a machine once. Open a shell in a project directory to select its
developer identity. Leaving the project restores the machine default unless
another rule matches. Business projects use the profile ID `yourmoodai`.

| Machine | Install target | Installed profiles | Default |
| --- | --- | --- | --- |
| [Personal MacBook](#personal-macbook) · Apple silicon | `macbook-personal` | `personal`, `work`, `yourmoodai` | `personal` |
| [Work MacBook](#work-macbook) · Apple silicon | `macbook-work` | `work` | `work` |
| [Personal Windows PC](#personal-windows-pc) · Debian WSL 2, x86-64 | `wsl-debian-personal` | `personal`, `work`, `yourmoodai` | `personal` |

## Before installing

1. Install Nix with `nix-command` and `flakes`. On a managed machine, use the
   approved installation. Run the commands below in the checkout, inside
   Debian for Windows. A neutral path such as `~/.local/src/dotfiles` works
   across all three machines.
2. Check `id -un`, `echo "$HOME"` and `uname -m`. Match the target in
   [`userinfo.nix`](userinfo.nix). The checked-in account is `adam` with
   `/Users/adam` on macOS and `/home/adam` on Debian. Review the identity,
   project paths, signing settings and packages before switching.
3. Back up existing shell and Git configuration. Preserve the previous
   generation when upgrading. Personal builds may require SSH access to
   private flake inputs such as `whip-it`. Use authorized credentials for
   each account. Keep secrets out of Nix files and the Nix store.

## Platform activation & permissions

### Personal MacBook

This installs nix-darwin system policy and Home Manager together. Build the
bootstrap target on first setup, then build the host.

```sh
nix build .#darwinConfigurations.bootstrap-arm.system --out-link result-bootstrap
nix build .#darwinConfigurations.macbook-personal.system
```

Review [system changes and recovery](docs/macos.md#activate-and-verify).
Prepare the snapshot on an existing managed Mac before switching. Only the
system switch needs root.

```sh
sudo ./result/sw/bin/darwin-rebuild switch --flake .#macbook-personal
./result/sw/bin/darwin-posture
```

### Work MacBook

Use standalone Home Manager as the work user. It installs Bash, Zsh, Git,
GitHub CLI, AWS CLI, the router and a `claude-secondary` launcher. It leaves
system policy and Homebrew alone. Provide an approved `claude` executable on
`PATH`, your work SSH signing key and the work AWS config separately.

```sh
nix build --no-link .#checks.aarch64-darwin.work-profiles
nix build .#homeConfigurations.macbook-work.activationPackage --out-link result-work
./result-work/activate
```

Only `work` is installed. The router refuses configured personal and business
roots. Existing files and credentials owned by this OS account remain
accessible. See [one-way access](docs/profiles.md#one-way-access).

### Personal Windows PC

Run inside Debian. This installs the Linux shell environment and WSL assets.
For Windows settings, Debian root setup and recovery, follow the
[WSL guide](docs/wsl.md#build-and-prepare-recovery) separately.

```sh
nix build .#homeConfigurations.wsl-debian-personal.activationPackage
./result/activate
```

## Verify a new shell

Start a fresh interactive Zsh or Bash, including in new tmux panes. Check at
home and again from a configured project. `--doctor` checks readability of
the selected AWS configuration. It makes no service requests.

```sh
cd "$HOME"
profile-router --list-profiles
profile-router --explain
profile-router --doctor
git var GIT_AUTHOR_IDENT
git config --get user.signingkey
```

| Physical working directory | Profile on personal machines |
| --- | --- |
| `~/projects/personal`, `~/projects/awill1988` | `personal` |
| `~/projects/arro` | `work` with `claude-secondary` |
| `~/projects/arro/security-audit` | `work` with the audit AWS profile |
| `~/projects/yourmood.ai`, `~/projects/yourmood-ai`, `~/projects/yourmood` | `yourmoodai` |
| Anywhere else outside these trees | `personal` unless a folder override applies |

Authenticate each service independently. Verify the Git email and signing
key before committing, and the AWS profile and region before accessing AWS.
A missing key on the work Mac requires work signing setup. To change a
mapping, edit [the central routing rules](docs/profiles.md), rebuild and
activate. `use_profile` can check a project's expectation only.

## Updates and recovery

Review changes to `flake.lock`, `userinfo.nix` and the target modules before
repeating the target's build and activation. For standalone Home Manager,
retain the previous generation with its `activate` script and run that script
as the same user to roll back. Restore separately backed-up mutable files as
needed. Use the platform guides for macOS system and Windows host recovery.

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

## Reference

- [Repository layout and roadmap](docs/repository.md) and [research](docs/research/)
- [ContextForge operations](modules/home/agents/agent-tools/contextforge/README.md)
  and [gateway registry](home/config/contextforge/mcp-servers.toml)
- [Grafana integration](docs/integrations/grafana.md)
