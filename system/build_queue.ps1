param([switch]$LibraryOnly)

$ErrorActionPreference = 'Stop'

function Invoke-RouterFWBuildQueue {
    param(
        [string[]]$Profiles,
        [ValidateRange(1, 6)][int]$Limit,
        [scriptblock]$StartBuild,
        [scriptblock]$ReadStatus,
        [scriptblock]$Report,
        [scriptblock]$Wait = { Start-Sleep -Milliseconds 250 },
        [scriptblock]$OnQueueState
    )

    $running = New-Object 'System.Collections.Generic.List[object]'
    $next = 0
    $failed = $false
    $previousNext = -1
    $previousActive = -1
    while ($next -lt $Profiles.Count -or $running.Count -gt 0) {
        while ($next -lt $Profiles.Count -and $running.Count -lt $Limit) {
            $profile = $Profiles[$next]
            $next += 1
            & $Report $profile $null
            try {
                $task = & $StartBuild $profile $next
                $running.Add([pscustomobject]@{ Profile = $profile; Task = $task })
            } catch {
                $failed = $true
                & $Report $profile 1
                [Console]::Error.WriteLine($_.Exception.Message)
            }
        }
        # Both sets can change only when the cursor advances or an active worker exits.
        # Publish snapshots on change, not on each poll: the console history stays readable.
        if ($OnQueueState -and ($next -ne $previousNext -or $running.Count -ne $previousActive)) {
            $activeProfiles = @(foreach ($job in $running) { $job.Profile })
            $pendingProfiles = @(for ($i = $next; $i -lt $Profiles.Count; $i++) { $Profiles[$i] })
            & $OnQueueState $activeProfiles $pendingProfiles
            $previousNext = $next
            $previousActive = $running.Count
        }
        foreach ($job in $running.ToArray()) {
            $status = & $ReadStatus $job.Task
            if ($null -eq $status) { continue }
            [void]$running.Remove($job)
            & $Report $job.Profile $status
            if ($status -ne 0) { $failed = $true }
        }
        if ($running.Count -gt 0 -and
            ($next -ge $Profiles.Count -or $running.Count -ge $Limit)) {
            & $Wait
        }
    }
    if ($OnQueueState -and $previousActive -gt 0) { & $OnQueueState @() @() }
    return [int]$failed
}

function Start-RouterFWQueuedBuild {
    param([string]$Root, [string]$Profile, [string]$Log)
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $env:ComSpec
    $info.WorkingDirectory = $Root
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    # cmd redirects raw bytes before the launcher enables delayed expansion.
    # No console window, inherited input, or status marker is needed.
    $info.Arguments = '/d /v:off /c .\_Builder.bat --queued-build <nul > "%ROUTERFW_QUEUE_LOG%" 2>&1'
    $info.EnvironmentVariables['ROUTERFW_QUEUE_PROFILE'] = $Profile
    $info.EnvironmentVariables['ROUTERFW_QUEUE_LOG'] = $Log
    [Diagnostics.Process]::Start($info)
}

function Read-RouterFWBuildStatus($process) {
    if (-not $process.HasExited) { return $null }
    $status = $process.ExitCode
    $process.Dispose()
    return $status
}

function Write-RouterFWQueueLine {
    param([string]$Text, [ConsoleColor]$Color)
    $plain = $Text -replace '\x1b\[[0-9;]*m|\{C_[A-Z]+\}', ''
    if ([Console]::IsOutputRedirected -or $env:NO_COLOR) {
        Write-Host $plain
    } else {
        Write-Host $plain -ForegroundColor $Color
    }
}

function Format-RouterFWQueueList {
    param([string]$Label, [string[]]$Names)
    $namesText = '-'
    if ($Names.Count -gt 0) {
        $namesText = ($Names | ForEach-Object { $_ -replace '\.conf$', '' }) -join ', '
    }
    '{0} ({1}): {2}' -f $Label, $Names.Count, $namesText
}

if ($LibraryOnly) { return }

$maxJobs = 6
if ($env:ROUTERFW_JOBS) {
    if ($env:ROUTERFW_JOBS -cnotmatch '^[1-6]$') {
        [Console]::Error.WriteLine($env:L_INVALID_JOBS + ' ' + $env:ROUTERFW_JOBS)
        exit 1
    }
    $maxJobs = [int]$env:ROUTERFW_JOBS
}
$count = 0
if (-not [int]::TryParse($env:ROUTERFW_QUEUE_COUNT, [ref]$count) -or $count -lt 1) {
    exit 1
}
$profiles = @(
    for ($i = 1; $i -le $count; $i++) {
        $profile = [Environment]::GetEnvironmentVariable(('profile[{0}]' -f $i))
        if ($profile -cnotmatch '^[A-Za-z0-9._-]+\.conf$' -or
            $profile.Substring(0, $profile.Length - 5).Contains('..')) {
            throw ('INVALID_QUEUE_PROFILE: ' + $i)
        }
        $profile
    }
)

$root = Split-Path -Parent $PSScriptRoot
$stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-bat-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$logDir = Join-Path (Join-Path $root 'firmware_output/.build_logs') $stamp
[void][IO.Directory]::CreateDirectory($logDir)
Write-RouterFWQueueLine ($env:L_JOBS_LIMIT + ' ' + $maxJobs) Cyan
Write-RouterFWQueueLine ($env:L_PARALLEL_BUILDS_START + ' ' + $logDir) Cyan
$startBuild = {
    param($profile, $index)
    $logName = ([IO.Path]::GetFileNameWithoutExtension($profile)) + '.log'
    Start-RouterFWQueuedBuild $root $profile (Join-Path $logDir $logName)
}
$readStatus = { param($task) Read-RouterFWBuildStatus $task }
$report = {
    param($profile, $status)
    if ($null -eq $status) {
        Write-RouterFWQueueLine ($env:L_LOG_START + ' ' + $profile) Cyan
    } elseif ($status -eq 0) {
        Write-RouterFWQueueLine ('[OK] ' + $profile) Green
    } else {
        Write-RouterFWQueueLine ('[FAIL] ' + $profile + ': ' + $status) Red
    }
}
$queueState = {
    param($activeProfiles, $pendingProfiles)
    Write-RouterFWQueueLine (Format-RouterFWQueueList $env:L_QUEUE_ACTIVE $activeProfiles) Cyan
    Write-RouterFWQueueLine (Format-RouterFWQueueList $env:L_QUEUE_PENDING $pendingProfiles) Yellow
}
$result = Invoke-RouterFWBuildQueue $profiles $maxJobs $startBuild $readStatus $report -OnQueueState $queueState
exit $result
# checksum:MD5=66ff2062543eb3b762ebcabd0ea95111