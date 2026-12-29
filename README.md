# Dotfiles setup

Assumes prerequisites are installed. Clone once, then choose your machine:

```sh
git clone https://github.com/awill1988/dotfiles.git
cd dotfiles
```

## Platform activation & permissions

Run from the checkout. Back up existing settings before activation. For updates,
use the linked checkpoint instructions. Builds require GitHub SSH access to
private inputs, including [`peer-sync`](https://github.com/awill1988/peer-sync).
After activation, follow [Private folder sync](#private-folder-sync) to bring
files over from another machine.

### Work MacBook

Apple silicon; work profile only. Applies system settings and apps.

1. Set `hosts.macbook-work.username` and `homeDirectory` in [`userinfo.nix`](userinfo.nix#L54).
   Check your work identity and paths; supply work credentials separately. Put the
   signing key in `~/.config/profiles/work/git/local`, which the generated profile
   git config includes (see [Machine-local git settings](docs/profiles.md#machine-local-git-settings)).
2. Build:

   ```sh
   nix build .#darwinConfigurations.macbook-work.system
   ```

3. [Save a checkpoint if updating](docs/profiles.md#save-a-work-mac-checkpoint), then activate:

   ```sh
   sudo ./result/sw/bin/darwin-rebuild switch --flake .#macbook-work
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

## Private folder sync

Home Manager installs `peer-sync` on macOS and WSL. **You start each sync
manually.** Activation opens no port and transfers no files. Both machines
must be online and the reviewing machine must be able to reach the waiting
machine on TCP port `27471`. Leave macOS Remote Login off.

### Pair once

1. Activate the same dotfiles revision on both machines. Open a new terminal
   on each and run `peer-sync --help` as your normal user. On WSL, use the
   Debian shell.
2. Make sure each folder exists at the same path under both home directories.
   An empty folder is fine for new files. Use Git separately for repositories.
   If either Mac has a checkout, linked worktree, submodule or bare repository,
   both Macs skip the entire corresponding tree, including uncommitted work.
   Ordinary files alongside repositories still sync. Update both peers before
   syncing and keep checkout locations stable during the review.
3. Run `peer-sync pair` on **both** machines. Paste each public code into the
   other terminal. Match both fingerprints under `other device` against
   `this device` on the opposite screen before entering `y`.
4. Find each machine's private IP on the network they share. Use `ifconfig`
   on macOS or `ip -brief address` inside WSL. Enter the local address first
   and the peer's second, without a subnet suffix. Reverse the order on the
   second machine.
5. Enter the same folder names on each machine, one per line, relative to
   `$HOME`. Replace `example` with your own folder name. Press Enter on a
   blank line to finish.

   ```text
   .config/example
   projects/example
   ```

Keep keys and settings on each device. The default pairing lives in
`~/.config/peer-sync/default/`. If an address changes, edit `local_ip` on
that device and `peer_ip` on the other in `peer.json`. Review the
[exclusions](https://github.com/awill1988/peer-sync#selection-and-recovery)
before the first sync. Add any extra credential or cache patterns to
`exclude` on both devices. A project's `.gitignore` does not control sync.

### Project history

If the default pairing includes the work projects folder from
[`userinfo.nix`](userinfo.nix#L86), the same sync includes all projects in
the `claude-secondary` profile. Both machines need this version. Existing
pairings keep their keys and Unison history.

Under `~/.config/claude-secondary/projects/<project>/`, the selection adds
`memory/*.md`, `<session-uuid>.jsonl` and
`<session-uuid>/subagents/agent-*.jsonl`. Credentials files, caches,
settings and separate tool results stay local. **Transcripts may contain
secrets and inline tool output.** They transfer without redaction.
Close active sessions first and review deletions from automatic cleanup.
Use the same absolute project paths on both Macs.

For a one-time run before activation, use `nix run .#peer-sync` from the
updated checkout on the reviewing Mac and `nix run .#peer-sync -- receive`
on the waiting Mac. After activation, use the commands below.

### Run a sync

| Where | Command | What to expect |
| --- | --- | --- |
| Newly activated machine | `peer-sync receive` | Wait for `ready`. The listener accepts one paired session and times out after two minutes if unused. |
| Existing machine | `peer-sync` | Review changes in both directions and resolve conflicts before confirming the transfer. |

The waiting machine can also send files. On the first run, Unison treats
files found on only one side as new. Later runs can propagate deletions.
At an action prompt, use `?` for help or `q` to quit. Check the direction
of each change before answering `y` at `Proceed with propagating updates?`.

Look for `0 skipped, 0 failed`. To verify, repeat the two commands without
editing any files. Unison should report `Nothing to do`. Use those same two
commands for future syncs. Pairing survives activation.

If the listener times out, start it again. If only one machine accepts
incoming connections, run `peer-sync receive` there and review on the other.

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
