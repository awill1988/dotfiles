# Debian WSL policy

The `wsl-debian-personal` target retains Debian and standalone Home Manager.
Activation installs user packages and reviewed Windows assets. It does not
elevate, write Windows settings, register tasks, bind devices, change Defender,
or restart WSL. System setup is explicit and separate from activation.

## Boundaries

```mermaid
flowchart LR
  flake[WSL flake target] --> hm[Home Manager assets and commands]
  hm --> host[wsl-host: Windows user settings]
  hm --> system[wsl-system: explicit Debian root setup]
  hm --> reviewed[Reviewed administrator deployment]
  reviewed --> binder[SYSTEM binding task]
  reviewed --> attach[Limited Windows user attachment task]
  binder --> reader[Explicit USB instance identity]
  attach --> reader
```

`wsl.network_mode` is `mirrored` by default; set it to `nat` in the WSL
target for an explicit compatibility profile. Both profiles require Windows
11 build `22621` or later and Store WSL `2.0.9` or later. There is no silent
fallback. The existing GPU/ONNX paths remain in the WSL flake target.

Mirrored networking shares the Windows host's network interfaces and supports
localhost access across Windows and Linux. It is the closest supported model
to a Windows host on the network. It does not make Linux services identical to
Windows processes or grant unrestricted inbound access. Windows and Hyper-V
firewall policy still applies; this policy opens no inbound rules.

The host plan sets `firewall=true`, `dnsTunneling=true`, and `autoProxy=true`.
RAM is `max(1, floor(physical_bytes / (3 * 1 GiB)))` GiB and CPUs are
`max(1, floor(logical_processors / 2))`. These are global WSL VM limits shared
by all distributions, not reserved allocations or per-distro quotas.
`autoMemoryReclaim=gradual` belongs in `[experimental]`. Misplaced old reclaim
and sparse settings are removed from `[wsl2]`; unrelated settings, including
any existing correctly placed `sparseVhd`, remain operator-owned. No disk
conversion, compaction, swap tuning, kernel flags, or blanket Defender
exclusions are applied. Duplicate sections or keys stop setup before edits.

## Build and prepare recovery

Run from the Debian WSL target. Use a new snapshot name for each rollout.
Save the current Home Manager generation before activating a replacement:

```bash
mkdir -p "$HOME/.local/state/wsl-policy/pre-overhaul"
profile="$HOME/.local/state/nix/profiles/home-manager"
test -e "$profile" || profile="$HOME/.nix-profile"
nix-store --add-root "$HOME/.local/state/wsl-policy/pre-overhaul/home-generation" \
  --indirect --realise "$(readlink -f "$profile")"
nix build .#homeConfigurations.wsl-debian-personal.activationPackage
./result/activate
```

Confirm that the selected profile is the previous Home Manager generation
(contains `activate`), rather than an unrelated Nix profile. Its GC root
retains that generation until recovery is no longer needed. If bootstrap is
the first Home Manager installation, there is no previous generation to root.
Keep the checkout and new generation during rollout.

```bash
wsl-host -Operation plan
wsl-host -Operation apply -Snapshot 'C:\Users\YOUR_USER\AppData\Local\wsl-policy-pre-overhaul'
wsl-system plan
sudo "$(command -v wsl-system)" bootstrap --snapshot /var/lib/wsl-policy/pre-systemd
```

The Windows profile and SID are discovered from the invoking Windows account;
the distro must match its exact WSL 2 registration. The snapshot path is
explicit and its parent must exist on local Windows storage. Backups retain
original `.wslconfig` bytes or its prior absence. A private Windows ACL limits
snapshot access to that user, Administrators, and SYSTEM.
Host restore validates snapshot identity and permissions without parsing the
current INI or requiring working WSL networking/version discovery.
The host snapshot also retains user-level recovery scripts on Windows storage.
If WSL cannot start, invoke the snapshot's `host.ps1` directly from ordinary
Windows PowerShell with `-DistroName Debian -Operation restore -Snapshot <path>`;
use the exact distro name originally selected. No elevation is required.

`bootstrap` merges only `/etc/wsl.conf`: native systemd, generated DNS,
Windows interoperability/PATH, and the configured Linux default user. Linux
snapshots require root-owned directories without group or other write access.
No script changes `/etc/resolv.conf` itself. A manually pinned resolver or
VPN policy still needs explicit review and DNS testing.

Close or save work in every distro. From Windows PowerShell, run `wsl --shutdown`
when it is safe to stop **all** WSL distributions. Reopen Debian and then run:

```bash
sudo "$(command -v wsl-system)" apply --snapshot /var/lib/wsl-policy/pre-pcsc
wsl-host -Operation install-fonts
wsl-posture
wsl-host -Operation inspect
```

`apply` installs the pinned Nix PCSC unit and always enables/starts it, including
when the unit file is already current. It refreshes a stale unit and refuses an
active Debian `pcscd.service` or `pcscd.socket`. Choose one provider explicitly;
the script does not disable another provider. Snapshots retain original files,
service startup/runtime state, and GC roots for old/new PCSC store references.
Failures stop the command; a completed snapshot remains available after a
partial apply. Inspect it before recovery. New snapshots make repeated setup
safe; an existing snapshot is never overwritten.

## Protected USB automation

Install `usbipd-win` version `5` or later separately using its reviewed MSI.
Inspect the MSI's machine-wide service and firewall rule. This policy does not
install packages, broaden that firewall rule, or assume a first smart-card reader.
From WSL, list devices with `wsl-host -Operation devices` and explicitly select
the complete `InstanceId`, including its serial/instance suffix. A bus ID alone
is insufficient. Some devices have port-dependent identities; moving such a
device requires deliberate reselection. USB identity matching is not hardware
authentication.

Copy the Windows assets from `~/.local/share/wsl-policy/windows` into a local
review directory. Review all code before using it as administrator. From an
explicitly elevated **Windows PowerShell** session, create
`C:\Program Files\dotfiles-wsl`, owned by Administrators with inherited write
access removed; grant SYSTEM/Administrators full control and Users read/execute.
For a new deployment, use the following native commands to establish that ACL
**before** copying reviewed files as data (replace the source path):

```powershell
$deployment = 'C:\Program Files\dotfiles-wsl'
New-Item -ItemType Directory -Path $deployment -ErrorAction Stop
icacls.exe $deployment /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX'
if ($LASTEXITCODE -ne 0) { throw 'deployment ACL update failed' }
foreach ($name in @('admin.ps1', 'usb-worker.ps1', 'policy.psm1')) {
    Copy-Item -LiteralPath (Join-Path 'C:\reviewed-wsl-assets' $name) -Destination $deployment
}
icacls.exe $deployment /setowner '*S-1-5-32-544' /T
if ($LASTEXITCODE -ne 0) { throw 'deployment owner update failed' }
```

Keep these files owned by Administrators. Never invoke privileged code from
WSL/UNC, Temp, or a user-writable directory. Back up an existing protected
deployment before replacing code; task snapshots retain definitions and
manifests and task ACLs, not prior script versions.

Create a new snapshot directory through the installer, beneath the protected
deployment. Pass the normal Windows user's SID (`whoami /user` in that user's
session), exact distro name, and chosen instance identity:

```powershell
& 'C:\Program Files\dotfiles-wsl\admin.ps1' -Operation install-usb `
  -UserSid 'S-1-5-21-REPLACE_WITH_REAL_SID' -DistroName 'Debian' `
  -InstanceId 'USB\VID_1050&PID_0407\REPLACE_WITH_INSTANCE' `
  -Snapshot 'C:\Program Files\dotfiles-wsl\pre-usb'
```

The target user's registry hive must be loaded. Scripts and all parent paths
are checked for ownership, write grants, and reparse points. The installer
uses fixed system PowerShell/ScheduledTasks modules and a protected usbipd
executable. Tasks cannot be edited by the target user. One SYSTEM task only
binds the explicitly selected connected identity. A separate limited user task
starts the named distro and attaches that same device. Neither task copies or
executes user code as SYSTEM. At logon they repeat every minute, with a
45-second execution bound and no overlapping instances, handling insertion and
binding races. Devices absent or ambiguous cause failure and a later retry;
there is no fallback reader selection. Fonts use a separate explicit user command.

```mermaid
sequenceDiagram
  participant User as Windows user logon
  participant Scheduler as Task Scheduler
  participant Binder as SYSTEM binder
  participant Attach as Limited user attachment
  participant USB as usbipd JSON state
  User->>Scheduler: logon trigger and minute retries
  Scheduler->>Binder: protected script and manifest
  Binder->>USB: resolve exact InstanceId and bind current BusId
  Scheduler->>Attach: same protected manifest
  Attach->>USB: verify sharing and resolve identity again
  Attach->>Attach: start named WSL 2 distro
  Attach->>USB: attach selected device to WSL
```

USB sharing is machine-wide. Once attached to WSL 2, a device is accessible to
other WSL 2 distributions; the named distro selects startup/attachment context,
not a security isolation boundary. An already attached device is left alone;
inspect `usbipd state` if attachment context is uncertain.

If the legacy `wsl-on-logon` task exists, installation stops. Export its XML,
verify the target principal and expected
`AppData\Local\WslOnLogon\wsl-on-logon.ps1` action, and explicitly unregister
that exact task. Preserve its script/XML for rollback. Do not delete a task
whose ownership/action differs. Existing Defender exclusions also survive
activation. To remove only the four old repository defaults, explicitly run
the protected `admin.ps1 -Operation clean-defender -UserSid ... -Snapshot ...`.
The command prints and backs up the matching entries; management policy or
tamper protection failures stop it. Unrelated exclusions are preserved.

## Verification and recovery

`wsl-posture` and `wsl-host -Operation inspect` are read-only. JSON exit codes
are `0` for pass, `1` for failure, `2` for unknown. A matching file is not proof
of effective networking, resources, task ACLs, DNS, or device runtime. Missing
access produces unknowns. Host inspection checks firewall and legacy exclusions;
it intentionally cannot report an overall pass before runtime verification.
Diagnostics are opt-in: `wsl-posture --detail diagnostic` includes listeners;
`wsl-host -Operation inspect -Detail diagnostic` includes host paths/configuration.
Keep diagnostic output private when sharing reports.

Before completing a Windows rollout, verify DNS/VPN/proxy behavior, Windows to
Linux localhost and LAN access with the intended firewall rules, Windows memory
headroom, `nproc`, `/proc/meminfo`, `systemctl status nix-daemon pcscd-wsl`,
Task Scheduler principals/actions/security descriptors and last result, reader
unplug/replug, and smart-card operations. Test both Windows PowerShell 5.1 and
PowerShell 7 portable tests. Do not treat CI on a hosted runner as a WSL or
hardware integration test.

```mermaid
stateDiagram-v2
  [*] --> AssetsInstalled: home activation
  AssetsInstalled --> Planned: explicit plan
  Planned --> BackedUp: new private snapshot and GC roots
  BackedUp --> Configured: explicit apply
  Configured --> Restarted: operator saves work and restarts WSL
  Restarted --> Verified: runtime and reader checks
  Configured --> Restored: explicit restore
  Restored --> Restarted: operator restarts and rechecks
  Verified --> [*]
```

Restore independent layers with their corresponding snapshots:

```bash
wsl-host -Operation restore -Snapshot 'C:\Users\YOUR_USER\AppData\Local\wsl-policy-pre-overhaul'
sudo "$(command -v wsl-system)" restore --snapshot /var/lib/wsl-policy/pre-pcsc
sudo "$(command -v wsl-system)" restore --snapshot /var/lib/wsl-policy/pre-systemd
"$HOME/.local/state/wsl-policy/pre-overhaul/home-generation/activate"
```

Use protected `admin.ps1 -Operation restore-usb` or `restore-defender` with the
same SID and snapshot to restore saved tasks/manifest or exclusions. Restore
the backed-up protected code separately when reverting versions. The USB
snapshot retains task XML and its owner/group/access descriptor separately.
To undo new device sharing, explicitly run administrator
`usbipd unbind --busid <verified-current-busid>` after checking identity; detach
with `usbipd detach --busid <verified-current-busid>`. No restore operation
silently detaches a working reader or restarts WSL. A prior failed service's
process failure cannot be recreated; recovery restores files and enabled/active
intent. Verify runtime after restarting. Retain snapshots/GC roots until the
rollout or recovery has been verified, then remove them deliberately.

## Development commands

Run `nix fmt -- --check` and `nix flake check` before pushing. The focused check
uses only the lockfile's public Nixpkgs/Home Manager inputs:

```bash
nix build --impure --no-link --file home/wsl/ci.nix
python3 -m unittest discover -s home/wsl/linux -v
pwsh -NoProfile -File home/wsl/windows/test-policy.ps1
/usr/bin/time -v wsl-posture
```

The scripts have one execution mode, with summary/diagnostic output rather
than separate debug/release artifacts. On macOS, use `/usr/bin/time -l` for
portable test memory profiling. Build and activate the full Linux generation
on the WSL host; macOS cannot locally build an `x86_64-linux` closure without
an authorized Linux builder. The CI policy evaluation is deliberately minimal
and cannot establish success of the complete developer profile.

See [the public-repository review](../research/wsl2-configuration-review.md)
for source pins and rejected configuration patterns.
