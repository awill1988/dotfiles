# Directory-driven profiles

Choose the [machine target](../README.md#platform-activation--permissions)
at installation. After activation, the physical working directory selects
the profile. A new shell in an unmapped directory starts with the host
default even when the parent shell exported another identity.

## Project paths

Paths below are examples. Actual roots come from `profiles.<id>.pathPrefixes`
and `folderOverrides` in [`userinfo.nix`](../userinfo.nix); organization names
are configuration values, not routing rules.

| Directory and descendants | Personal Mac or Debian WSL | Work Mac |
| --- | --- | --- |
| `~/projects/personal`, `~/projects/awill1988` | `personal` | Refused |
| `~/projects/work` | `work` | `work` |
| `~/projects/work/security-audit` | `work` with audit AWS settings | `work` with audit AWS settings |
| `~/projects/yourmood.ai` | `yourmoodai` | Refused |
| Unmapped folder | `personal` | `work` |

## Configure a machine

Edit [`userinfo.nix`](../userinfo.nix). A host's `availableProfiles` selects
the installed identities. Its `primaryProfile` must be one of them. The work
Mac has a separate Home Manager package selection in
[`home/work-mac.nix`](../home/work-mac.nix). Adding a host also requires a
flake output.

| Setting | Use |
| --- | --- |
| `baseline` | Shared defaults on personal machines. The work Mac shares only the full name. |
| `profiles.<id>` | Identity, `pathPrefixes`, agent and service settings, optional parent |
| `hosts.<target>.profileOverrides` | Changes specific to that machine |
| `folderOverrides.<path>` | More specific rule, with optional `inherits` selecting the profile |
| `env`, `sessionEnv` | Profile-scoped variables. Keep secret values outside Nix. |

For example, add another directory to the existing business profile's
`pathPrefixes`. Keep existing roots in the list. To specialize a subtree
instead, add an entry like this inside `folderOverrides`.

```nix
"~/projects/work/security-audit" = {
  inherits = "work";
  aws.profile = "work-audit-role";
  env.SECURITY_AUDIT_ACTIVE = "1";
};
```

Use physical directory names and keep worktrees inside the corresponding
root. Use `pwd -P` to check a symlink target. Build and activate the updated
target, then open a new shell. Existing long-running processes keep the
environment they started with.

## How a directory selects a profile

The router rejects roots reserved for excluded identities. It chooses the
longest matching folder override first. Without an explicit `inherits` there,
the longest matching profile root supplies the identity, falling back to the
machine default. A root matches itself and its descendants. For example,
`~/projects/work-other` falls outside `~/projects/work`.

```mermaid
flowchart LR
  Host[Host allowlist and default] --> Router
  Baseline[Baseline] --> Parent[Optional parent]
  Parent --> Profile[Profile]
  Profile --> Overrides[Host profile overrides]
  Overrides --> Router
  Folder[Folder overrides] --> Router
  Router[profile-router] --> Shell[Managed shell variables]
  Router --> Child[Routed child process]
```

Zsh uses a directory-change hook. Bash wraps `cd`, `pushd` and `popd`.
Both check for stale state at the prompt. Scripts can run
`profile-router command args...` from the intended directory. This also
works without interactive startup files.

```mermaid
sequenceDiagram
  participant Shell
  participant Router as profile-router
  participant Tool
  Shell->>Router: start shell or change directory
  Router->>Router: resolve physical working directory
  Router-->>Shell: managed names and values
  Shell->>Tool: run with active environment
  Shell->>Router: profile-router command
  Router->>Tool: resolve again and execute
```

```mermaid
stateDiagram-v2
  [*] --> Resolve
  Resolve --> Default: no matching rule
  Resolve --> Mapped: installed profile
  Resolve --> Refused: excluded root
  Default --> Resolve: change directory
  Mapped --> Resolve: change directory
  Refused --> Resolve: leave excluded root
```

## Local settings and verification

The [XDG conventions](https://specifications.freedesktop.org/basedir/latest/)
separate configuration, cache and state. Profile selection is defined here.
The generated hook lives at `~/.config/profile-router/activate.sh` with the
default configuration path. A trusted
`$XDG_CONFIG_HOME/profiles/<id>/local.env` (default base `~/.config`) runs
as shell code inside the resolver. Keep it private. It can override service
settings after a Drive binding. Folder settings apply last. The shell imports
only managed names. Extra local variables stay in routed child commands.

- `profile` (or `profile --show`) prints the selected ID.
- `profile --list` lists installed IDs.
- `profile --explain` prints host, physical path, rule and profile.
- `profile --show-env` shows selected service and client settings.
  Check the output for private paths and account names before sharing.
- `profile --doctor` checks the selected AWS config path when set.
  Verify credentials separately.
- In a trusted direnv file, `use_profile work` succeeds only in a work
  directory. A conflicting request fails. An inherited `DEVELOPER_PROFILE`
  cannot choose a profile.

`profile command args...` runs a command with the directory's environment.
The existing `profile-router` command and its options remain available.

### Machine-local git settings

Each profile's generated `~/.config/profiles/<id>/git/config` ends with an
include of `~/.config/profiles/<id>/git/local`. Git skips it when the file is
absent, and activation never writes it. Use it for keys this public repository
does not carry, such as the work signing key; the `pre-push` hook rejects
unsigned commits, so a profile without `identity.signingKey` needs one here:

```ini
[user]
  signingKey = "/Users/<user>/.ssh/<key>.pub"
[commit]
  gpgSign = true
[gpg]
  format = "ssh"
[gpg "ssh"]
  allowedSignersFile = "/Users/<user>/.config/profiles/<id>/git/allowed_signers"
```

`allowed_signers` holds `<email> <key type> <public key>` for the same key, so
`git log --format=%G?` reports `G` and the hook accepts the push. Use absolute
paths: git does not expand `~` in `user.signingKey`.

## Save a work Mac checkpoint

Before updating an existing standalone Home Manager installation, keep a
reference to its active generation. This prevents garbage collection while
you test the update. Run as your work user. A first install has no prior
generation.

```sh
state="${XDG_STATE_HOME:-$HOME/.local/state}"
previous="$state/home-manager/gcroots/current-home"
if [ -x "$previous/activate" ]; then
  checkpoint=$(mktemp -d "$state/dotfiles-XXXXXXXX") &&
    nix-store --add-root "$checkpoint/previous" --indirect --realise "$(readlink -f "$previous")" &&
    test -x "$checkpoint/previous/activate" &&
    echo "$checkpoint/previous/activate"
else
  echo "No active Home Manager generation found at $previous"
fi
```

Save the printed path ending in `previous/activate`. If you expected a
previous generation and the script found none, check the Home Manager
profile location before proceeding. Resume the [work setup](../README.md#work-macbook).

To undo the update, run that saved path as the same user and open a fresh
shell. Restore mutable client files from your private backup separately.

## One-way access

The router prevents accidental selection. Processes under a single OS
login can still read that user's files, invoke tools directly and reuse
inherited credentials. Changing directories cannot revoke an existing
process's access. The following isolation design is optional and requires
separate provisioning.

1. Use distinct standard OS accounts or isolated VMs for restricted
   workloads. Keep separate home directories, keychains, SSH and agent
   sockets, cloud credentials and shell history. Keep administrative access
   outside the restricted accounts.
2. Designate a trusted reader explicitly. Give it read-only permission on
   a dedicated export folder from each approved source. Grant no reverse
   access. Keep work data out unless organizational policy allows sharing.
   Treat exports as untrusted data and avoid executing scripts from them.
3. On macOS, use [per-user folder permissions](https://support.apple.com/guide/mac-help/change-permissions-for-files-folders-or-disks-mchlp1203/mac).
   In Debian, keep exports on the Linux filesystem and apply per-user ACLs.
   [Windows-mounted files](https://learn.microsoft.com/en-us/windows/wsl/file-permissions)
   also depend on the Windows login. For stronger isolation use separate
   Windows accounts or VMs and review [automount and interoperability](https://learn.microsoft.com/en-us/windows/wsl/wsl-config).
   This repository's WSL setup enables Windows interoperability.
4. Test with harmless fixtures under each actual account. Confirm the reader
   can open the export, cannot write it and cannot access private files.
   Verify the restricted user cannot read the reader's home or another
   profile's exports. Repeat from a child process and through a symlink.
