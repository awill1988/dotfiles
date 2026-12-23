# Repository boundaries

This repository composes personal macOS and Debian WSL environments with Nix
flakes. It selects hosts, profiles, packages, configuration data, and system
policy. The long-term direction is to consume reusable modules and applications
from their owning repositories while retaining personal choices here.

The current implementation still includes application code, gateway services,
custom package recipes, and profile machinery. The extraction sequence below is
planned work; these components remain local until their replacements are reviewed.

## Root audit

| Entry | Disposition | Ownership |
| --- | --- | --- |
| `flake.nix`, `flake.lock` | Retain | Environment composition and pinned dependencies |
| `userinfo.nix` | Retain | Personal identities, hosts, profile policy, and directory overrides |
| `README.md`, `LICENSE` | Retain | Repository entry point and licensing |
| `AGENTS.md`, `AGY.md`, `CLAUDE.md` | Retain | Canonical repository instructions and compatibility symlinks |
| `.editorconfig`, `.gitignore` | Retain | Shared text conventions and local artifact exclusions |
| `.github/` | Retain | Checks for the repository's active composition and owned code |
| `.vscode/` | Retain | Explicit build, inspection, and test tasks |
| `home/` | Retain | Personal configuration payloads, themes, and user environment integration |
| `system/` | Retain | Platform policy and host composition |
| `modules/` | Retain; extraction candidate | Local modules, reusable integrations, and embedded application implementations |
| `overlays/` | Retain; extraction candidate | Package recipes and patches until upstream packages or owning flakes supply them |
| `scripts/` | Retain; extraction candidate | Executable implementations and their tests, currently including environment auditing and Darwin posture/recovery |
| `docs/` | Retain | Operations, integrations, configuration guidance, research, and this roadmap |
| Root `mcp-servers.toml` | Relocate to `home/config/contextforge/` | Personal gateway registry; runtime destination remains `~/.config/contextforge/mcp-servers.toml` |
| `grafana_mcp_claude_setup.md` | Relocate to `docs/integrations/grafana.md` | Service-specific operations |
| `research/` | Relocate to `docs/research/` | Supporting platform research |
| Root `default.nix` | Remove | Unsupported non-flake compatibility entry point; evaluation fails because its pinned compatibility function requires `pkgs` |
| `screenshot.gif` | Remove | Unreferenced presentation asset, approximately 5 MB |
| `.git/` | Local state | Git metadata; never application content |
| `.claude/`, `.antigravitycli/`, `.trunk/` | Local state | Ignored workstation settings and tooling; retained locally |
| `result`, `result-*`, `.direnv/`, `.venv/`, `.idea/`, Python caches | Local state | Ignored build, editor, and runtime artifacts |

Tracked root text files use regular non-executable permissions. Instruction
symlinks retain their Git symlink mode. Asset removal does not rewrite Git history.

The flake has active outputs for `macbook-personal`, `bootstrap-arm`,
`macbook-work` and `wsl-debian-personal`. Dormant NixOS scaffolding is an audit follow-up, not a
supported NixOS target. The README describes the active platforms only.

## Destination boundaries

```mermaid
flowchart TB
  subgraph Dotfiles[dotfiles: personal composition]
    hosts[Hosts and platform policy]
    profiles[Identities and profile selections]
    payloads[Personal configuration and themes]
    composition[Explicit module and package selection]
    hosts --> composition
    profiles --> composition
    payloads --> composition
  end
  subgraph External[Owning repositories: planned destinations]
    modules[Reusable Home Manager modules flake]
    applications[Application packages and application-owned modules]
    policy[Shared instructions repository]
  end
  modules --> composition
  applications --> composition
  policy --> composition
```

Personal endpoints, filesystem paths, identity routing choices, and credential
references stay in dotfiles. Extracted modules receive these as configuration
instead of importing this checkout. Application engines, plugins, service
supervisors, and their implementation tests belong with the applications.
The reusable modules flake holds adapters and reusable configuration logic that
lack a natural application repository. Ordinary package and module defaults
should come from Nixpkgs and the owning projects where available.

## Extraction sequence

1. Replace blanket module imports with explicit target composition. Inventory
   module inputs, package requirements, option interfaces, activation effects,
   mutable state, and tests. Review dormant NixOS scaffolding separately.
2. Establish configuration interfaces for reusable modules so personal paths,
   registries, identities, and endpoints remain in dotfiles. Review legacy
   boolean interfaces before moving or redesigning them; new repository-owned
   interfaces must follow the engineering instructions.
3. Extract substantial application implementations with their tests. Start with
   gateway/service tooling and orchestration utilities; assess the environment
   audit utility as a separate application. Keep OS policy and its verification
   together until a platform-specific extraction is justified.
4. Prefer application-owned packages and module exports for projects already
   consumed as inputs, including `hold-up`, `whip-it`, and `ava-mcp`. Keep the
   existing pinned `prompts` ownership boundary.
5. Publish remaining reusable Home Manager integrations from a dedicated modules
   flake. Consume reviewed revisions from dotfiles, remove duplicate local
   implementations only after qualification, and move implementation checks to
   their owning repositories. Retain composition checks here.

This cleanup relocates configuration and documentation without changing option
interfaces, enabled programs, services, or activation policy. No repositories
are created by this change.

## Pull direction

The following interaction is the intended dependency contract. A lockfile update
is reviewed and tested before activation; upstream publication alone does not
change an installed environment.

```mermaid
sequenceDiagram
  participant Owner as Owning repository
  participant Review as Reviewed upstream release
  participant Lock as dotfiles lockfile
  participant Build as Platform build and checks
  participant Host as Explicit host activation
  Owner->>Review: publish packages, modules, and implementation tests
  Review->>Lock: select and pin revision
  Lock->>Build: evaluate personal composition
  Build-->>Lock: verify platform and integration contracts
  Build->>Host: install reviewed generation
```

Extracted repositories must not import dotfiles or depend on its host names,
personal paths, private credentials, or full application collection to test a
reusable module. Dotfiles retains its configured account boundaries and chooses
the dependencies it pulls in. Updates to mutable application state remain
separate from Nix generation rollback and require their own recovery contract.

```mermaid
stateDiagram-v2
  [*] --> Local: implementation and tests in dotfiles
  Local --> Bounded: explicit inputs and ownership
  Bounded --> Published: owning repo qualifies package and module
  Published --> Pinned: dotfiles selects reviewed revision
  Pinned --> Qualified: composition checks and platform rollout
  Qualified --> External: duplicate local implementation removed
  Pinned --> Bounded: qualification fails; retain local implementation
  External --> [*]
```

## Documentation follow-ups

The Grafana guide is relocated with its operational content preserved. Its
manual setup alternatives and upstream command/API examples need a separate
review against the managed gateway workflow before any semantic rewrite.
The ContextForge guide's automatic setup and lifecycle claims also warrant a
separate runtime review. Root cleanup updates its registry ownership reference
without asserting those behaviors were revalidated.

Repository structure instructions also retain references to NixOS builds,
`user.nix`, and Neovim's old `lua/ext/` directory. Review those references
separately against the active targets and current configuration layout.
