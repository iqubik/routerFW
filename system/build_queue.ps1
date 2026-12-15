param([switch]$LibraryOnly, [switch]$SingleBuild, [switch]$InteractiveMenu)

$ErrorActionPreference = 'Stop'

function Invoke-RouterFWBuildQueue {
    param(
        [string[]]$Profiles,
        [ValidateRange(1, 2147483647)][int]$Limit,
        [scriptblock]$StartBuild,
        [scriptblock]$ReadStatus,
        [scriptblock]$Report,
        [scriptblock]$Wait = { Start-Sleep -Milliseconds 250 },
        [scriptblock]$OnQueueState,
        [hashtable]$PrepareFailures = @{}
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
            if ($PrepareFailures.ContainsKey($profile)) {
                $failed = $true
                & $Report $profile $PrepareFailures[$profile] ([TimeSpan]::Zero)
                continue
            }
            & $Report $profile $null
            # Очередь не входит во время профиля: секундомер запускается перед созданием процесса.
            $timer = [Diagnostics.Stopwatch]::StartNew()
            try {
                $task = & $StartBuild $profile $next
                $running.Add([pscustomobject]@{ Profile = $profile; Task = $task; Timer = $timer })
            } catch {
                $failed = $true
                & $Report $profile 1 $timer.Elapsed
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
            & $Report $job.Profile $status $job.Timer.Elapsed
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

function Get-RouterFWPreparedImageKey([string]$Recipe, [string]$Ssl) {
    # В Builder текущий PSModulePath может не содержать Get-FileHash; SHA-256 есть в .NET.
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $parts = foreach ($path in @($Recipe, $Ssl)) {
            [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($path))).Replace('-', '').ToLowerInvariant()
        }
        return [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::ASCII.GetBytes(($parts -join '')))).Replace('-', '').ToLowerInvariant()
    } finally { $sha.Dispose() }
}

function Initialize-RouterFWQueueImages {
    param([string]$Root, [string[]]$Profiles, [string]$LogDir, [string]$Runtime, [hashtable]$PrepareFailures = @{})
    if ($Runtime -cnotmatch '^(docker|podman)$') { throw 'INVALID_QUEUE_RUNTIME' }
    $needed = @{}
    foreach ($profile in $Profiles) {
        $url = ''
        foreach ($line in [IO.File]::ReadAllLines((Join-Path $Root "profiles/$profile"))) {
            # Как READ_PROFILE_VALUE в BAT: последнее активное присваивание, без исполнения профиля.
            if ($line -cmatch '^\s*(?:export\s+)?IMAGEBUILDER_URL\s*=\s*(.*)$') {
                $url = $Matches[1]
                if ($url -cmatch '^[\x22\x27]([^\x22\x27]+)[\x22\x27]') { $url = $Matches[1] }
            }
        }
        if ($url) {
            $legacy = $url -cmatch '/1[789]\.|19\.07|18\.06'
            $needed[$legacy] = @($needed[$legacy] | Where-Object { $_ }) + $profile
        }
    }
    if (-not $needed.Count) { return }
    $context = Join-Path $LogDir 'image-context'
    [void][IO.Directory]::CreateDirectory((Join-Path $context 'system'))
    $ssl = Join-Path $context 'system/openssl.cnf'
    [IO.File]::Copy((Join-Path $Root 'system/openssl.cnf'), $ssl)
    $config = @('services:')
    foreach ($legacy in @($false, $true)) {
        if (-not $needed.ContainsKey($legacy)) { continue }
        $variant = if ($legacy) { 'legacy' } else { 'modern' }
        $service = if ($legacy) { 'builder-oldwrt' } else { 'builder-openwrt' }
        $recipe = if ($legacy) { 'system/dockerfile.legacy' } else { 'system/dockerfile' }
        $log = Join-Path $LogDir "prepare-$variant.txt"
        $code = 1
        $savedPreference = $ErrorActionPreference
        try {
            $file = Join-Path $context $recipe
            [IO.File]::Copy((Join-Path $Root $recipe), $file)
            $key = Get-RouterFWPreparedImageKey $file $ssl
            $image = "localhost/routerfw-ib-${variant}:${key}"
            try {
                $ErrorActionPreference = 'Continue'
                & $Runtime image inspect $image *> $null
                if ($LASTEXITCODE -eq 0) {
                    "CACHE $image" | Out-File -LiteralPath $log
                    Write-RouterFWQueueValue ('  [CACHE] {0} | {1}' -f $service, [IO.Path]::GetFileName($log)) DarkGray
                } else {
                    Write-RouterFWQueueValue ('  [BUILD] {0} | {1}' -f $service, [IO.Path]::GetFileName($log)) DarkGray
                    $arguments = @('build')
                    if ($Runtime -eq 'podman') { $arguments += '--layers' }
                    $arguments += @('-t', $image, '-f', $file, $context)
                    & $Runtime @arguments > $log 2>&1
                    $code = $LASTEXITCODE
                    if ($code -ne 0) { throw 'CONTAINER_IMAGE_BUILD_FAILED' }
                }
            } finally {
                $ErrorActionPreference = $savedPreference
            }
        } catch {
            if ($code -eq 0) { $code = 1 }
            $diagnostic = 'IB_IMAGE_PREPARE_FAILED ({0}): {1}' -f $code, (Join-Path (Get-RouterFWQueueLogLabel $LogDir) ([IO.Path]::GetFileName($log)))
            [Console]::Error.WriteLine($diagnostic)
            Add-Content -LiteralPath $log -Value $_.Exception.Message
            # В журнал профиля пишем ссылку на общий вывод; сам воркер не запускаем.
            foreach ($profile in $needed[$legacy]) {
                $PrepareFailures[$profile] = $code
                $profileLog = Join-Path $LogDir ([IO.Path]::GetFileNameWithoutExtension($profile) + '.log')
                [IO.File]::WriteAllText($profileLog, $diagnostic + [Environment]::NewLine)
            }
            continue
        }
        $config += @("  ${service}:", "    image: $image")
    }
    # Воркеры видят только атомарно опубликованный список подготовленных образов.
    if ($config.Count -eq 1) { return }
    $override = Join-Path $LogDir 'prepared-images.yaml'
    [IO.File]::WriteAllLines($override, [string[]]$config)
    Write-Host ''
    $override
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

# В консоли путь относительно проекта; внутри очереди и в profiles.tsv он абсолютный.
function Get-RouterFWQueueLogLabel([string]$LogDir) {
    Join-Path 'firmware_output\.build_logs' ([IO.Path]::GetFileName($LogDir))
}

function Format-RouterFWBuildTime([TimeSpan]$Elapsed) {
    '{0:D2}:{1:D2}:{2:D2}' -f [long][Math]::Floor($Elapsed.TotalHours), $Elapsed.Minutes, $Elapsed.Seconds
}

function Write-RouterFWBuildResult($Row, [string]$LogDir, [string]$Progress, [switch]$ShowLog) {
    $ok = $Row.Status -eq 0
    $mark = if ($ok) { '[OK]' } else { '[FAIL]' }
    $tone = if ($ok) { 'Green' } else { 'Red' }
    $padding = ' ' * (10 - $mark.Length)
    $duration = Format-RouterFWBuildTime $Row.Elapsed
    $prefix = if ($Progress) { '  ' + $Progress + ' ' } else { '  ' }
    Write-Host $prefix -NoNewline
    Write-RouterFWQueueValue $mark $tone -NoNewline
    if ($ShowLog) {
        Write-RouterFWQueueValue ($padding + $duration) DarkGray -NoNewline
        Write-Host ('  {0} | {1}: ' -f $Row.Profile, $env:L_BUILD_SUMMARY_EXIT) -NoNewline
        Write-RouterFWQueueValue $Row.Status $tone
        $path = Join-Path $LogDir ($Row.Profile + '.log')
        if ([IO.File]::Exists($path)) { Write-RouterFWQueueValue ('    ' + [IO.Path]::GetFileName($path)) DarkGray }
    } else {
        $detail = $padding + ('{0}  {1}' -f $duration, $Row.Profile)
        if ($ok) {
            Write-Host $detail
        } else {
            Write-Host ($detail + (' | {0}: ' -f $env:L_BUILD_SUMMARY_EXIT)) -NoNewline
            Write-RouterFWQueueValue $Row.Status Red
        }
    }
}

function Write-RouterFWBuildSummary([object[]]$Rows, [TimeSpan]$Elapsed, [string]$LogDir) {
    $successful = @($Rows | Where-Object { $_.Status -eq 0 })
    $failed = @($Rows | Where-Object { $_.Status -ne 0 })
    Write-Host ''
    Write-RouterFWQueueLine ('=== ' + $env:L_BUILD_SUMMARY_TITLE + ' ===') Cyan
    $okTone = if ($successful.Count) { 'Green' } else { 'DarkGray' }
    $failTone = if ($failed.Count) { 'Red' } else { 'DarkGray' }
    Write-Host ('  {0}: ' -f $env:L_BUILD_SUMMARY_PROFILES) -NoNewline
    Write-RouterFWQueueValue $Rows.Count Cyan -NoNewline
    Write-Host (' | {0}: ' -f $env:L_BUILD_SUMMARY_OK) -NoNewline
    Write-RouterFWQueueValue $successful.Count $okTone -NoNewline
    Write-Host (' | {0}: ' -f $env:L_BUILD_SUMMARY_FAIL) -NoNewline
    Write-RouterFWQueueValue $failed.Count $failTone
    Write-Host ('  {0}: ' -f $env:L_BUILD_SUMMARY_ELAPSED) -NoNewline
    Write-RouterFWQueueValue (Format-RouterFWBuildTime $Elapsed) Cyan
    Write-Host ('  {0}: ' -f $env:L_BUILD_SUMMARY_LOGS) -NoNewline
    Write-RouterFWQueueValue (Get-RouterFWQueueLogLabel $LogDir) DarkGray
    # Успешные профили уже видны в прогрессе, повторяем только ошибки.
    if ($failed.Count -gt 0) { Write-Host '' }
    foreach ($row in $failed) { Write-RouterFWBuildResult $row $LogDir -ShowLog }
}

function Write-RouterFWQueueValue {
    param([string]$Text, [ConsoleColor]$Color, [switch]$NoNewline)
    if ([Console]::IsOutputRedirected -or $env:NO_COLOR) {
        Write-Host $Text -NoNewline:$NoNewline
    } else {
        Write-Host $Text -ForegroundColor $Color -NoNewline:$NoNewline
    }
}

function Read-RouterFWQueueLimit {
    param([string]$Default, [scriptblock]$ReadInput = { [Console]::ReadLine() })
    while ($true) {
        Write-Host ('  {0} ({1}) ' -f $env:L_BUILD_JOBS_PROMPT, $env:L_BUILD_JOBS_BACK) -NoNewline
        Write-RouterFWQueueValue ('[' + $Default + ']') Yellow -NoNewline
        Write-Host ': ' -NoNewline
        $answer = & $ReadInput
        if ($null -eq $answer) { return '0' }
        $answer = $answer.Trim()
        if (!$answer) { return $Default }
        if ($answer -eq '0' -or $answer -cmatch '^[1-9][0-9]*$') { return $answer }
        Write-RouterFWQueueValue ('  ' + $env:L_BUILD_JOBS_RETRY) Yellow
    }
}

function Get-RouterFWEffectiveQueueLimit([string]$Requested, [int]$Count) {
    # Сравниваем десятичные строки до преобразования: огромное число не переполняет int.
    $countText = [string]$Count
    if ($Requested.Length -gt $countText.Length -or
        ($Requested.Length -eq $countText.Length -and [string]::CompareOrdinal($Requested, $countText) -gt 0)) {
        return $Count
    }
    return [int]$Requested
}

function Write-RouterFWQueueRule([int]$Width = 0) {
    $plain = [Console]::IsOutputRedirected -or $env:NO_COLOR
    if ($Width -le 0 -and -not [Console]::IsOutputRedirected) {
        try { $Width = [Console]::WindowWidth } catch { $Width = 0 }
    }
    if ($Width -le 3) { $Width = 59 }
    $glyph = if ($plain) { '-' } else { [string][char]0x2500 }
    Write-RouterFWQueueLine ('  ' + $glyph * [Math]::Min(56, $Width - 3)) DarkGray
}

function Get-RouterFWQueueRows {
    param([string]$Label, [string[]]$Names, [int]$Width)
    '  {0} ({1})' -f $Label, $Names.Count
    $row = ''
    foreach ($name in $Names) {
        $id = $name -creplace '\.conf$', ''
        $candidate = if ($row) { $row + ', ' + $id } else { '    ' + $id }
        if ($row -and $candidate.Length -ge $Width) {
            $row
            $row = '    ' + $id
        } else {
            $row = $candidate
        }
    }
    if ($row) { $row }
}

function Clear-RouterFWQueuePanel($Panel) {
    if (-not $Panel.Lines) { return }
    $lines = $Panel.Lines
    $Panel.Lines = 0
    try {
        # После изменения размера не стираем историю: выводим новый блок с текущей позиции.
        if ([Console]::WindowWidth -ne $Panel.Width -or [Console]::WindowHeight -ne $Panel.Height) { return }
        $top = $Panel.Top
        $windowTop = [Console]::WindowTop
        if ([Console]::CursorLeft -ne 0 -or [Console]::CursorTop -ne $top -or
            $top -lt $windowTop -or $top + $lines -gt $windowTop + $Panel.Height) { return }
        $blank = ' ' * ($Panel.Width - 1)
        for ($i = 0; $i -lt $lines; $i++) {
            [Console]::SetCursorPosition(0, $top + $i)
            [Console]::Write($blank)
        }
        [Console]::SetCursorPosition(0, $top)
    } catch {
        # Неисправная консоль не должна останавливать очередь.
        $Panel.Live = $false
    }
}

function Write-RouterFWQueuePanel($Panel, [string[]]$Active, [string[]]$Pending) {
    Clear-RouterFWQueuePanel $Panel
    $width = 96
    $height = 0
    if ($Panel.Live) {
        try {
            $width = [Console]::WindowWidth
            $height = [Console]::WindowHeight
        } catch { $Panel.Live = $false }
    }
    $runningRows = @(Get-RouterFWQueueRows $env:L_QUEUE_ACTIVE $Active $width)
    $waitingRows = @(Get-RouterFWQueueRows $env:L_QUEUE_PENDING $Pending $width)
    $rowCount = $runningRows.Count + $waitingRows.Count + 2
    # ID профилей ASCII; для локализованных заголовков считаем до двух колонок на знак.
    $canErase = $Panel.Live -and $rowCount -lt ($height - 1) -and
        (2 * [Math]::Max($runningRows[0].Length, $waitingRows[0].Length)) -lt $width
    if ($canErase) {
        foreach ($row in @($runningRows | Select-Object -Skip 1) + @($waitingRows | Select-Object -Skip 1)) {
            if ($row.Length -ge $width) { $canErase = $false; break }
        }
    }
    if ($canErase -and $Active.Count + $Pending.Count -eq 0) { return }
    if ($canErase -and (Write-RouterFWQueuePanelInPlace $Panel $runningRows $waitingRows $width $height)) {
        return
    }
    Write-Host ''
    Write-RouterFWQueueRule $width
    Write-RouterFWQueueLine $runningRows[0] Cyan
    foreach ($row in ($runningRows | Select-Object -Skip 1)) { Write-Host $row }
    Write-RouterFWQueueLine $waitingRows[0] Yellow
    foreach ($row in ($waitingRows | Select-Object -Skip 1)) { Write-RouterFWQueueValue $row DarkGray }
}

function Write-RouterFWQueuePanelInPlace($Panel, $RunningRows, $WaitingRows, [int]$Width, [int]$Height) {
    $oldTone = $null
    try {
        $oldTone = [Console]::ForegroundColor
        $lineCount = 2 + $RunningRows.Count + $WaitingRows.Count
        $top = [Console]::CursorTop
        if ([Console]::CursorLeft -ne 0 -or $top -lt [Console]::WindowTop) { return $false }
        $bottom = [Console]::WindowTop + $Height - 1
        $overflow = $top + $lineCount - 1 - $bottom
        if ($overflow -gt 0) {
            # Используем уже видимые строки. Прокручиваем только недостающие
            # у края окна, чтобы быстрые обновления не печатали пустые блоки.
            [Console]::SetCursorPosition(0, $bottom)
            for ($i = 0; $i -lt $overflow; $i++) { [Console]::WriteLine() }
            $top = [Console]::CursorTop - $lineCount + 1
        }
        if ($top -lt [Console]::WindowTop -or [Console]::WindowWidth -ne $Width -or
            [Console]::WindowHeight -ne $Height) { return $false }
        $Panel.Width = $Width
        $Panel.Height = $Height
        $Panel.Top = $top
        $Panel.Lines = $lineCount
        try {
            [Console]::SetCursorPosition(0, $top + 1)
            [Console]::ForegroundColor = 'DarkGray'
            [Console]::Write('  ' + ([string][char]0x2500 * [Math]::Min(56, $Width - 3)))
            $line = $top + 2
            foreach ($group in @(@{ Rows = $RunningRows; Tone = 'Cyan'; TextTone = $oldTone },
                                 @{ Rows = $WaitingRows; Tone = 'Yellow'; TextTone = 'DarkGray' })) {
                [Console]::ForegroundColor = $group.Tone
                foreach ($row in $group.Rows) {
                    [Console]::SetCursorPosition(0, $line)
                    [Console]::Write($row)
                    [Console]::ForegroundColor = $group.TextTone
                    $line++
                }
            }
        } finally {
            # Оставляем курсор на начале панели: следующий результат заменит
            # её, а не будет дописан после зарезервированных строк.
            [Console]::SetCursorPosition(0, $top)
        }
        return $true
    } catch {
        Clear-RouterFWQueuePanel $Panel
        $Panel.Live = $false
        return $false
    } finally {
        if ($null -ne $oldTone) {
            try { [Console]::ForegroundColor = $oldTone } catch { }
        }
    }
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
        # Как и BAT-очередь: передаём потерянный -f только проблемному провайдеру Windows.
        if ($runtime -ceq 'podman' -and $env:ROUTERFW_PODMAN_WIN_BUILD_FILE -eq '1') {
            $dockerfile = switch ($service) {
                'builder-openwrt'     { 'system/dockerfile' }
                'builder-oldwrt'      { 'system/dockerfile.legacy' }
                'builder-src-openwrt' { 'system/src.dockerfile' }
                'builder-src-oldwrt'  { 'system/src.dockerfile.legacy' }
            }
            $command += ' "--podman-build-args=-f ' + $dockerfile + '"'
        }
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


$requestedJobs = if ($env:ROUTERFW_JOBS) { $env:ROUTERFW_JOBS } else { '6' }
if ($requestedJobs -cnotmatch '^[1-9][0-9]*$') {
    [Console]::Error.WriteLine($env:L_INVALID_JOBS + ' ' + $requestedJobs)
    exit 1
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

# В обычном CLI и при перенаправленном stdin не ждём ответа.
if ($InteractiveMenu -and -not [Console]::IsInputRedirected) {
    $requestedJobs = Read-RouterFWQueueLimit $requestedJobs
    if ($requestedJobs -eq '0') { exit 125 }
}
$maxJobs = Get-RouterFWEffectiveQueueLimit $requestedJobs $count

$root = Split-Path -Parent $PSScriptRoot
$stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-bat-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$logDir = Join-Path (Join-Path $root 'firmware_output/.build_logs') $stamp
[void][IO.Directory]::CreateDirectory($logDir)
$verboseQueue = $env:ROUTERFW_QUEUE_VERBOSE -eq '1'
$logIndex = 'profiles.tsv'
try {
    # Карта журналов доступна сразу, в том числе для ещё не начатых профилей.
    $entries = @("profile`tlog") + @(foreach ($conf in $profiles) {
        $id = [IO.Path]::GetFileNameWithoutExtension($conf)
        $id + "`t" + (Join-Path $logDir ($id + '.log'))
    })
    [IO.File]::WriteAllLines((Join-Path $logDir $logIndex), [string[]]$entries)
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    $logIndex = ''
    $verboseQueue = $true
}
Write-Host ''
if (-not $InteractiveMenu) { Write-RouterFWQueueLine ('=== ' + $env:L_BUILD_QUEUE_TITLE + ' ===') Cyan }
Write-Host ('  {0}: ' -f $env:L_BUILD_SUMMARY_PROFILES) -NoNewline
Write-RouterFWQueueValue $count Cyan -NoNewline
Write-Host (' | {0} ' -f $env:L_JOBS_LIMIT) -NoNewline
Write-RouterFWQueueValue $requestedJobs Yellow
Write-Host ('  {0}: ' -f $env:L_BUILD_SUMMARY_LOGS) -NoNewline
Write-RouterFWQueueValue (Get-RouterFWQueueLogLabel $logDir) DarkGray
if ($logIndex) {
    Write-Host ('  {0}: ' -f $env:L_BUILD_LOG_INDEX) -NoNewline
    Write-RouterFWQueueValue $logIndex Cyan
}
Write-RouterFWQueueRule
Write-Host ''
$env:ROUTERFW_QUEUE_COMPOSE_OVERRIDE = ''
$prepareFailures = @{}
if ($env:CONTAINER_EXE -and -not $env:ROUTERFW_TEST_MODE) {
    $env:ROUTERFW_QUEUE_COMPOSE_OVERRIDE = Initialize-RouterFWQueueImages $root $profiles $logDir $env:CONTAINER_EXE $prepareFailures
}
$width = ([string]$count).Length
$startBuild = {
    param($profile, $index)
    $logName = ([IO.Path]::GetFileNameWithoutExtension($profile)) + '.log'
    Start-RouterFWQueuedBuild $root $profile (Join-Path $logDir $logName)
}
$readStatus = { param($task) Read-RouterFWBuildStatus $task }
$results = @{}
$panel = @{ Live = (-not $verboseQueue -and -not [Console]::IsOutputRedirected -and
    -not $env:NO_COLOR); Lines = 0; Width = 0; Height = 0 }
$report = {
    param($profile, $status, $elapsed)
    if ($null -eq $status) {
        if ($verboseQueue) {
            $id = [IO.Path]::GetFileNameWithoutExtension($profile)
            Write-RouterFWQueueLine ('  [RUN] ' + $id) Cyan
            Write-RouterFWQueueValue ('    ' + (Join-Path (Get-RouterFWQueueLogLabel $logDir) ($id + '.log'))) DarkGray
        }
    } else {
        Clear-RouterFWQueuePanel $panel
        $row = [pscustomobject]@{ Profile = [IO.Path]::GetFileNameWithoutExtension($profile); Status = $status; Elapsed = $elapsed }
        $results[$profile] = $row
        $progress = '[' + ([string]$results.Count).PadLeft($width) + '/' + $count + ']'
        Write-RouterFWBuildResult $row $logDir $progress
    }
}
$queueState = {
    param($activeProfiles, $pendingProfiles)
    Write-RouterFWQueuePanel $panel $activeProfiles $pendingProfiles
}
# Общее время — от запуска очереди, а не сумма параллельных задач.
$batchTimer = [Diagnostics.Stopwatch]::StartNew()
try {
    $result = Invoke-RouterFWBuildQueue $profiles $maxJobs $startBuild $readStatus $report -OnQueueState $queueState -PrepareFailures $prepareFailures
} finally {
    Clear-RouterFWQueuePanel $panel
}
$batchTimer.Stop()
Write-RouterFWBuildSummary @($profiles | ForEach-Object { $results[$_] }) $batchTimer.Elapsed $logDir
exit $result
# checksum:MD5=36cc076cfb5ea5228129e8abb8937607
