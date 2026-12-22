$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Import-Module (Join-Path $PSScriptRoot 'policy.psm1') -Force -DisableNameChecking

function equal($actual, $expected) {
    if ($actual -cne $expected) { throw "expected <$expected>, received <$actual>" }
}
function rejects([scriptblock]$operation) {
    $result = 'accepted'
    try { & $operation | Out-Null } catch { $result = 'rejected' }
    equal $result 'rejected'
}

$budget = resource_budget 32GB 12
equal $budget.memory '10GB'
equal $budget.processors '6'
$minimum = resource_budget 2GB 1
equal $minimum.memory '1GB'; equal $minimum.processors '1'
rejects { resource_budget 0 0 }
rejects { host_changes 'automatic' 32GB 12 }
$old = "# personal`r`n[wsl2]`r`nfirewall=false ; old`r`ncustom=value`r`nautoMemoryReclaim=dropCache`r`nsparseVhd=true`r`n[experimental]`r`ncustom=kept`r`n"
$changes = host_changes 'mirrored' 32GB 12
$updated = patch_ini $old $changes
equal ($updated.Contains('firewall=true ; old')) $true
equal ($updated.Contains("custom=value`r`n")) $true
equal ($updated.Contains('sparseVhd=true')) $false
equal ($updated.Contains('autoMemoryReclaim=dropCache')) $false
equal ($updated.Contains('autoMemoryReclaim=gradual')) $true
equal (patch_ini $updated $changes) $updated
equal ((patch_ini '' (host_changes 'nat' 8GB 4)).Contains('networkingMode=nat')) $true
foreach ($bad in @('[broken', "[wsl2]`n[wsl2]", "[wsl2]`nfirewall=true`nFIREWALL=false", 'key=value')) {
    rejects { patch_ini $bad $changes }
}
$devices = @([pscustomobject]@{ InstanceId = 'USB\VID_1050&PID_0407\serial'; BusId = '1-2' },
    [pscustomobject]@{ InstanceId = 'USB\VID_1050&PID_0407\other'; BusId = '1-3' })
equal (select_device $devices 'USB\VID_1050&PID_0407\serial').BusId '1-2'
rejects { select_device $devices '' }
rejects { select_device $devices 'USB\VID_1050&PID_0407\missing' }
rejects { select_device @($devices[0], $devices[0]) $devices[0].InstanceId }
rejects { select_device @([pscustomobject]@{ InstanceId = $devices[0].InstanceId; BusId = $null }) $devices[0].InstanceId }
rejects { assert_admin_path '\\wsl.localhost\Debian\tmp\worker.ps1' }

foreach ($file in Get-ChildItem $PSScriptRoot -Include '*.ps1','*.psm1' -Recurse) {
    $tokens = $null; $errors = $null
    $ast = [Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$tokens, [ref]$errors)
    if ($errors.Count) { throw ($errors | Out-String) }
    $code = [IO.File]::ReadAllText($file.FullName)
    if ($file.Name -ne 'test-policy.ps1' -and $code -match '(?i)ExecutionPolicy\s+Bypass|Verb\s+RunAs|SilentlyContinue') {
        throw 'scripts must not bypass policy, self-elevate, or suppress failures'
    }
    $parameters = $ast.FindAll({ param($node) $node -is [Management.Automation.Language.ParameterAst] }, $true)
    foreach ($parameter in $parameters) {
        if ($parameter.StaticType -in @([bool], [Management.Automation.SwitchParameter])) { throw "boolean parameter: $($file.Name)" }
    }
}
if ($env:OS -eq 'Windows_NT') {
    $temporary = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    try {
        private_directory $temporary $sid
        assert_private_snapshot $temporary $sid
        atomic_text (Join-Path $temporary 'example') 'original'
        atomic_text (Join-Path $temporary 'example') 'replacement'
        equal ([IO.File]::ReadAllText((Join-Path $temporary 'example'))) 'replacement'
        $config_path = Join-Path $temporary 'example'
        $saved = @{ config_state = 'present'; config_bytes = [Convert]::ToBase64String([byte[]]@(255,0,10)) }
        restore_config $config_path $saved
        equal ([Convert]::ToBase64String([IO.File]::ReadAllBytes($config_path))) $saved.config_bytes
        rejects { restore_config $config_path @{ config_state = 'present'; config_bytes = 'broken!' } }
        equal ([Convert]::ToBase64String([IO.File]::ReadAllBytes($config_path))) $saved.config_bytes
        restore_config $config_path @{ config_state = 'absent' }
        restore_config $config_path @{ config_state = 'absent' }
        equal ([IO.File]::Exists($config_path)) $false
        rejects { assert_admin_path $temporary }
        rejects { private_directory $temporary $sid }
    } finally { if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Recurse -Force } }
}
'portable policy and parser tests passed'
