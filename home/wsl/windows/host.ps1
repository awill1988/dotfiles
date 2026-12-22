param(
    [Parameter(Mandatory=$true)][string]$DistroName,
    [ValidateSet('mirrored','nat')][string]$NetworkMode = 'mirrored',
    [ValidateSet('plan','apply','restore','inspect','devices','install-fonts')][string]$Operation = 'inspect',
    [string]$Snapshot,
    [ValidateSet('summary','diagnostic')][string]$Detail = 'summary'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Import-Module (Join-Path $PSScriptRoot 'policy.psm1') -Force -DisableNameChecking

$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$profile_path = [Environment]::GetFolderPath('UserProfile')
$config_path = Join-Path $profile_path '.wslconfig'
assert_distro $DistroName
$wsl = Join-Path $env:SystemRoot 'System32\wsl.exe'
$version_text = (& $wsl --version) -join "`n"
if ($LASTEXITCODE -ne 0 -or $version_text -notmatch '(\d+\.\d+\.\d+)') { throw 'cannot establish Store WSL version' }
$wsl_version = [version]$Matches[1]
$build = [int](Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').CurrentBuildNumber
# One supported capability floor keeps NAT and mirrored profiles equally verifiable.
if ($build -lt 22621 -or $wsl_version -lt [version]'2.0.9') { throw 'Windows 11 22H2 and WSL 2.0.9 or later are required' }
$computer = Get-CimInstance -ClassName Win32_ComputerSystem
$processors = @(Get-CimInstance -ClassName Win32_Processor | ForEach-Object { $_.NumberOfLogicalProcessors } |
    Measure-Object -Sum)[0].Sum
$changes = host_changes $NetworkMode $computer.TotalPhysicalMemory $processors
$current = if (Test-Path -LiteralPath $config_path) {
    assert_no_reparse $config_path
    [IO.File]::ReadAllText($config_path)
} else { '' }
$desired = patch_ini $current $changes

switch ($Operation) {
    'plan' { $desired; break }
    'apply' {
        if (!$Snapshot) { throw 'apply requires -Snapshot with a new local directory' }
        private_directory $Snapshot $sid
        $snapshot_path = Join-Path $Snapshot 'host.json'
        $saved = @{ schema_version = 1; sid = $sid; distro = $DistroName;
            machine = [Environment]::MachineName; config_state = 'absent'; config_bytes = '' }
        if ([IO.File]::Exists($config_path)) {
            $saved.config_state = 'present'
            $saved.config_bytes = [Convert]::ToBase64String([IO.File]::ReadAllBytes($config_path))
        }
        atomic_text $snapshot_path ($saved | ConvertTo-Json)
        atomic_text $config_path $desired
        'host configuration saved; explicitly shut down WSL when all distro workloads may be stopped'
    }
    'restore' {
        if (!$Snapshot) { throw 'restore requires -Snapshot' }
        assert_private_snapshot $Snapshot $sid
        $snapshot_path = Join-Path $Snapshot 'host.json'
        assert_private_snapshot $snapshot_path $sid
        $saved = [IO.File]::ReadAllText($snapshot_path) | ConvertFrom-Json
        if ($saved.schema_version -ne 1 -or $saved.sid -ne $sid -or $saved.distro -cne $DistroName -or
            $saved.machine -cne [Environment]::MachineName) { throw 'snapshot identity mismatch' }
        if ($saved.config_state -eq 'present') {
            $bytes = [Convert]::FromBase64String($saved.config_bytes)
            # Preserve the original encoding and bytes during recovery.
            $temporary = Join-Path $profile_path ([IO.Path]::GetRandomFileName())
            try {
                [IO.File]::WriteAllBytes($temporary, $bytes)
                if (Test-Path -LiteralPath $config_path) { [IO.File]::Replace($temporary, $config_path, $null) }
                else { [IO.File]::Move($temporary, $config_path) }
            } finally { if (Test-Path -LiteralPath $temporary) { [IO.File]::Delete($temporary) } }
        } elseif ($saved.config_state -eq 'absent') {
            if (Test-Path -LiteralPath $config_path) { [IO.File]::Delete($config_path) }
        } else { throw 'invalid saved configuration state' }
        'host file restored; explicitly restart WSL and verify effective behavior'
    }
    'devices' { usb_state (usbipd_path) | Select-Object InstanceId, BusId, Description, PersistedGuid }
    'install-fonts' {
        $font_path = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Microsoft\Windows\Fonts'
        [IO.Directory]::CreateDirectory($font_path) | Out-Null
        assert_no_reparse $font_path
        $font_key = 'HKCU:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'
        New-Item -Path $font_key -Force | Out-Null
        Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class WslFonts { [DllImport("gdi32.dll", CharSet=CharSet.Unicode)] public static extern int AddFontResourceEx(string path, uint flags, IntPtr reserved); }'
        foreach ($font in Get-ChildItem (Join-Path $PSScriptRoot 'fonts') -Filter '*.ttf' -Recurse) {
            $destination = Join-Path $font_path $font.Name
            if (Test-Path -LiteralPath $destination) { assert_no_reparse $destination }
            Copy-Item -LiteralPath $font.FullName -Destination $destination -Force
            New-ItemProperty -Path $font_key -Name $font.BaseName -Value $destination -PropertyType String -Force | Out-Null
            if ([WslFonts]::AddFontResourceEx($destination, 0, [IntPtr]::Zero) -eq 0) { throw 'font registration failed' }
        }
        'per-user fonts installed; restart terminal applications to refresh font selection'
    }
    'inspect' {
        $checks = @(@{ name = 'host_file_matches_policy'; status = $(if ($desired -ceq $current) { 'pass' } else { 'fail' }) },
            @{ name = 'effective_network_and_resources'; status = 'unknown'; reason = 'configuration does not establish VM restart or effective runtime policy' })
        try {
            $firewall = @(Get-NetFirewallProfile -PolicyStore ActiveStore -ErrorAction Stop)
            $checks += @{ name = 'windows_firewall'; status = $(if ($firewall.Count -eq 3 -and @($firewall | Where-Object { $_.Enabled -ne 1 }).Count -eq 0) { 'pass' } else { 'fail' }) }
        } catch { $checks += @{ name = 'windows_firewall'; status = 'unknown' } }
        try {
            $hyperv = @(Get-NetFirewallHyperVVMSetting -PolicyStore ActiveStore -Name '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -ErrorAction Stop)
            $checks += @{ name = 'hyperv_firewall'; status = $(if ($hyperv.Count -eq 1 -and $hyperv[0].Enabled -eq 1) { 'pass' } else { 'fail' }) }
        } catch { $checks += @{ name = 'hyperv_firewall'; status = 'unknown' } }
        try {
            $defender = Get-MpPreference -ErrorAction Stop
            $legacy_paths = @((Join-Path $profile_path 'AppData\Local\Packages'), (Join-Path $profile_path 'AppData\Local\Docker\wsl'))
            $legacy = @($defender.ExclusionPath | Where-Object { $_ -in $legacy_paths }) + @($defender.ExclusionProcess | Where-Object { $_ -in @('wsl.exe','vmmemWSL.exe') })
            $checks += @{ name = 'legacy_defender_exclusions'; status = $(if ($legacy.Count) { 'fail' } else { 'pass' }) }
        } catch { $checks += @{ name = 'legacy_defender_exclusions'; status = 'unknown' } }
        # Task security requires administrator-owned task definitions; absence is not a pass.
        $checks += @{ name = 'usb_task_runtime'; status = 'unknown'; reason = 'validate protected deployment and tasks on Windows using the rollout procedure' }
        $status = if (@($checks | Where-Object { $_.status -eq 'fail' }).Count) { 'fail' } else { 'unknown' }
        $report = @{ schema_version = 1; status = $status; checks = $checks }
        if ($Detail -eq 'diagnostic') { $report.configuration = $current; $report.wsl_version = $version_text; $report.distro = $DistroName }
        $report | ConvertTo-Json -Depth 6
        exit $(if ($status -eq 'fail') { 1 } else { 2 })
    }
}
