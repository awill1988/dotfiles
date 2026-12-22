# macOS policy

`macbook-personal` applies the Darwin policy through
`system/darwin/system.nix:6`. Bootstrap configures Nix and shells without applying
desktop preferences. Neither target grants macOS administrators Nix daemon
trust; nix-darwin's root-only default remains in effect.

## Managed behaviour

| Module | Policy |
| --- | --- |
| `system/darwin/security.nix:1` | Inbound SSH disabled; firewall and stealth enabled; built-in apps automatically allowed; downloaded signed apps require approval; application exceptions remain available. Download quarantine and extension-change warnings enabled. Guest and console login disabled. Immediate screen-saver authentication and automatic macOS updates enabled. |
| `system/darwin/privacy.nix:1` | New-document saves default locally; login window requests a name and password instead of listing accounts. Existing iCloud synchronisation remains user-managed. |
| `system/darwin/desktop.nix:1` | Keyboard repeat and literal typing defaults; stable Spaces order; fewer window/Dock animations; no recent-app Dock section; Finder paths, status, extensions, and current-folder search. |
| `system/darwin/homebrew.nix:1` | Declared inventory installed without activation-time metadata updates, upgrades, or removal of undeclared software. System `brew.env` disables analytics across shell and activation contexts. Manual Homebrew commands retain normal update behaviour. |
| `system/darwin/posture.nix:1` | Installs the read-only `darwin-posture` command, scoped to the configured primary user for preference checks. |

The signed-app firewall policy may prompt when LAN-facing developer applications
first receive connections. Allow only applications needed for the workflow.
Stealth mode affects ping and other probes. Automatic update installation may
require restarts; review System Settings for the effective schedule and separate
security-data/background-security options. The native update preference alone
does not establish every update setting.

Homebrew reads `/etc/homebrew/brew.env` with system priority, including when
nix-darwin invokes it under the prefix owner's account. This follows
[Homebrew's configuration mechanism](https://docs.brew.sh/Homebrew-Package-Policies).
The file sets analytics policy, not package pinning. Homebrew and casks remain
mutable; review and run `brew update` and targeted `brew upgrade` commands
regularly for security maintenance. A new shell is not required for `brew.env`.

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
settings writes. Run it as the primary user; running under `sudo` leaves
per-user checks `unknown`. Evidence can contain process paths and network
addresses; review it before sharing.

`darwin-posture` exits `0` when every policy check matches, `1` when at least one
recognised check differs, and `2` when there are unknown checks and no recognised
mismatch. Missing preferences, denied access, command failures, timeouts, and
unrecognised output remain `unknown`. Listener/service observations are separate
from the policy result. A listener listing is limited by the invoking user's
permissions, and disabled-service overrides do not establish running state.

Use the `Build: macOS`, `Test: macOS policy`, `Run: macOS posture`, and
`Profile: macOS posture memory` editor tasks in `.vscode/tasks.json`. The posture
command is interpreted Python and has no debug/release build modes. JSON output
retains command evidence for diagnosis. To inspect elapsed time and memory:

```sh
/usr/bin/time -l ./result/sw/bin/darwin-posture --format json
python3 -m unittest discover -s scripts/darwin-posture -v
```

The `macOS Policy` workflow builds `system/darwin/ci.nix` against the locked
Darwin and Nixpkgs inputs. It evaluates the shared policy on a synthetic user,
without fetching unrelated application inputs or activating system settings.
The flake's `darwin-policy` check additionally checks the full real host.

## Activate and verify

Record the previous system with `readlink /run/current-system` and retain that
generation before switching:

```sh
sudo ./result/sw/bin/darwin-rebuild switch --flake .#macbook-personal
./result/sw/bin/darwin-posture
```

Activation requires root; posture inspection does not. Verification must include
the following behaviours in addition to preference readback:

1. Lock manually, start the screen saver, and sleep/wake. Confirm immediate
   authentication; set an appropriate idle-lock interval in System Settings.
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

Reactivate the retained system generation using the repository's Darwin
procedure. macOS preferences and firewall state persist independently of Nix
generations: an older generation that never declared a setting may not undo it.
For a policy rollback, explicitly declare the intended previous values and
rebuild; verify lock, firewall, login, updates, and new-document behaviour again.
Do not disable platform protections as a general troubleshooting step.

Darwin store optimisation remains disabled because of the documented APFS
failure in `system/common.nix:35`. Spotlight exclusion remains limited to
`/nix`. Sandbox builds, FSKit migration, outbound filtering, Homebrew pinning,
and concurrency tuning require separate compatibility or measurement trials.
