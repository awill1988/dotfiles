param(
    [Parameter(Mandatory=$true)][ValidateSet('bind','attach')][string]$Role,
    [Parameter(Mandatory=$true)][ValidatePattern('^S-1-5-21-[0-9-]+$')][string]$UserSid
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$windows = [Environment]::GetFolderPath('Windows')
$env:PSModulePath = Join-Path $windows 'System32\WindowsPowerShell\v1.0\Modules'
$expected_root = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'dotfiles-wsl'
if ($PSScriptRoot -ine $expected_root) { throw 'worker requires the protected deployment directory' }
Import-Module (Join-Path $PSScriptRoot 'policy.psm1') -Force -DisableNameChecking
assert_admin_path $PSCommandPath
assert_admin_path (Join-Path $PSScriptRoot 'policy.psm1')
$manifest_path = Join-Path $PSScriptRoot "$UserSid.json"
assert_admin_path $manifest_path
$manifest = [IO.File]::ReadAllText($manifest_path) | ConvertFrom-Json
if ($manifest.schema_version -ne 1 -or $manifest.sid -cne $UserSid) { throw 'USB manifest identity mismatch' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if (($Role -eq 'bind' -and $identity -ne 'S-1-5-18') -or ($Role -eq 'attach' -and $identity -ne $UserSid)) {
    throw 'task principal does not match its role'
}
$usbipd = usbipd_path
$device = select_device (usb_state $usbipd) $manifest.instance_id
if ($Role -eq 'bind') {
    # Sharing is machine-wide. Never start WSL, execute user code, or select a different device here.
    if (!$device.PersistedGuid) {
        & $usbipd bind --busid $device.BusId
        if ($LASTEXITCODE -ne 0) { throw 'USB binding failed' }
    }
} else {
    assert_distro $manifest.distro
    if (!$device.PersistedGuid) { throw 'selected reader is not shared yet; the next scheduled run will retry' }
    if (!$device.ClientIPAddress) {
        $wsl = Join-Path $windows 'System32\wsl.exe'
        & $wsl --distribution $manifest.distro --exec /bin/true
        if ($LASTEXITCODE -ne 0) { throw 'selected distro failed to start' }
        & $usbipd attach --wsl $manifest.distro --busid $device.BusId
        if ($LASTEXITCODE -ne 0) { throw 'USB attachment failed' }
    }
}
