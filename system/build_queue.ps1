param([switch]$LibraryOnly, [switch]$SingleBuild)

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

function New-RouterFWSingleBuildProcess {
    param([string]$Root)
    $base = $env:ROUTERFW_SINGLE_COMPOSE_BASE
    $override = $env:ROUTERFW_SINGLE_COMPOSE_OVERRIDE
    $runtime = $env:CONTAINER_EXE
    $project = $env:PROJ_NAME
    $service = $env:SERVICE_NAME
    # Only these fixed tokens and an ASCII project ID enter the cmd command line.
    if ($runtime -cnotmatch '^(docker|podman)$' -or
        $project -cnotmatch '^(build|srcbuild)_[A-Za-z0-9._-]+$' -or
        $service -cnotmatch '^builder(-src)?-(openwrt|oldwrt)$' -or
        $base -cnotmatch '^system/docker-compose(-src)?[.]yaml$' -or
        ($override -and ($runtime -cne 'podman' -or
                         $override -cnotmatch '^system/podman-compose(-src)?[.]yaml$'))) {
        throw 'INVALID_SINGLE_COMPOSE_PARAMETERS'
    }
    if ($env:COMPOSE_IS_PLUGIN -eq '1') {
        $command = $runtime + ' compose'
        # The log pipe is not a TTY, so Docker Compose's auto mode strips color.
        if ($runtime -ceq 'docker') {
            if ($env:NO_COLOR) { $command += ' --ansi never' }
            else { $command += ' --ansi always' }
        }
    } else {
        $command = $runtime + '-compose'
        if ($env:COMPOSE_EXE -cne $command) { throw 'INVALID_SINGLE_COMPOSE_PROVIDER' }
    }
    $command += ' -f ' + $base
    if ($override) { $command += ' -f ' + $override }
    $command += ' -p ' + $project + ' up --build --force-recreate --remove-orphans --exit-code-from ' + $service + ' ' + $service
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $env:ComSpec
    $info.WorkingDirectory = $Root
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.Arguments = '/d /v:off /s /c "' + $command + ' 2>&1"'
    return $info
}

function Invoke-RouterFWSingleBuildLog {
    param([Diagnostics.ProcessStartInfo]$Info, [string]$Root, [string]$Profile, [string]$Mode)
    if ($Profile -cnotmatch '^[A-Za-z0-9._-]+$' -or $Mode -cnotmatch '^(ib|sb)$') {
        throw 'INVALID_SINGLE_BUILD_PROFILE'
    }
    $logRoot = Join-Path $Root 'firmware_output/.build_logs'
    [void][IO.Directory]::CreateDirectory($logRoot)
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $suffix = [guid]::NewGuid().ToString('N').Substring(0, 8)
    $log = Join-Path $logRoot ("$stamp-bat-$Mode-$Profile-$suffix.log")
    $file = [IO.File]::Open($log, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
    try {
        $label = $env:L_LOG_HEAD_FILE -replace '\x1b\[[0-9;]*m', ''
        [Console]::WriteLine(('{0}: {1}' -f $label, $log))
        $process = [Diagnostics.Process]::Start($Info)
        try {
            # cmd merges stderr into its stdout before PowerShell reads it.
            # Copy bytes instead of using Tee-Object (UTF-16 on Windows PowerShell).
            $inputStream = $process.StandardOutput.BaseStream
            $console = [Console]::OpenStandardOutput()
            $buffer = New-Object byte[] 16384
            $writeError = $null
            while (($count = $inputStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                if (-not $writeError) {
                    try {
                        $file.Write($buffer, 0, $count)
                        $file.Flush()
                    } catch {
                        $writeError = $_
                        [Console]::Error.WriteLine($_.Exception.Message)
                    }
                }
                $console.Write($buffer, 0, $count)
                $console.Flush()
            }
            $process.WaitForExit()
            if ($writeError -and $process.ExitCode -eq 0) { return 1 }
            return $process.ExitCode
        } finally {
            $process.Dispose()
        }
    } finally {
        $file.Dispose()
    }
}

if ($LibraryOnly) { return }

if ($SingleBuild) {
    $root = Split-Path -Parent $PSScriptRoot
    $mode = if ($env:BUILD_MODE -eq 'SOURCE') { 'sb' } else { 'ib' }
    $info = New-RouterFWSingleBuildProcess $root
    exit (Invoke-RouterFWSingleBuildLog $info $root $env:PROFILE_ID $mode)
}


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
# checksum:MD5=cde849308b8e47d114257dda57c0a516