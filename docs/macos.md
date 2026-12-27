# macOS policy

The [work Mac](../README.md#work-macbook) runs standalone Home Manager.
The system policy and recovery commands below apply to personal Macs only.

`macbook-personal` applies the Darwin policy through
`system/darwin/system.nix:6`. Bootstrap configures Nix and shells without applying
desktop preferences. Neither target grants macOS administrators Nix daemon
trust; nix-darwin's root-only default remains in effect.

## Managed behaviour

| Module | Policy |
| --- | --- |
| `system/darwin/security.nix:1` | Inbound SSH disabled; firewall and stealth enabled; built-in apps automatically allowed; downloaded signed apps require approval; application exceptions remain available. Download quarantine and extension-change warnings enabled. Guest and console login disabled. Five-minute display idle on all power sources, immediate authentication, and automatic update check/download/installation preferences enabled. |
| `system/darwin/privacy.nix:1` | New-document saves default locally; login window requests a name and password instead of listing accounts. Existing iCloud synchronisation remains user-managed. |
| `system/darwin/desktop.nix:1` | Keyboard repeat and literal typing defaults; stable Spaces order; fewer window/Dock animations; no recent-app Dock section; Finder paths, status, extensions, and current-folder search. |
| `system/darwin/homebrew.nix:1` | Declared inventory installed without activation-time metadata updates, upgrades, or removal of undeclared software. System `brew.env` disables analytics across shell and activation contexts. Manual Homebrew commands retain normal update behaviour. |
| `system/darwin/posture.nix:1` | Installs read-only `darwin-posture` and explicit `darwin-policy-recovery prepare`/`restore` operations. User preference checks remain scoped to the primary user. |

The signed-app firewall policy may prompt when LAN-facing developer applications
first receive connections. Allow only applications needed for the workflow.
Stealth mode affects ping and other probes. Automatic update installation may
require restarts; review System Settings for the effective schedule and separate
security-data/background-security options. Preference readback does not
establish completed update installation or whether
new updates are available. Power-management assertions, such as `caffeinate`,
can inhibit display idle; verify the unattended behavior used in your workflow.

Homebrew reads `/etc/homebrew/brew.env` with system priority, including when
nix-darwin invokes it under the prefix owner's account. This follows
[Homebrew's configuration mechanism](https://docs.brew.sh/Homebrew-Package-Policies).
The file sets analytics policy, not package pinning. Homebrew and casks remain
mutable; review and run `brew update` and targeted `brew upgrade` commands
at least weekly for security maintenance. Triage relevant critical advisories
immediately rather than waiting for that cadence. A new shell is not required
for `brew.env`.

## Build and inspect

```sh
nix fmt -- --check
nix flake check
nix build .#checks.aarch64-darwin.darwin-policy --out-link result-policy
nix build .#darwinConfigurations.macbook-personal.system
./result/sw/bin/darwin-posture --format json
```

Running the new binary before activation reports the current system, not the
unapplied policy. It performs no remediation, downloads, privilege changes, or
settings writes. Run it as the primary user. SSH inspection combines the explicit
launchd override with job state without elevating the command. Missing or denied
evidence remains `unknown`; an absent job alone never proves a disabled service.

`darwin-posture` defaults to a minimal summary and does not collect the listener
or app-exception inventories. Explicit diagnostic mode collects raw evidence:

```sh
./result/sw/bin/darwin-posture --detail diagnostic --format json
```

Diagnostic evidence can contain account names, process paths, and endpoints.
Keep any saved output private and inspect it before sharing. JSON schema version
`2` exposes `coverage`, separates `maintenance` from control results, and names
the OS-install preference `macos_installation_preference`. Summary output omits
raw evidence and invoking/expected account names.

Exit `0` means evaluated controls match, `1` means a recognised mismatch, and `2`
means unknown checks without a recognised mismatch. `coverage` explicitly marks
runtime enforcement, network exceptions, and update availability as unverified.
Maintenance history reports the latest visible macOS installation and flags a
review after 30 days; it does not assert that a newer update exists. A successful
report is not a network isolation or vulnerability assessment.

Use the `Build: macOS`, `Test: macOS policy`, `Run: macOS posture`, and
`Profile: macOS posture memory` editor tasks in `.vscode/tasks.json`. The posture
command is interpreted Python and has no debug/release build modes. Diagnostic
JSON output retains command evidence for diagnosis. To inspect elapsed time and
memory:

```sh
/usr/bin/time -l ./result/sw/bin/darwin-posture --format json
python3 -m unittest discover -s scripts/darwin-posture -v
```

The `macOS Policy` workflow builds `system/darwin/ci.nix` against the locked
Darwin and Nixpkgs inputs. It evaluates the shared policy on a synthetic user,
without fetching unrelated application inputs or activating system settings.
The flake's `darwin-policy` check additionally checks the full real host.

## Save a personal Mac checkpoint

Run this from the checkout after building the personal system. It requires
an existing nix-darwin installation with `/run/current-system`. For a first
install, keep a full Mac backup and go directly to [activation](#activate-and-verify).

Prepare a private snapshot before switching. The command captures only selected
managed preference keys, preserving typed values and absence; firewall modes
and the current app-exception inventory; display-idle settings; and SSH state.
It aborts if required evidence cannot be captured. It GC-roots both the previous
system and the recovery package, so the command remains available if activation
fails or normal generation collection runs.

```sh
policy_snapshot="$HOME/.local/state/darwin-policy/$(date -u +%Y%m%dT%H%M%SZ)"
./result/sw/bin/darwin-policy-recovery prepare "$policy_snapshot"
nix-store --query --roots "$(readlink "$policy_snapshot/generation")"
nix-store --query --roots "$(readlink "$policy_snapshot/recovery")"
```

The directory has mode `0700` and `snapshot.json` has mode `0600`. Repeating
`prepare` for the same complete preparation preserves the original snapshot;
use a new directory for a subsequent rollout. An incomplete snapshot is never
overwritten or treated as ready. The editor's preparation task prompts for a
snapshot name. Snapshot capture and rooting do not activate the proposed policy.

Save the printed snapshot path for [rollback](#rollback). If preparation
failed, stop before switching.

## Activate and verify

```sh
sudo ./result/sw/bin/darwin-rebuild switch --flake .#macbook-personal
./result/sw/bin/darwin-posture
```

Use administrator privileges for the switch. Run the posture check from
your normal login. Verification must include
the following behaviours in addition to preference readback:

1. Lock manually, start the screen saver, and sleep/wake. Confirm immediate
   authentication and display sleep within five idle minutes on battery and AC.
   Check `pmset -g assertions` if a process inhibits idle behavior.
2. Confirm Remote Login is off, then test denied inbound SSH from another
   machine. Test a deliberately allowed LAN application and a denied one; test
   device deployment and container-published ports used in development.
3. Inspect login options and Software Update settings. Confirm update history
   after the next update cycle; enabling a preference is not evidence of an
   installed update.
4. Check quarantine metadata on a newly browser-downloaded test application and
   verify Gatekeeper separately. Existing downloads are not retroactively
   quarantined. Verify extension-change prompts in Finder.
5. Open a new document Save dialog and inspect its default destination. Review
   existing iCloud Desktop/Documents sync separately. Check `brew analytics state`
   in the normal shell and under the configured prefix owner's clean environment.
6. Run an ordinary Nix build without `sudo`. Check that the daemon trusts only
   `root`; workflows needing trusted-only settings must use explicit elevated
   administration. Test any remote-builder workflow before relying on it.

SIP, authenticated-root/SSV, FileVault, and Gatekeeper are inspected but not
enabled or reconfigured by this module. Secure Boot, FileVault recovery,
Time Machine restore testing, Siri/Dictation, external intelligence integrations,
analytics sharing, location, and TCC permission grants need supported macOS
settings or device management. Do not treat an all-passing preference report as
proof of network isolation or runtime privacy enforcement.

## Rollback

The snapshot and two GC roots preserve different recovery boundaries:

```mermaid
flowchart LR
  snapshot[Private snapshot] --> values[Selected mutable settings]
  snapshot --> previous[GC-rooted previous system]
  snapshot --> recovery[GC-rooted recovery package]
  previous --> activation[Previous generation activation]
  recovery --> restore[Selected settings restoration]
```

Preparation reads settings; activation and restoration are explicit operations:

```mermaid
sequenceDiagram
  participant Owner
  participant Recovery
  participant Native as macOS settings
  participant Nix as Nix store
  Owner->>Recovery: prepare as primary user
  Recovery->>Native: read selected settings
  Recovery->>Nix: root previous system and recovery package
  Recovery-->>Owner: private snapshot ready
  Owner->>Native: activate as root
  Owner->>Recovery: restore as root if recovery is needed
  Recovery->>Native: restore selected settings
```

Failures retain the artifact for independent recovery:

```mermaid
stateDiagram-v2
  [*] --> Unprepared
  Unprepared --> Prepared: successful capture and rooting
  Prepared --> Activated: successful activation
  Prepared --> Partial: activation failure
  Partial --> Restored: previous activation and selected restoration
  Activated --> Restored: requested rollback
  Restored --> Restored: repeat restoration
```

Darwin activation changes mutable settings before publishing the new generation;
a later failure can leave mixed state. The retained system and selected mutable
settings are recovered independently. Use the absolute snapshot path printed by
`prepare`, including after a failed activation:

```sh
sudo "$policy_snapshot/generation/activate"
sudo "$policy_snapshot/recovery/bin/darwin-policy-recovery" restore "$policy_snapshot"
```

If generation activation fails, the retained recovery command can still restore
the selected settings. It validates the manifest, host identity, file ownership,
permissions, typed values, and complete key set before issuing settings writes.
Failures retain the artifact for retry. Repeated restoration is safe, including
deleting a managed key that was previously absent. Only display-idle settings
are restored from the power configuration; other power settings are untouched.

Recovery restores the prior SSH runtime state. A previously absent SSH job with
no explicit override is restored as explicitly disabled, preserving its off
state without resetting other services' overrides. Firewall exceptions are
recorded for manual comparison, not automatically added or deleted: the policy
manages global firewall controls, and user approval prompts can change the app
list independently. Recheck exceptions and runtime behavior after recovery.
Keep both roots and the private snapshot until the rollout is accepted.

Darwin store optimisation remains disabled because of the documented APFS
failure in `system/common.nix:35`. Spotlight exclusion remains limited to
`/nix`. Sandbox builds, FSKit migration, outbound filtering, Homebrew pinning,
and concurrency tuning require separate compatibility or measurement trials.

## Isolated CI workers

Keep the personal laptop on `macbook-personal`. It runs the controller
and can host a disposable guest. Use `mac-runner` only on the second
Mac. It has no personal Home Manager profile. Build on a trusted host
with access to the private input before switching either system.

```sh
nix build --no-link .#darwinConfigurations.macbook-personal.system
nix build --no-link .#darwinConfigurations.mac-runner.system
```

Review administrator activation first. It provisions `_macci` with
UID and GID 470, a restricted privileged Softnet binary and a fixed
worker command. Only the hybrid operator can invoke that command locally
without a password as `_macci`. Keep personal credentials on the controller.

Follow the [pinned worker guide](https://github.com/awill1988/gh-runner-local/blob/0d0a00fc7537279196056132568b33234bab2c1f/README.md)
for image requirements and SSH restrictions. From a trusted organization
checkout, run `gh-runner-local setup hybrid`, then
`gh-runner-local smoke savior` and `gh-runner-local doctor`. On the second Mac
run `gh-runner-local setup worker` and pin its SSH host key. On the controller,
run `gh-runner-local enroll ALIAS` and repeat
the smoke test. Confirm one job only after reviewing its revision.

To sandbox the controller daemon in Docker while reusing the host `_macci`
`Tart` (`Virtualization.framework` + `Softnet`) worker without installing QEMU
on the Mac host, run `docker compose up -d --build` from the `gh-runner-local`
checkout (`compose.yaml` + `compose.override.yaml`). Set
`GH_RUNNER_LOCAL_SECRETS_DIR` to an external private directory containing
`github_token`, `control_token`, a dedicated `worker_ssh_key` restricted
in `_macci`'s `authorized_keys` to `restrict,command="/run/current-system/sw/bin/gh-runner-local-worker"`,
and pinned `worker_known_hosts`. Query and approve delayed jobs over the
loopback-only control API (`127.0.0.1:9470`) with `gh-runner-local health`,
`gh-runner-local offers`, `gh-runner-local approve OFFER_ID --sha SHA`, or
optionally run `gh-runner-local notify-bridge` on the Mac host for native approval dialogs. For
isolated Ubuntu ARM64 or x64 QEMU guests, layer `compose.qemu.yaml`.
For synthetic guest verification, layer `compose.harness.yaml` and optionally
`compose.harness-x64.yaml`. Production image verification is a separate gate.

Before activating the renamed module, drain active jobs, stop the old controller,
and run `gh-runner-local migrate` as the owner of each state root. Migrate the
system worker root `/private/var/db/mac-ci` separately to
`/private/var/db/gh-runner-local`; its nested worker state migrates with it.
The `_macci` UID/GID remains `470`. Migration preserves identity and history,
pauses enrollment, expires approvals, and requires fresh image qualification
and smoke results. Keep the pre-migration backup and the previous Darwin
generation for rollback. Do not run both versions concurrently.

The pinned runner revision is on its integration branch pending production
guest verification. Build the Darwin configurations for review; activation
remains gated on that verification. The controller prefers native capacity and
allows QEMU emulation for Ubuntu x64; each job still requires explicit approval.

To roll back, drain active jobs with `gh-runner-local uninstall`, remove the worker
key, disable the managed helper as described in the guide and revert the
Darwin generation. The controller preserves evidence and guest templates.
