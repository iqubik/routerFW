# file: system/lang/helper.ps1
# Non-executable UTF-8 data reader for user-facing helper messages.
$script:HelperMessages = @{}

function Initialize-HelperMessages {
    param([string]$Language)
    $script:HelperMessages = @{}
    if ($Language -notin @('RU', 'EN', 'FA', 'ZH')) { $Language = 'EN' }
    $path = Join-Path $PSScriptRoot ('helper.' + $Language.ToLowerInvariant() + '.env')
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "[i18n] $path" }
    foreach ($line in [IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)) {
        $at = $line.IndexOf('=')
        if ($at -le 0) { continue }
        $key = $line.Substring(0, $at)
        if ($key -cmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
            $script:HelperMessages[$key] = $line.Substring($at + 1)
        }
    }
    # При частичном обновлении словарь может быть старше массового режима.
    # Не прерываем уже начатый импорт из-за надписи для сводки. Остальные
    # ключи по-прежнему проверяет Get-HelperText без неявных подстановок.
    $resultDefaults = if ($Language -eq 'RU') {
        @{
            Result_Checked = 'ПРОВЕРЕНО'; Result_Imported = 'ИМПОРТИРОВАНО'
            Result_Skipped = 'ПРОПУЩЕНО'; Result_Error = 'ОШИБКА'
            Result_Warning = 'ПРЕДУПРЕЖДЕНИЕ'; Result_Pending = 'НЕ ОБРАБОТАНО'
            Result_Declined = 'нет подтверждения'; Result_Interrupted = 'операция профиля прервана'
        }
    } else {
        @{
            Result_Checked = 'CHECKED'; Result_Imported = 'IMPORTED'
            Result_Skipped = 'SKIPPED'; Result_Error = 'ERROR'
            Result_Warning = 'WARNING'; Result_Pending = 'NOT PROCESSED'
            Result_Declined = 'confirmation declined'; Result_Interrupted = 'profile operation interrupted'
        }
    }
    foreach ($key in $resultDefaults.Keys) {
        if (-not $script:HelperMessages[$key]) { $script:HelperMessages[$key] = $resultDefaults[$key] }
    }
}

function Get-HelperText {
    param([string]$Key, [object[]]$Values = @())
    if (-not $script:HelperMessages.ContainsKey($Key)) { throw "[i18n:$Key]" }
    $value = $script:HelperMessages[$Key]
    return [regex]::Replace($value, '@([1-9][0-9]*)@', {
        param($match)
        $index = 0
        if ([int]::TryParse($match.Groups[1].Value, [ref]$index) -and $index -le $Values.Count) {
            return [string]$Values[$index - 1]
        }
        return $match.Value
    })
}

# Визуальный каркас интерактивных инструментов. Не трогает ввод, коды
# возврата и журналы. Путь берём от каталога локализации, а не от cwd.
$script:RouterFwUiVersionPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'version.env'

function Get-RouterFwUiWidth {
    if (-not [Console]::IsOutputRedirected) {
        try {
            $width = $Host.UI.RawUI.WindowSize.Width
            if ($width -gt 1) { return [Math]::Min(118, $width - 1) }
        } catch {}
    }
    return 79
}

function Show-RouterFwRule {
    Write-Host ('─' * (Get-RouterFwUiWidth)) -ForegroundColor DarkGray
}

function Show-RouterFwFrame {
    param([string]$Title, [string]$Language = $env:SYS_LANG)
    if ($Language -notin @('RU', 'EN', 'FA', 'ZH')) { $Language = 'EN' }
    $version = ''
    if (Test-Path -LiteralPath $script:RouterFwUiVersionPath -PathType Leaf) {
        $record = Get-Content -LiteralPath $script:RouterFwUiVersionPath -ErrorAction SilentlyContinue |
            Where-Object { $_ -match '^ROUTERFW_VERSION=' } | Select-Object -First 1
        if ($record) { $version = ' ' + ($record -replace '^ROUTERFW_VERSION=', '').Trim() }
    }
    $brand = "  OpenWrt FW Windows Builder$version [$($Language.ToUpperInvariant())]"
    $link = 'https://github.com/iqubik/routerFW'
    $width = Get-RouterFwUiWidth
    if ($width -ge $brand.Length) {
        $border = '─' * ($width - 2)
        Write-Host "┌$border┐" -ForegroundColor DarkGray
        if ($width -ge $brand.Length + $link.Length + 4) {
            Write-Host "$brand    " -NoNewline -ForegroundColor Green
            Write-Host $link -ForegroundColor Cyan
        } else { Write-Host $brand -ForegroundColor Green }
        Write-Host "└$border┘" -ForegroundColor DarkGray
    } else { Write-Host 'RouterFW' -ForegroundColor Green }
    Write-Host "   $Title" -ForegroundColor Cyan
}

# Протокол счётчиков, независимый от языка и оформления консоли.
function Write-RouterFwPackageResult([string]$Status, [string]$Name, [string]$Reason = '') {
    if (-not $env:ROUTERFW_PACKAGE_STATS) { return }
    $label = Get-HelperText $Status
    $cleanName = $Name -replace '\p{Cc}', '?'
    $suffix = if ($Reason) { '  ·  ' + ($Reason -replace '\p{Cc}', '?') } else { '' }
    try {
        [IO.File]::AppendAllText("$($env:ROUTERFW_PACKAGE_STATS).details", "      [$label] $cleanName$suffix" + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    } catch { Write-Warning $_.Exception.Message }
}

function Write-RouterFwPackageStats([int]$Found, [int]$Done, [int]$Skipped, [int]$Issues) {
    if ($env:ROUTERFW_PACKAGE_STATS) {
        try {
            [IO.File]::WriteAllText($env:ROUTERFW_PACKAGE_STATS, "$Found $Done $Skipped $Issues`r`n", [Text.Encoding]::ASCII)
        } catch {
            # Лаунчер покажет отсутствие отчёта. Не подменяем статус проверки/импорта.
            Write-Warning $_.Exception.Message
        }
    }
}

function Show-RouterFwField([string]$Label, [string]$Value, [string]$Tone = 'Gray') {
    Write-Host "   $Label " -ForegroundColor Cyan -NoNewline
    Write-Host $Value -ForegroundColor $Tone
}
# checksum:MD5=01cfd72b2a6bbfebbe4d6cd56f96f437