param(
    [Parameter(Mandatory=$true)][ValidateSet('install-usb','restore-usb','clean-defender','restore-defender')][string]$Operation,
    [Parameter(Mandatory=$true)][ValidatePattern('^S-1-5-21-[0-9-]+$')][string]$UserSid,
    [string]$DistroName,
    [string]$InstanceId,
    [Parameter(Mandatory=$true)][string]$Snapshot
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$windows = [Environment]::GetFolderPath('Windows')
$env:PSModulePath = Join-Path $windows 'System32\WindowsPowerShell\v1.0\Modules'
$root = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'dotfiles-wsl'
if ($PSScriptRoot -ine $root) { throw 'review and deploy these scripts into Program Files\dotfiles-wsl before executing as administrator' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'run from an explicitly elevated Windows PowerShell session' }
# The operator has reviewed and copied this entire directory into a protected location.
Import-Module (Join-Path $root 'policy.psm1') -Force -DisableNameChecking
foreach ($file in @($root, $PSCommandPath, (Join-Path $root 'policy.psm1'), (Join-Path $root 'usb-worker.ps1'))) { assert_admin_path $file }
Import-Module (Join-Path $env:PSModulePath 'ScheduledTasks\ScheduledTasks.psd1') -ErrorAction Stop
$powershell = Join-Path $windows 'System32\WindowsPowerShell\v1.0\powershell.exe'
assert_admin_path $powershell
$profile_entry = Get-ItemProperty -LiteralPath "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$UserSid" -ErrorAction Stop
$profile_path = [Environment]::ExpandEnvironmentVariables($profile_entry.ProfileImagePath)
$task_names = @("dotfiles-wsl-bind-$UserSid", "dotfiles-wsl-attach-$UserSid")
$manifest_path = Join-Path $root "$UserSid.json"
$scheduler = New-Object -ComObject 'Schedule.Service'
$scheduler.Connect()
$task_folder = $scheduler.GetFolder('\')

function task_role([string]$name) {
    if ($name -ceq $task_names[0]) { return 'bind' }
    if ($name -ceq $task_names[1]) { return 'attach' }
    throw 'unknown task name'
}
function task_arguments([string]$role) {
    return "-NoProfile -NonInteractive -File `"$(Join-Path $root 'usb-worker.ps1')`" -Role $role -UserSid $UserSid"
}
function verify_task($task) {
    $role = task_role $task.TaskName
    $expected_sid = if ($role -eq 'bind') { 'S-1-5-18' } else { $UserSid }
    $actual_sid = if ($task.Principal.UserId -match '^S-1-') { $task.Principal.UserId }
        else { ([Security.Principal.NTAccount]::new($task.Principal.UserId)).Translate([Security.Principal.SecurityIdentifier]).Value }
    if ($actual_sid -ne $expected_sid -or [string]$task.Principal.RunLevel -notin @('0','Limited') -or $task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ine $powershell -or
        $task.Actions[0].Arguments -cne (task_arguments $role)) { throw 'existing task ownership or action differs; refusing replacement' }
}

if ($Operation -in @('install-usb','clean-defender')) {
    private_directory $Snapshot 'S-1-5-32-544'
    assert_admin_path $Snapshot
} else { assert_admin_path $Snapshot }

switch ($Operation) {
    'install-usb' {
        if ($DistroName -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') { throw 'explicit distro name required' }
        # Registry is keyed by the target SID, never the elevated administrator account.
        $distros = @(Get-ChildItem -LiteralPath "Registry::HKEY_USERS\$UserSid\Software\Microsoft\Windows\CurrentVersion\Lxss" -ErrorAction Stop |
            ForEach-Object { Get-ItemProperty -LiteralPath $_.PSPath } | Where-Object { $_.DistributionName -ceq $DistroName -and $_.Version -eq 2 })
        if ($distros.Count -ne 1) { throw 'target SID must have exactly one matching WSL 2 registration and a loaded hive' }
        $device = select_device (usb_state (usbipd_path)) $InstanceId
        $tasks = @(Get-ScheduledTask -TaskPath '\' -ErrorAction Stop)
        $saved = @{ schema_version = 1; sid = $UserSid; machine = [Environment]::MachineName; tasks = @{}; task_acls = @{}; manifest_state = 'absent'; manifest = '' }
        foreach ($name in $task_names) {
            $existing = @($tasks | Where-Object { $_.TaskName -ceq $name })
            if ($existing.Count) {
                verify_task $existing[0]
                $saved.tasks[$name] = Export-ScheduledTask -TaskName $name -TaskPath '\'
                $saved.task_acls[$name] = $task_folder.GetTask($name).GetSecurityDescriptor(7)
            } else { $saved.tasks[$name] = $null }
        }
        # An old user-writable highest-privilege task must be reviewed and removed explicitly.
        if (@($tasks | Where-Object { $_.TaskName -ceq 'wsl-on-logon' }).Count) {
            throw 'legacy wsl-on-logon task exists; export and review its principal/action, then explicitly unregister it before installing'
        }
        if (Test-Path -LiteralPath $manifest_path) {
            assert_admin_path $manifest_path
            $saved.manifest_state = 'present'; $saved.manifest = [IO.File]::ReadAllText($manifest_path)
        }
        atomic_text (Join-Path $Snapshot 'usb.json') ($saved | ConvertTo-Json -Depth 6)
        atomic_text $manifest_path (@{ schema_version = 1; sid = $UserSid; distro = $DistroName; instance_id = $device.InstanceId } | ConvertTo-Json)
        assert_admin_path $manifest_path
        foreach ($role in @('bind','attach')) {
            $name = if ($role -eq 'bind') { $task_names[0] } else { $task_names[1] }
            $task_sid = if ($role -eq 'bind') { 'S-1-5-18' } else { $UserSid }
            $logon = if ($role -eq 'bind') { 'ServiceAccount' } else { 'Interactive' }
            $task_principal = New-ScheduledTaskPrincipal -UserId $task_sid -LogonType $logon -RunLevel Limited
            $action = New-ScheduledTaskAction -Execute $powershell -Argument (task_arguments $role)
            $trigger = New-ScheduledTaskTrigger -AtLogOn -User $UserSid
            # Retrying resolves reader insertion and logon races without privileged hotplug handlers.
            $repeating = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)
            $trigger.Repetition = $repeating.Repetition
            $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 45) -MultipleInstances IgnoreNew
            Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Trigger $trigger -Principal $task_principal -Settings $settings -Force | Out-Null
            $registered = $task_folder.GetTask($name)
            $registered.SetSecurityDescriptor("O:BAG:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FRFX;;;$UserSid)", 0)
        }
        'protected USB tasks installed; log off/on and inspect task history and selected reader behavior'
    }
    'restore-usb' {
        $path = Join-Path $Snapshot 'usb.json'; assert_admin_path $path
        $saved = [IO.File]::ReadAllText($path) | ConvertFrom-Json
        if ($saved.schema_version -ne 1 -or $saved.sid -cne $UserSid -or $saved.machine -cne [Environment]::MachineName -or
            $saved.manifest_state -notin @('absent','present')) { throw 'USB snapshot identity mismatch' }
        foreach ($name in $task_names) {
            $existing = @(Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -ceq $name })
            if ($existing.Count) { verify_task $existing[0] }
        }
        foreach ($name in $task_names) {
            $xml = $saved.tasks.$name
            if ($xml) {
                Register-ScheduledTask -TaskName $name -TaskPath '\' -Xml $xml -Force | Out-Null
                $task_folder.GetTask($name).SetSecurityDescriptor($saved.task_acls.$name, 0)
            }
            else {
                $existing = @(Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -ceq $name })
                if ($existing.Count) { Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false }
            }
        }
        if ($saved.manifest_state -eq 'present') { atomic_text $manifest_path $saved.manifest }
        elseif (Test-Path -LiteralPath $manifest_path) { assert_admin_path $manifest_path; [IO.File]::Delete($manifest_path) }
        'task definitions and manifest restored; existing USB sharing/attachments require explicit device recovery'
    }
    'clean-defender' {
        Import-Module (Join-Path $env:PSModulePath 'Defender\Defender.psd1') -ErrorAction Stop
        $preferences = Get-MpPreference -ErrorAction Stop
        $paths = @((Join-Path $profile_path 'AppData\Local\Packages'), (Join-Path $profile_path 'AppData\Local\Docker\wsl'))
        $saved = @{ schema_version = 1; sid = $UserSid; machine = [Environment]::MachineName;
            paths = @($preferences.ExclusionPath | Where-Object { $_ -in $paths });
            processes = @($preferences.ExclusionProcess | Where-Object { $_ -in @('wsl.exe','vmmemWSL.exe') }) }
        atomic_text (Join-Path $Snapshot 'defender.json') ($saved | ConvertTo-Json)
        $saved | ConvertTo-Json
        foreach ($path in $saved.paths) { Remove-MpPreference -ExclusionPath $path -ErrorAction Stop }
        foreach ($process in $saved.processes) { Remove-MpPreference -ExclusionProcess $process -ErrorAction Stop }
        $after = Get-MpPreference -ErrorAction Stop
        if (@($after.ExclusionPath | Where-Object { $_ -in $saved.paths }).Count -or @($after.ExclusionProcess | Where-Object { $_ -in $saved.processes }).Count) {
            throw 'exclusions remain; check management policy or tamper protection'
        }
    }
    'restore-defender' {
        $path = Join-Path $Snapshot 'defender.json'; assert_admin_path $path
        $saved = [IO.File]::ReadAllText($path) | ConvertFrom-Json
        $allowed_paths = @((Join-Path $profile_path 'AppData\Local\Packages'), (Join-Path $profile_path 'AppData\Local\Docker\wsl'))
        if ($saved.schema_version -ne 1 -or $saved.sid -cne $UserSid -or $saved.machine -cne [Environment]::MachineName -or
            @($saved.paths | Where-Object { $_ -notin $allowed_paths }).Count -or
            @($saved.processes | Where-Object { $_ -notin @('wsl.exe','vmmemWSL.exe') }).Count) { throw 'invalid Defender recovery snapshot' }
        Import-Module (Join-Path $env:PSModulePath 'Defender\Defender.psd1') -ErrorAction Stop
        foreach ($path in $saved.paths) { Add-MpPreference -ExclusionPath $path -ErrorAction Stop }
        foreach ($process in $saved.processes) { Add-MpPreference -ExclusionProcess $process -ErrorAction Stop }
    }
}
