# nix-darwin configuration research

Repository source references describe the research baseline at
`19739abdf5d170721364784f866075cae6dbd667`. The implemented policy and operational
verification are documented in [macOS policy](../docs/macos.md).

Researched 2026-12-22 for `macbook-personal`, under the configured `personal`
profile. Recommendation: restore download quarantine, declare firewall and
screen-lock policy, reduce accidental cloud disclosure, and add verification of
macOS protections outside Nix's control. Trial build isolation and resource
tuning separately.

## Scope and evidence

Reviewed the working-tree configuration, upstream option implementations, five
public configuration repositories, and Apple, Homebrew, and mSCP documentation.
This is a qualitative sample, not evidence of community-wide adoption rates.
Repository examples establish declared choices, not successful runtime behavior.

Our input tracks `nix-darwin-25.11` in `flake.nix:9`; `flake.lock:123` pins
`ebec37af18215214173c98cf6356d0aca24a2585`. Candidate native options below were
checked against that revision. The rolling [online manual](https://nix-darwin.github.io/nix-darwin/manual/)
currently describes `27.05.b5cf18e`, so copying its options without checking our
pin would be unreliable. The research host reports macOS `26.6.2`.

No configuration was activated, dependencies updated, or live security posture
audited. Existing working-tree changes were left intact. A setting absent from
our declarations may already be enabled in macOS; absence means unmanaged here.

## Existing baseline

| Area | Repository evidence | Assessment |
| --- | --- | --- |
| Download quarantine | `system/darwin/system.nix:27` sets `LSQuarantine = false` | Highest-priority policy correction. |
| Authentication | `system/darwin/system.nix:16` enables Touch ID and reattachment | Already matches useful community practice; retain password authentication requirements. |
| Firewall and screen lock | No declarations found in the inspected Darwin modules | Declare desired policy and verify it after activation. |
| Daemon trust | `system/darwin/bootstrap.nix:8` trusts `@admin`; `flake.nix:103` includes all exported Darwin modules in the main host | Bootstrap trust also reaches the main host; review that boundary. |
| Binary caches | `system/common.nix:20` names the official cache and key | Preserve the narrow trust set unless a specific build need justifies expansion. |
| Disk maintenance | `system/common.nix:25` schedules weekly collection with seven-day retention | Already present; review retention against rollback needs. |
| Store optimisation | `system/common.nix:35` disables scheduled optimisation on Darwin, documenting an APFS incident | Preserve this host-specific exclusion; the incident was not reproduced in this research. |
| Spotlight | `system/darwin/system.nix:22` excludes `/nix` | Already scoped; avoid disabling indexing across the whole machine. |
| Homebrew | `system/darwin/homebrew.nix:54` enables activation-time metadata updates | Inventory is declared, but Homebrew resolution remains mutable. |
| Local services | `modules/home/agents/agent-tools/contextforge/default.nix:535` defaults to loopback | Good default; verify actual listeners independently. |

## Public repository findings

Links use the reviewed revisions so subsequent repository changes do not alter
the examples.

| Source | Observed choice | What to adopt or reject |
| --- | --- | --- |
| [ryan4yin/nix-darwin-kickstarter](https://github.com/ryan4yin/nix-darwin-kickstarter/blob/1823fa1d8df1032529ba517a06d79154a8f1862d/rich-demo/modules/system.nix) | Touch ID; immediate screen-saver password through custom preferences | Adopt the lock intent through our pin's native options. Touch ID is already covered. |
| [heywoodlh/nixos-configs](https://github.com/heywoodlh/nixos-configs/blob/51772c6b113c4a793be95744eeef04a082b29c25/darwin/roles/defaults.nix) | Firewall and stealth; all-incoming blocking; guest disabled; automatic OS updates; local document saves; reduced animations | Adopt selective policies. All-incoming blocking needs a separate developer-workflow trial. Do not copy its activation-shell `ulimit` as a persistent resource limit. |
| [lo1tuma/nix-config firewall](https://github.com/lo1tuma/nix-config/blob/828ddf44c4af7b944e9ab40a2a407a677f54ddcb/config/default.nix), [preferences](https://github.com/lo1tuma/nix-config/blob/828ddf44c4af7b944e9ab40a2a407a677f54ddcb/config/darwin.nix) | Firewall and stealth; local saves; sharing and Spotlight customisation; quarantine disabled; 180-second lock grace | Useful explicit policy coverage, mixed security tradeoffs. Reject disabled quarantine and the long lock grace for our proposed baseline. Hiding Siri's menu icon does not establish that Siri is disabled. |
| [dustinlyons/nixos-config](https://github.com/dustinlyons/nixos-config/blob/1b84d120cdbbad698e5ebbeda8921f29a1ce8b98/flake.nix) | `nix-homebrew`, locked tap inputs, immutable taps | Evaluate managed Homebrew ownership as a separate migration. It does not make every installed formula or cask immutable. |
| [nmasur/dotfiles](https://github.com/nmasur/dotfiles/blob/9bea57f2f605598f91a788f241e8b6c5f4fc2105/platforms/nix-darwin/modules/nmasur/presets/services/settings.nix) | Touch ID active; defaults and Gatekeeper-disabling examples commented out | Count only active configuration. Do not treat commented preferences or historical snippets as a deployed baseline. |

For security control selection, use the [macOS Security Compliance Project](https://github.com/usnistgov/macos_security)
alongside dotfiles. It provides selectable rules, profiles, documentation, and
verification tooling. Select rules applicable to our OS and workflows; do not
apply an entire institutional baseline without evaluating its effects.

## Recommended first implementation

These are proposed outcomes, not applied changes. Native option availability
does not prove that macOS `26.6.2` will honour every preference.

| Priority | Proposed policy | Implementation evidence and boundary | Verification |
| --- | --- | --- | --- |
| 1 | Restore downloaded-app quarantine | Change existing `system.defaults.LaunchServices.LSQuarantine` to enabled. Supported by the [pinned module](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/system/defaults/LaunchServices.nix). This does not retroactively quarantine existing files or prove Gatekeeper is active. | Read back preference; inspect quarantine metadata on a newly browser-downloaded test app; check Gatekeeper separately. |
| 1 | Enable application firewall and stealth | Use `networking.applicationFirewall`; decide signed-app automatic allowances explicitly. Start with normal app exceptions, then trial all-incoming blocking separately. All five controls exist in the [pinned module](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/networking/applicationFirewall.nix). | Read effective firewall settings; test a known allowed and denied connection from another machine. |
| 1 | Require immediate authentication after lock | Use `system.defaults.screensaver.askForPassword` and zero `askForPasswordDelay`, supported by the [pinned module](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/system/defaults/screensaver.nix). Choose an idle-lock interval separately. | Test manual lock, screen saver, and sleep/wake. Preference readback alone is insufficient. |
| 1 | Declare guest and remote-login policy | Disable guest login through [native login-window options](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/system/defaults/loginwindow.nix). Disable remote login through [native OpenSSH support](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/services/openssh.nix) if this host has no inbound SSH requirement. | Check login UI, Sharing settings, SSH service and listener state. |
| 2 | Default new documents to local storage | Use `NSDocumentSaveNewDocumentsToCloud` from the [pinned global preferences](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/system/defaults/NSGlobalDomain.nix). This changes default save behaviour, not existing iCloud synchronisation. | Open Save dialogs in relevant apps; review Desktop/Documents synchronisation separately. |
| 2 | Disable Homebrew analytics consistently | Set `HOMEBREW_NO_ANALYTICS=1` for interactive and activation contexts. An interactive shell variable alone does not cover every invocation. [Homebrew documentation](https://docs.brew.sh/Analytics) describes the supported opt-out. | Verify the variable in both contexts and inspect `brew analytics state`. |
| 2 | Establish an OS/security-update policy | The pin exposes [automatic macOS installation](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/system/defaults/SoftwareUpdate.nix). Separate major-version rollout decisions from prompt security-data and background-security updates. Avoid old custom keys presented as universal controls. | Confirm current Software Update UI and actual update history; document restart expectations. |
| 2 | Reduce daemon trust | Investigate a root-only trusted set while retaining ordinary authorised build access. The [Nix manual](https://nix.dev/manual/nix/stable/command-ref/conf-file.html#conf-trusted-users) warns that trusted users effectively have root-level power. Test remote-builder and development workflows before narrowing trust. | Inspect generated settings; run ordinary builds and required privileged operations with intended identities. |

Apple's firewall controls [incoming connections](https://support.apple.com/en-gb/guide/mac-help/-mh11783/mac).
They do not provide general outbound privacy enforcement. Stealth mode also
changes probe responses, so it can affect network diagnostics. Test device
deployment, LAN previews, AirDrop, and container port publishing before choosing
all-incoming blocking or stricter signed-app allowances.

## Integrity and privacy beyond defaults

Add a read-only posture report covering FileVault, SIP, authenticated-root/SSV,
Gatekeeper, firewall, update policy, sharing services, and unexpected listeners.
Report `unknown` when a check lacks access or cannot establish state. Keep any
remediation separate from that report.

[SIP](https://support.apple.com/guide/security/system-integrity-protection-secb7ea06b49/web),
[signed-system-volume protection](https://support.apple.com/en-lamr/guide/security/secd698747c9/web),
and [FileVault](https://support.apple.com/guide/security/volume-encryption-with-filevault-sec4c6dc1b6e/web)
protect different boundaries. A successful Darwin build establishes none of
their live states. Preserve these protections and review encryption/recovery
procedures outside ordinary preference activation.

For Siri, Dictation, analytics sharing, location services, and external
intelligence integrations, record desired behaviour and verify it in supported
macOS settings. Do not infer disabled functionality from hidden menu icons.
Apple now documents [Siri declarative management](https://support.apple.com/guide/deployment/siri-declarative-configuration-depd52711294/1/web/1.0)
and [version-specific management changes](https://support.apple.com/en-euro/guide/deployment/depd638aa061/web).
Managed-device controls are not interchangeable with arbitrary local `defaults`
writes. An unmanaged personal machine may require manual steps.

Keep camera, microphone, screen recording, Accessibility, and Full Disk Access
grants narrow. Apple's [PPPC documentation](https://support.apple.com/guide/deployment/privacy-preferences-policy-control-payload-dep38df53c2a/web)
defines managed permissions and consent limits. Do not write directly to TCC
databases or broadly pre-authorise developer tools to make setup appear complete.

For outbound control, optionally evaluate [LuLu](https://objective-see.org/products/lulu.html).
Its documented installation requires user approval of its system extension and
network filter. Evaluate VPN compatibility and rule handling for changing Nix
store paths before adopting it. Do not assume installing a cask completes setup.

## Separate trials

| Trial | Why it fits this repository | Acceptance criterion |
| --- | --- | --- |
| Nix build sandboxing | Our [pinned Nix module](https://github.com/nix-darwin/nix-darwin/blob/ebec37af18215214173c98cf6356d0aca24a2585/modules/nix/default.nix) defaults `sandbox` to disabled. Local overlays warrant an isolation trial. | Build representative local derivations, not only cached outputs, and exercise the full Darwin build. Attribute failures before changing the baseline. Build isolation is not runtime app isolation. |
| macFUSE FSKit backend | `system/darwin/homebrew.nix:66` installs macFUSE. Upstream documents a [user-space backend](https://github.com/macfuse/macfuse/wiki/Getting-Started) without kernel-extension security changes. | Identify actual consumers; test mounts, write/read integrity, permissions, and unmount/recovery. Check current backend limitations and fixes in [release notes](https://macfuse.github.io/2026/10/17/macfuse-5.5.0.html). Do not assume every FUSE client supports it. |
| Controlled Homebrew updates | Activation currently updates metadata; GUI packages and Nix packages have different lifecycle guarantees. [nix-homebrew](https://github.com/zhaofengli/nix-homebrew/blob/main/README.md) can pin Homebrew and taps. | Separate routine activation from reviewed updates while keeping security updates timely. Verify current tap/cask compatibility; [issue 148](https://github.com/zhaofengli/nix-homebrew/issues/148) documents a real integration failure, not a universal current failure. |
| Build concurrency | The pin defaults `max-jobs` to `auto` and per-build `cores` to zero/all cores. Parallel builds can contend with the interactive workload. | Measure representative build runtime, peak memory, swap growth, and UI responsiveness. Choose host values from those measurements; leave defaults if no improvement appears. |
| Background-service budgets | ContextForge has persistent agents and a two-minute setup interval (`modules/home/agents/agent-tools/contextforge/default.nix:785`). | Measure idle CPU, memory, wakeups, and crash/restart frequency before changing intervals or launchd policy. Preserve on-demand operation for heavy tools. |
| UI responsiveness | Community configurations reduce window/Dock animation and recent-app clutter. | Treat these as user preferences; verify perceived benefit. Do not claim a measured compute or battery improvement without measurements. |

## Changes to avoid

- Global quarantine removal, disk-image verification bypasses, or disabling
  Gatekeeper to accommodate one application. Apple's [Gatekeeper documentation](https://support.apple.com/guide/security-pdf/gatekeeper-and-runtime-protection-sec5599b66df/web)
  explains its downloaded-software checks.
- Extra binary caches and signing keys copied from somebody else's dotfiles.
- Restating `require-sigs`: it is already enabled by our pinned module's default.
  Prefer verifying that invariant to adding redundant configuration.
- Unmeasured `sysctl`, file-descriptor, sleep, or indexing tweaks. A `ulimit`
  issued inside activation affects that process context, not all future apps.
- Restoring Darwin store optimisation despite our documented exclusion.
- Automatic Homebrew cleanup that removes undeclared software before inventory
  ownership has been agreed.

## Implementation and verification sequence

1. Implement quarantine, firewall, and lock policy as one reviewable Darwin
   change. Resolve required inbound workflows before changing remote login.
2. Add local-save and analytics policy, then settle update cadence and trust
   boundaries. Use named domain states if introducing repository policy options;
   do not introduce boolean parameters or new boolean policy interfaces.
3. Add posture reporting and documented manual verification. Perform sandbox,
   FSKit, Homebrew migration, and resource trials independently.

For each implementation, run `nix fmt -- --check`, `nix flake check`, and
`nix build .#darwinConfigurations.macbook-personal.system`. Inspect generated
preferences and launchd configuration before activation. Then use the
repository's documented Darwin switch procedure and complete the runtime checks
in the recommendation table. Successful evaluation and build are not proof of
privacy enforcement. Removing a declaration can leave the last written macOS
preference behind; define explicit rollback values and verify them.

No implementation checks were run for this research-only document. Source
retrieval and option inspection were completed; runtime effectiveness remains
unverified.

## Documentation follow-up

Repository instructions describe `home/config/nvim/lua/ext/keymaps.lua`, while
the current tree uses `home/config/nvim/lua/core/keymaps.lua`. Review that stale
path separately; it was not changed as part of this research.
