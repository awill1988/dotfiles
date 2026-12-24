# Dotfiles setup

Assumes prerequisites are installed. Clone once, then choose your machine:

```sh
git clone https://github.com/awill1988/dotfiles.git
cd dotfiles
```

## Platform activation & permissions

Run from the checkout. Back up existing settings before activation; for updates,
use the linked checkpoint instructions.

### Work MacBook

Apple silicon; work profile only. Installs user tools without `sudo` or Homebrew.

1. Set `hosts.macbook-work.username` and `homeDirectory` in [`userinfo.nix`](userinfo.nix#L54).
   Check your work identity and paths; supply work credentials and signing key separately.
2. Build:

   ```sh
   nix build --no-link .#checks.aarch64-darwin.work-profiles
   nix build .#homeConfigurations.macbook-work.activationPackage --out-link result-work
   ```

3. [Save a checkpoint if updating](docs/profiles.md#save-a-work-mac-checkpoint), then activate:

   ```sh
   ./result-work/activate
   ```

### Personal MacBook

Apple silicon; personal, work and business profiles. Applies system settings and apps.

1. Set `hosts.macbook-personal.username` and `homeDirectory` in [`userinfo.nix`](userinfo.nix#L42).
   Check identities and paths; review the [macOS settings and recovery guide](docs/macos.md).
2. Build:

   ```sh
   nix build .#darwinConfigurations.macbook-personal.system
   ```

3. [Save a checkpoint if updating](docs/macos.md#save-a-personal-mac-checkpoint), then activate:

   ```sh
   sudo ./result/sw/bin/darwin-rebuild switch --flake .#macbook-personal
   ./result/sw/bin/darwin-posture
   ```

### Personal Windows PC

Run inside x86-64 Debian WSL 2; personal, work and business profiles.
There is no work-only WSL target.

1. Set `hosts.wsl-debian-personal.username` and `homeDirectory` in [`userinfo.nix`](userinfo.nix#L62).
   Check identities and paths; [save the previous generation if updating](docs/wsl.md#build-and-prepare-recovery).
2. Build:

   ```sh
   nix build .#homeConfigurations.wsl-debian-personal.activationPackage
   ```

3. Activate:

   ```sh
   ./result/activate
   ```

Windows settings and Debian system setup are separate: see the [WSL guide](docs/wsl.md).

## Verify your setup

Open a new shell and run from your home directory:

```sh
cd "$HOME"
profile --list
profile
```

Work Mac: only `work`. Personal Mac/WSL: `personal`, `work`, `yourmoodai`,
defaulting to `personal`. See [profile routing and identity checks](docs/profiles.md#local-settings-and-verification).

## Reference

- [Profile configuration and project paths](docs/profiles.md)
- [macOS verification and recovery](docs/macos.md#activate-and-verify)
- [WSL verification and recovery](docs/wsl.md#verification-and-recovery)
- [Repository layout](docs/repository.md) and [research](docs/research/)
- [ContextForge](modules/home/agents/agent-tools/contextforge/README.md) and [Grafana](docs/integrations/grafana.md)
- [Terminal demos](https://github.com/awill1988/terminal-demos); run `demo` on personal Mac/WSL
- Development: `nix fmt -- --check`, `nix flake check`; [editor tasks](.vscode/tasks.json)

## Shared instructions

Pinned instructions come from [`awill1988/prompts`](https://github.com/awill1988/prompts).
See [updates and recovery](docs/shared-instructions.md).
