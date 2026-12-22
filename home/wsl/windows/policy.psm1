Set-StrictMode -Version Latest

function resource_budget([long]$memory_bytes, [int]$logical_processors) {
    if ($memory_bytes -lt 1GB -or $logical_processors -lt 1) { throw 'invalid detected host resources' }
    return @{ memory = "$([Math]::Max(1, [Math]::Floor($memory_bytes / 3GB)))GB";
        processors = [string][Math]::Max(1, [Math]::Floor($logical_processors / 2)) }
}

function patch_ini([string]$text, [System.Collections.IDictionary]$changes) {
    $newline = "`n"
    if ($text.Contains("`r`n")) { $newline = "`r`n" }
    $lines = [Collections.Generic.List[string]]::new()
    if ($text.Length) {
        $lines.AddRange([string[]]($text.TrimEnd("`r", "`n") -split '\r?\n'))
    }
    $sections = @{}; $keys = @{}; $section = ''
    for ($index = 0; $index -lt $lines.Count; $index++) {
        $line = $lines[$index].Trim()
        if (!$line -or $line -match '^[#;]') { continue }
        if ($line -match '^\[([^\]]+)\]$') {
            $section = $Matches[1].ToLowerInvariant()
            if ($sections.ContainsKey($section)) { throw "duplicate section: $section" }
            $sections[$section] = $index; continue
        }
        if (!$section -or $line -notmatch '^([^=\s]+)\s*=\s*(.*?)\s*$') { throw 'invalid INI input' }
        $identity = "$section/$($Matches[1].ToLowerInvariant())"
        if ($keys.ContainsKey($identity)) { throw "duplicate key: $identity" }
        $keys[$identity] = $index
    }
    # These old generated entries were in the wrong section. Do not enable sparse VHDs.
    foreach ($identity in @('wsl2/automemoryreclaim', 'wsl2/sparsevhd')) {
        if ($keys.ContainsKey($identity)) { $lines[$keys[$identity]] = '' }
    }
    foreach ($section_name in $changes.Keys) {
        $missing = [Collections.Generic.List[string]]::new()
        foreach ($key in $changes[$section_name].Keys) {
            $identity = "$section_name/$key".ToLowerInvariant()
            $replacement = [string]$changes[$section_name][$key]
            if ($keys.ContainsKey($identity)) {
                $index = $keys[$identity]
                $old = $lines[$index]
                $comment = ''
                if ($old -match '(\s+[#;].*)$') { $comment = $Matches[1] }
                $lines[$index] = ($old -split '=', 2)[0] + '=' + $replacement + $comment
            } else { $missing.Add("$key=$replacement") }
        }
        # Append missing keys before the next heading, while retaining unrelated text.
        if ($missing.Count) {
            $heading = -1
            for ($index = 0; $index -lt $lines.Count; $index++) {
                if ($lines[$index].Trim() -ieq "[$section_name]") { $heading = $index; break }
            }
            if ($heading -lt 0) {
                if ($lines.Count) { $lines.Add('') }
                $lines.Add("[$section_name]"); $lines.AddRange($missing)
            } else {
                $end = $heading + 1
                while ($end -lt $lines.Count -and $lines[$end].Trim() -notmatch '^\[') { $end++ }
                $lines.InsertRange($end, $missing)
            }
            # Reindex after inserting, so following sections address the correct lines.
            $keys = @{}; $current = ''
            for ($index = 0; $index -lt $lines.Count; $index++) {
                $line = $lines[$index].Trim()
                if ($line -match '^\[([^\]]+)\]$') { $current = $Matches[1] }
                elseif ($line -and $line -notmatch '^[#;]' -and $line -match '^([^=\s]+)\s*=') {
                    $keys["$current/$($Matches[1])".ToLowerInvariant()] = $index
                }
            }
        }
    }
    return ($lines -join $newline) + $newline
}

function host_changes([string]$network_mode, [long]$memory_bytes, [int]$logical_processors) {
    if ($network_mode -notin @('mirrored', 'nat')) { throw 'invalid networking profile' }
    $budget = resource_budget $memory_bytes $logical_processors
    return [ordered]@{ wsl2 = [ordered]@{ networkingMode = $network_mode; firewall = 'true';
        dnsTunneling = 'true'; autoProxy = 'true'; memory = $budget.memory; processors = $budget.processors };
        experimental = [ordered]@{ autoMemoryReclaim = 'gradual' } }
}

function select_device($devices, [string]$instance_id) {
    if (!$instance_id -or $instance_id -notmatch '^USB\\') { throw 'select an explicit USB instance identity' }
    $matches_found = @($devices | Where-Object { $_.InstanceId -ieq $instance_id })
    if ($matches_found.Count -ne 1) { throw 'selected USB identity is absent or ambiguous' }
    if ($matches_found[0].BusId -notmatch '^\d+-\d+$') { throw 'selected device is not connected' }
    return $matches_found[0]
}

function assert_admin_path([string]$path) {
    $full = [IO.Path]::GetFullPath($path)
    if ($full.StartsWith('\\') -or $full -notmatch '^[A-Za-z]:\\') { throw 'a local administrator-owned path is required' }
    $trusted = @('S-1-5-18', 'S-1-5-32-544', 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
    $current = $full
    while ($current) {
        $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "reparse point refused: $current" }
        $acl = Get-Acl -LiteralPath $current -ErrorAction Stop
        if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin $trusted) { throw "untrusted owner: $current" }
        foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
            # Ignore inherit-only grants: Program Files' CREATOR OWNER applies to descendants.
            if ($rule.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly) { continue }
            $write_mask = [Security.AccessControl.FileSystemRights]'Write,Delete,ChangePermissions,TakeOwnership,DeleteSubdirectoriesAndFiles'
            if ($rule.AccessControlType -eq 'Allow' -and ($rule.FileSystemRights -band $write_mask) -and $rule.IdentityReference.Value -notin $trusted) {
                # The drive root permits creating new children; it must not permit replacing this child.
                if ($current -eq [IO.Path]::GetPathRoot($current) -and
                    !($rule.FileSystemRights -band [Security.AccessControl.FileSystemRights]'Delete,ChangePermissions,TakeOwnership,DeleteSubdirectoriesAndFiles')) { continue }
                throw "untrusted write access: $current"
            }
        }
        $parent = [IO.Directory]::GetParent($current)
        $current = if ($parent) { $parent.FullName } else { $null }
    }
}

function usbipd_path {
    $path = Join-Path $env:ProgramFiles 'usbipd-win\usbipd.exe'
    assert_admin_path $path
    $version = & $path --version
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^(\d+)\.') { throw 'cannot establish usbipd version' }
    if ([int]$Matches[1] -lt 5) { throw 'usbipd 5 or later is required' }
    return $path
}

function usb_state([string]$executable) {
    $output = & $executable state
    if ($LASTEXITCODE -ne 0) { throw 'usbipd state failed' }
    $state = ($output -join "`n") | ConvertFrom-Json
    if ($null -eq $state.Devices) { throw 'unsupported usbipd state schema' }
    return $state.Devices
}

function assert_distro([string]$distro_name) {
    if ($distro_name -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') { throw 'unsupported distro name' }
    $distros = @(Get-ChildItem -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction Stop |
        ForEach-Object { Get-ItemProperty -LiteralPath $_.PSPath -ErrorAction Stop } |
        Where-Object { $_.DistributionName -ceq $distro_name })
    if ($distros.Count -ne 1 -or $distros[0].Version -ne 2) { throw 'select an installed WSL 2 distro for this Windows user' }
}

function private_directory([string]$path, [string]$sid) {
    if (Test-Path -LiteralPath $path) { throw 'choose a new snapshot directory' }
    $parent = [IO.Directory]::GetParent([IO.Path]::GetFullPath($path)).FullName
    if (!(Test-Path -LiteralPath $parent)) { throw 'snapshot parent must already exist' }
    assert_no_reparse $parent
    $acl = [Security.AccessControl.DirectorySecurity]::new()
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($identity in @($sid, 'S-1-5-18', 'S-1-5-32-544') | Select-Object -Unique) {
        $rule = [Security.AccessControl.FileSystemAccessRule]::new(
            [Security.Principal.SecurityIdentifier]::new($identity), 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    $acl.SetOwner([Security.Principal.SecurityIdentifier]::new($sid))
    # Create with the final ACL, rather than exposing a permissive intermediate directory.
    $directory = [IO.DirectoryInfo]::new($path)
    if ($PSVersionTable.PSVersion.Major -ge 7) { [IO.FileSystemAclExtensions]::Create($directory, $acl) }
    else { $directory.Create($acl) }
}

function assert_private_snapshot([string]$path, [string]$sid) {
    assert_no_reparse $path
    $acl = Get-Acl -LiteralPath $path -ErrorAction Stop
    $trusted = @($sid, 'S-1-5-18', 'S-1-5-32-544')
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin $trusted) { throw 'snapshot owner mismatch' }
    foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -notin $trusted) { throw 'snapshot access is not private' }
    }
}

function assert_no_reparse([string]$path) {
    $current = [IO.Path]::GetFullPath($path)
    if ($current.StartsWith('\\')) { throw 'local Windows path required' }
    while ($current) {
        if ((Get-Item -LiteralPath $current -Force -ErrorAction Stop).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'reparse point refused'
        }
        $parent = [IO.Directory]::GetParent($current)
        $current = if ($parent) { $parent.FullName } else { $null }
    }
}

function atomic_text([string]$path, [string]$text) {
    $parent = [IO.Path]::GetDirectoryName($path)
    assert_no_reparse $parent
    if (Test-Path -LiteralPath $path) { assert_no_reparse $path }
    $temporary = Join-Path $parent ([IO.Path]::GetRandomFileName())
    try {
        [IO.File]::WriteAllText($temporary, $text, [Text.UTF8Encoding]::new($false))
        # PowerShell 5.1 converts an ordinary null argument to an empty .NET string.
        if ([IO.File]::Exists($path)) { [IO.File]::Replace($temporary, $path, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $path) }
    } finally { if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) } }
}

function restore_config([string]$path, $saved) {
    $parent = [IO.Path]::GetDirectoryName($path)
    assert_no_reparse $parent
    if (Test-Path -LiteralPath $path) { assert_no_reparse $path }
    if ($saved.config_state -eq 'present') {
        $bytes = [Convert]::FromBase64String($saved.config_bytes)
        $temporary = Join-Path $parent ([IO.Path]::GetRandomFileName())
        try {
            [IO.File]::WriteAllBytes($temporary, $bytes)
            if ([IO.File]::Exists($path)) { [IO.File]::Replace($temporary, $path, [NullString]::Value) }
            else { [IO.File]::Move($temporary, $path) }
        } finally { if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) } }
    } elseif ($saved.config_state -eq 'absent') {
        if ([IO.File]::Exists($path)) { [IO.File]::Delete($path) }
    } else { throw 'invalid saved configuration state' }
}

Export-ModuleMember -Function *
