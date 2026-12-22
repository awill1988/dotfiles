# dotfiles

Personal environments composed with Nix flakes, Home Manager, and nix-darwin.
This repository selects the packages, configuration, identities, and system
policy for my machines. It includes reusable patterns, with machine-specific
choices kept explicit.

## Platforms

| Target | Platform | Configuration owner |
| --- | --- | --- |
| `macbook-personal` | macOS, `aarch64-darwin` | nix-darwin with Home Manager |
| `wsl-debian-personal` | Debian on WSL, `x86_64-linux` | Standalone Home Manager |

## Platform activation & permissions

Nix must be installed with `nix-command` and `flakes` enabled. Review
`userinfo.nix` and the target configuration before building for another machine.

On macOS, build the bootstrap environment when setting up Nix, then build the
host configuration. Review [macOS policy and recovery](docs/macos.md) before
switching:

```sh
nix build .#darwinConfigurations.bootstrap-arm.system
nix build .#darwinConfigurations.macbook-personal.system
sudo ./result/sw/bin/darwin-rebuild switch --flake .#macbook-personal
```

Inside Debian WSL, build and activate the user environment:

```sh
nix build .#homeConfigurations.wsl-debian-personal.activationPackage
./result/activate
```

The macOS switch requires root. Home Manager activation runs as the Linux user;
review the WSL integration in `home/wsl.nix` for Windows and system setup.

## Customize

- `userinfo.nix` declares identities, profiles, hosts, and directory overrides.
  See [profile configuration](docs/profiles.md).
- `home/` contains user configuration and themes; `system/` contains platform
  policy. `flake.nix` composes the targets and pins dependencies through
  `flake.lock`.
- `home/config/contextforge/mcp-servers.toml` declares the personal gateway
  registry. See [ContextForge operations](modules/home/agents/agent-tools/contextforge/README.md).

## Checks

```sh
nix fmt -- --check
nix flake check
```

`nix fmt` applies formatting. Build each target on its supported platform before
activation. Editor build, inspection, and test commands live in `.vscode/tasks.json`.

## Shared instructions

[`awill1988/prompts`](https://github.com/awill1988/prompts) supplies shared
engineering instructions through a pinned input. This repository owns identity
routing, permissions, and installation. See [updates and recovery](docs/shared-instructions.md).

## Repository direction

The [root audit and extraction roadmap](docs/repository.md) define what stays
here and what should move upstream. The goal is a small environment composition
repo that pulls reusable modules and applications from their owning repositories.

Platform research lives in [docs/research](docs/research/). Service-specific
setup includes [Grafana integration](docs/integrations/grafana.md).
