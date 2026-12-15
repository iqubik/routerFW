<#
.SYNOPSIS
    OpenWrt/ImmortalWrt Universal Profile Creator.
    file: system\create_profile.ps1
.VERSION
    2.7 (0 to exit)
.DESCRIPTION
    Скрипт-мастер (Wizard) для создания конфигурационных файлов профилей сборки.
    Поддерживает:
    - Выбор между OpenWrt и ImmortalWrt.
    - Парсинг HTML-директорий релизов и таргетов.
    - Чтение JSON-профилей устройств (profiles.json).
    - Умный анализ пакетов (Target Default + Device Specific).
    - Навигацию (Назад/Выход) через машину состояний.
    - UX 2.0: Автозаполнение (Luci), системные имена файлов и защита от перезаписи.
    Fully synchronized with Bash version.
    - Handles new profiles.json structure (titles array).
    - Robust State Machine.
#>
param(
    [switch]$ContractTest,
    [string]$FixtureRoot,
    [string]$Case,
    [string]$OutputDir,
    [switch]$Overwrite
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# --- БЛОК ЛОКАЛИЗАЦИИ ---
$FORCE_LANG = "AUTO" # AUTO, RU, EN, FA, ZH
$ru_score = 0
try {
    $uiLang = Get-ItemProperty "HKCU:\Control Panel\Desktop" -Name PreferredUILanguages -ErrorAction SilentlyContinue
    if ($uiLang.PreferredUILanguages -match "ru-RU") { $ru_score += 3 }
    $insLang = Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Nls\Language" -Name InstallLanguage -ErrorAction SilentlyContinue
    if ($insLang.InstallLanguage -eq "0419") { $ru_score += 2 }
    $cultureName = (Get-Culture).Name
    $userLangs = (Get-WinUserLanguageList).LanguageTag
    if ($cultureName -match "ru" -or $userLangs -match "ru") { $ru_score += 4 }
} catch {}
if ([console]::OutputEncoding.CodePage -eq 866) { $ru_score += 1 }
$DetectedLang = if ($ru_score -ge 5) { "RU" } else { "EN" }
# Логика приоритета: FORCE_LANG > env:SYS_LANG > Detected
if ($FORCE_LANG -ne "AUTO") {
    $Lang = $FORCE_LANG
} elseif ($env:SYS_LANG) {
    $Lang = $env:SYS_LANG
} else {
    $Lang = $DetectedLang
}

. (Join-Path $PSScriptRoot 'lang/helper.ps1')
Initialize-HelperMessages $Lang

# --- СЛОВАРЬ (DICTIONARY) ---
$L = @{}
foreach ($key in @('HeaderTitle', 'StructureLabel', 'PathLabel', 'PromptSelect', 'PromptBack', 'PromptExit', 'ErrInput', 'Step1_Title', 'Step1_OW', 'Step1_IW', 'Step2_Title', 'Step2_Fetch', 'Step3_Title', 'Step4_Title', 'Step5_Title', 'Step5_Err', 'Step6_Title', 'Step6_ErrIB', 'Step6_Mirror', 'Step6_DefPkgs', 'Step6_AddPkgs', 'Step6_FileName', 'Step6_Exists', 'Step6_Overwrite', 'Step6_Saved', 'FinalAction')) {
    $L[$key] = Get-HelperText "Wizard_$key"
}
if (-not $L.PathLabel.EndsWith(" ")) { $L.PathLabel += " " }

# Версия читается из того же файла, что и у главного окна.
$wizardVersion = ''
$versionFile = Join-Path $PSScriptRoot 'version.env'
if (Test-Path -LiteralPath $versionFile -PathType Leaf) {
    $record = Get-Content -LiteralPath $versionFile | Where-Object { $_ -match '^ROUTERFW_VERSION=' } | Select-Object -First 1
    if ($record) { $wizardVersion = ' ' + ($record -replace '^ROUTERFW_VERSION=', '').Trim() }
}

# --- INIT ---
$ProfilesDir = Join-Path (Split-Path -Parent $PSScriptRoot) "profiles"
# Создаем рабочую папку для профилей, если её нет
if (-not $ContractTest -and -not (Test-Path $ProfilesDir)) { New-Item -ItemType Directory -Path $ProfilesDir | Out-Null }

# --- ХРАНИЛИЩЕ СОСТОЯНИЯ (GLOBAL STATE) ---
# Позволяет реализовать логику "Назад" без потери контекста.
$GlobalState = @{
    Source     = $null # OpenWrt или ImmortalWrt
    BaseUrl    = $null # Базовый URL загрузок
    RepoUrl    = $null # URL Git-репозитория
    Release    = $null # Версия релиза (или snapshots)
    Target     = $null # Архитектура (напр. ramips)
    Subtarget  = $null # Под-архитектура (напр. mt7621)
    ModelID    = $null # ID профиля (напр. beeline_smartbox-giga)
    ModelName  = $null # Человекочитаемое название
    DefPkgs    = $null # Вычисленный список пакетов
    IBUrl      = $null # Ссылка на ImageBuilder
    LastStep   = 1    # Для отслеживания направления движения
}

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---

function Get-WizardViewport {
    # Размер видимой области, а не буфера прокрутки. При перенаправлении берём безопасный размер.
    $width = 80; $height = 24
    if (-not [Console]::IsOutputRedirected) {
        try {
            $size = $Host.UI.RawUI.WindowSize
            if ($size.Width -gt 0 -and $size.Height -gt 0) { $width = $size.Width; $height = $size.Height }
        } catch {}
    }
    return @{ Width = [Math]::Max(1, $width - 1); Height = $height }
}

function Format-WizardCell([string]$Text, [int]$Width, [switch]$Pad, [switch]$NoEllipsis) {
    # Управляющие символы не должны ломать разметку; для Unicode берём верхнюю оценку ширины.
    $Text = $Text -replace '\p{Cc}|[\p{Cf}-[\u200C\u200D]]', ' '
    $measure = { param($value) Get-WizardWidth $value }
    $used = & $measure $Text
    if ($used -gt $Width) {
        $suffix = if (-not $NoEllipsis -and $Width -ge 4) { '...' } else { '' }
        $limit = $Width - $suffix.Length; $used = 0; $builder = New-Object Text.StringBuilder
        foreach ($element in [Globalization.StringInfo]::GetTextElementEnumerator($Text)) {
            $cost = & $measure $element
            if ($used + $cost -gt $limit) { break }
            [void]$builder.Append($element); $used += $cost
        }
        $Text = $builder.ToString() + $suffix; $used += $suffix.Length
    }
    if ($Pad) { $Text += ' ' * ($Width - $used) }
    return $Text
}


function Get-WizardWidth([string]$Text) {
    # Широкие знаки считаем за две ячейки; кириллица и арабский занимают одну.
    $Text = $Text -replace '[\u200C\u200D]', '' # Persian joining marks occupy zero columns.
    return ($Text -replace '[^\x00-\x7F\u0400-\u052F\u0600-\u06FF]', 'xx').Length
}

function Split-WizardText([string]$Text, [int]$Width) {
    $out = ''
    foreach ($word in ($Text -split '\s+')) {
        if (-not $word) { continue }
        $candidate = if ($out) { "$out $word" } else { $word }
        if ((Get-WizardWidth $candidate) -le $Width) { $out = $candidate; continue }
        if ($out) { Format-WizardCell $out $Width }
        # В подсказках, ID и пути подтверждения нельзя отрезать хвост:
        # там может быть единственное отличие между ревизиями устройства.
        $out = $word
        while ((Get-WizardWidth $out) -gt $Width) {
            $chunk = Format-WizardCell $out $Width -NoEllipsis
            if (-not $chunk) { break } # Окно уже одного широкого символа.
            $chunk
            $out = $out.Substring($chunk.Length)
        }
    }
    if ($out) { Format-WizardCell $out $Width }
}

function Show-WizardFrame($Screen, [string]$Title, [switch]$NoPath) {
    $width = $Screen.Width
    if (-not $env:ROUTERFW_NO_CLS -and -not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected) {
        try { Clear-Host } catch {}
    }
    $boxed = $Screen.Height -ge 16 -and $width -ge 38
    if ($boxed) {
        $rail = '─' * ([Math]::Min(118, $width)-2)
        Write-Host "┌$rail┐" -ForegroundColor DarkGray
    }
    if ($Screen.Height -ge 10) {
        $brand = "  OpenWrt FW Windows Builder$wizardVersion [$Lang]"
        $link = 'https://github.com/iqubik/routerFW'
        if ((Get-WizardWidth "$brand    $link") -le $width) {
            Write-Host "$brand    " -NoNewline -ForegroundColor Green
            Write-Host $link -ForegroundColor Cyan
        } else { Write-Host (Format-WizardCell $brand $width) -ForegroundColor Green }
    }
    if ($boxed) { Write-Host "└$rail┘" -ForegroundColor DarkGray }
    Write-Host (Format-WizardCell "   $($L.HeaderTitle) / $Title" $width) -ForegroundColor Cyan
    if (-not $NoPath -and $Screen.Height -ge 16) {
        $path = @($GlobalState.Source, $GlobalState.Release, $GlobalState.Target, $GlobalState.Subtarget, $GlobalState.ModelName) |
            Where-Object { $_ }
        if ($path) { Write-Host (Format-WizardCell ('   ' + ($path -join ' > ')) $width) -ForegroundColor DarkGray }
    }
}

function Show-WizardRule([int]$Width) {
    Write-Host ('─' * [Math]::Min(118, $Width)) -ForegroundColor DarkGray
}

function Show-WizardActions([string]$Action, [int]$Width) {
    foreach ($part in [regex]::Split((Format-WizardCell $Action $Width), '(\[[A-Za-z0-9/]+\])')) {
        if (-not $part) { continue }
        if ($part -match '^\[(.+)\]$') {
            Write-Host '[' -NoNewline -ForegroundColor Cyan
            Write-Host $Matches[1] -NoNewline -ForegroundColor Yellow
            Write-Host ']' -NoNewline -ForegroundColor Cyan
        } else { Write-Host $part -NoNewline -ForegroundColor Cyan }
    }
    Write-Host ''
}

function Read-WizardPage([string]$Title, [string]$Hint, [string[]]$Items, [string[]]$Details = @(),
                         [switch]$ViewOnly, [switch]$FirstStep) {
    $offset = 0; $errorLine = ''; $detail = ''
    # Ширина зависит от содержимого, а не от доли экрана. Узкий столбец удобен для релизов.
    $longest = 0
    foreach ($item in $Items) { $longest = [Math]::Max($longest, (Get-WizardWidth $item)) }
    $longestDetail = $longest
    foreach ($key in $Details) { $longestDetail = [Math]::Max($longestDetail, (Get-WizardWidth $key)) }
    $numberWidth = [Math]::Max(2, ("$($Items.Count)").Length)
    $natural = $numberWidth + 3 + $longest
    :PageLoop while ($true) {
        $screen = Get-WizardViewport
        $width = $screen.Width
        $minimum = if ($Details.Count) { 29 } else { 14 }
        $cap = if ($FirstStep) { $width } else { 40 }
        $cell = [Math]::Min($width, [Math]::Max($minimum, [Math]::Min($natural, $cap)))
        $limit = if ($Details.Count) { 3 } else { 4 }
        $columns = [Math]::Max(1, [Math]::Min($limit, [int][Math]::Floor(($width+3)/($cell+3))))
        if ($columns -eq 1) { $cell = $width }
        $hints = @(Split-WizardText $Hint $width)
        # Для ?номер учитываем длинный ID заранее: листание не должно менять номера.
        # Место под рамки и подсказки уступаем строкам выбора, а не вытесняем ввод.
        $detailRows = [Math]::Max(2, [int][Math]::Ceiling($longestDetail / [Math]::Max(1, $width-1)))
        $fixed = 5 + $detailRows + [int]($screen.Height -ge 10) + [int]($screen.Height -ge 14)
        $frame = $screen
        if ($screen.Height -ge 16) {
            if ($screen.Height - $fixed - 5 - $hints.Count -ge 3) { $fixed += 5 }
            else { $frame = @{ Width = $width; Height = 15 } }
        }
        if ($screen.Height -lt 13 -or $screen.Height - $fixed - $hints.Count -lt 3) { $hints = @() }
        $rows = [Math]::Max(1, $screen.Height - $fixed - $hints.Count)
        $size = $rows * $columns
        $total = [Math]::Max(1, [int][Math]::Ceiling($Items.Count / $size))
        # При изменении размера сохраняем позицию в списке, а не старый номер страницы.
        $page = [Math]::Min($total - 1, [int][Math]::Floor($offset / $size))
        $offset = $page * $size
        $end = [Math]::Min($Items.Count, $offset + $size)
        Show-WizardFrame $frame $Title -NoPath:$FirstStep
        foreach ($line in $hints) { Write-Host $line -ForegroundColor Gray }
        if ($frame.Height -ge 16) { Show-WizardRule $width }
        $ansi = -not [Console]::IsOutputRedirected -and -not (Test-Path Env:NO_COLOR) -and
            ($env:WT_SESSION -or $Host.UI.SupportsVirtualTerminal)
        $esc = [char]27
        $gap = if ($width - ($columns * $cell + 3 * ($columns - 1)) -ge 3) { '   ' } else { '' }
        for ($i = $offset; $i -lt $end; $i += $columns) {
            $stripe = $ansi -and (([int][Math]::Floor(($i-$offset)/$columns)) % 2 -eq 1)
            $parts = [Collections.Generic.List[string]]::new()
            for ($c = 0; $c -lt $columns -and $i+$c -lt $end; $c++) {
                $idx = $i + $c
                $id = [string]($idx+1)
                $after = " " * (1 + $numberWidth - $id.Length)
                $tag = "[$id]$after"
                if ($cell -lt $tag.Length+1) {
                    $parts.Add((Format-WizardCell $tag $cell))
                } else {
                    $label = Format-WizardCell $Items[$idx] ($cell-$tag.Length) -Pad
                    if ($stripe) {
                        $parts.Add(("{0}[90m[{0}[93m{1}{0}[90m]{2}{0}[39m{3}" -f $esc,$id,$after,$label))
                    } else { $parts.Add("$tag$label") }
                }
            }
            if ($stripe) {
                # Сохраняем фоновую полосу между ячейками, как в таблице главного окна.
                $tail = ' ' * (($columns - $parts.Count) * ($cell+3))
                Write-Host ("$esc[48;5;235m" + $gap + ($parts -join '   ') + $tail + "$esc[0m")
            } else {
                $padding = $gap
                foreach ($part in $parts) {
                    Write-Host $padding -NoNewline
                    if ($part -match '^(\[)([0-9]+)(\] +)(.*)$') {
                        Write-Host $Matches[1] -NoNewline -ForegroundColor DarkGray
                        Write-Host $Matches[2] -NoNewline -ForegroundColor Yellow
                        Write-Host $Matches[3] -NoNewline -ForegroundColor DarkGray
                        Write-Host $Matches[4] -NoNewline -ForegroundColor Gray
                    } else { Write-Host $part -NoNewline -ForegroundColor Yellow }
                    $padding = '   '
                }
                Write-Host ''
            }
        }
        if ($detail) {
            foreach ($line in (Split-WizardText $detail $width)) { Write-Host $line -ForegroundColor Cyan }
        }
        if ($errorLine) { Write-Host (Format-WizardCell $errorLine $width) -ForegroundColor Red }
        if ($Items.Count -eq 0) { Write-Host (Format-WizardCell (Get-HelperText Wizard_PageEmpty) $width) -ForegroundColor Yellow }
        if ($frame.Height -ge 16) { Show-WizardRule $width }
        if ($total -gt 1) {
            $status = Get-HelperText Wizard_PageStatus @(($page+1),$total,($total-$page-1))
            if ((Get-WizardWidth $status) -gt $width) { $status = "$($page+1)/$total (+$($total-$page-1))" }
            Write-Host (Format-WizardCell $status $width) -ForegroundColor Cyan
        }
        $actions = @()
        if ($total -gt 1) {
            $keys = Get-HelperText Wizard_PageKeys
            if ((Get-WizardWidth $keys) -gt $width) { $keys = '[P] <  [N] >' }
            $actions += $keys
        }
        if ($ViewOnly) { $actions += ("[Z/0] {0}" -f $L.PromptBack) }
        elseif ($FirstStep) { $actions += ("[0] {0}" -f $L.PromptExit) }
        else { $actions += ("[Z] {0}  [0] {1}" -f $L.PromptBack, $L.PromptExit) }
        foreach ($action in $actions) { Show-WizardActions $action $width }
        if ($Items.Count -and -not $FirstStep -and $screen.Height -ge 14) {
            Write-Host (Format-WizardCell (Get-HelperText Wizard_PageDetails) $width) -ForegroundColor DarkGray
        }
        Write-Host (Format-WizardCell ($L.PromptSelect + ": ") $width) -NoNewline -ForegroundColor Cyan
        $value = Read-Host
        if ($null -eq $value) { exit 1 }
        $value = $value.Trim()
        $detail = ''; $errorLine = ''
        switch ($value) {
            '0' { if ($ViewOnly) { return -1 }; exit 0 }
            'z' { if (-not $FirstStep) { return -1 } }
            'p' { if ($page -gt 0) { $offset -= $size }; continue PageLoop }
            'n' { if ($page+1 -lt $total) { $offset += $size }; continue PageLoop }
        }
        if ($value -cmatch '^(\??)([0-9]{1,9})$') {
            $number = [int]$Matches[2]
            if ($number -ge 1 -and $number -le $Items.Count) {
                if (-not $Matches[1] -and -not $ViewOnly) { return $number }
                $offset = $number - 1
                $detail = if ($Details.Count -ge $number) { $Details[$number-1] } else { $Items[$number-1] }
                continue
            }
        }
        if ($value) { $errorLine = $L.ErrInput }
    }
}

function Show-WizardFinalScreen([string]$Title = $L.Step6_Title) {
    $screen = Get-WizardViewport
    Show-WizardFrame $screen $Title
    if ($screen.Height -ge 16) { Show-WizardRule $screen.Width }
}

function Show-WizardHint([string]$Text, [string]$Color = 'Gray') {
    foreach ($line in @(Split-WizardText $Text ((Get-WizardViewport).Width))) {
        Write-Host $line -ForegroundColor $Color
    }
}

function Get-SourceDetails($Source) {
    switch ($Source) {
        "OpenWrt" { return @{ BaseUrl = "https://downloads.openwrt.org"; RepoUrl = "https://github.com/openwrt/openwrt.git" } }
        "ImmortalWrt" { return @{ BaseUrl = "https://downloads.immortalwrt.org"; RepoUrl = "https://github.com/immortalwrt/immortalwrt.git" } }
        default { throw (Get-HelperText Wizard_SourceUnsupported @($Source)) }
    }
}

function Get-ProfilePackages($Data, [string]$ModelID) {
    if (-not $Data -or -not ($Data.default_packages -is [array]) -or -not $Data.profiles -or
        -not $Data.profiles.PSObject.Properties[$ModelID]) { throw (Get-HelperText Wizard_NoProfile @($ModelID)) }
    $profile = $Data.profiles.PSObject.Properties[$ModelID].Value
    $devicePackages = @($profile.device_packages | Where-Object { $_ -is [string] })
    if ($profile.device_packages -and $devicePackages.Count -ne @($profile.device_packages).Count) {
        throw (Get-HelperText Wizard_DevicePackages @($ModelID))
    }
    $remove = @($devicePackages | Where-Object { $_.StartsWith('-') } | ForEach-Object { $_.Substring(1) })
    $add = @($devicePackages | Where-Object { -not $_.StartsWith('-') })
    $packages = @($Data.default_packages | Where-Object { $_ -is [string] -and $_ -notin $remove }) + $add
    $title = if ($profile.titles -and $profile.titles[0].title) { $profile.titles[0].title } else { $profile.title }
    if (-not $title) { $title = $ModelID }
    return [PSCustomObject]@{ Title = [string]$title; Packages = ($packages | Where-Object { $_ } | Sort-Object -Unique) -join " " }
}

function Merge-Packages([string]$Packages, [string]$Extra) {
    $values = @("$Packages $Extra" -split '\s+' | Where-Object { $_ })
    return ($values | Sort-Object -Unique) -join " "
}

function Get-TargetArch([string]$Target, [string]$Subtarget) {
    $arch = switch -Wildcard ($Target) {
        'ramips'   { 'mipsel_24kc' }
        'ath79'    { 'mips_24kc' }
        'ar71xx'   { 'mips_24kc' }
        'lantiq'   { 'mips_24kc' }
        'realtek'  { 'mips_24kc' }
        'x86'      { if ($Subtarget -eq '64') { 'x86_64' } else { 'i386_pentium4' } }
        'mediatek' {
            if ($Subtarget -match 'mt798|mt7622|filogic') { 'aarch64_cortex-a53' }
            elseif ($Subtarget -eq 'mt7623') { 'arm_cortex-a7_neon-vfpv4' }
            else { $null }
        }
        'mvebu'    { if ($Subtarget -eq 'cortexa72') { 'aarch64_cortex-a72' } else { 'arm_cortex-a9_vfpv3-d16' } }
        'ipq40xx'  { 'arm_cortex-a7_neon-vfpv4' }
        'ipq806x'  { 'arm_cortex-a15_neon-vfpv4' }
        'rockchip' { 'aarch64_generic' }
        'bcm27xx' {
            if ($Subtarget -eq 'bcm2711') { 'aarch64_cortex-a72' }
            elseif ($Subtarget -eq 'bcm2710') { 'aarch64_cortex-a53' }
            else { 'arm_arm1176jzf-s_vfp' }
        }
        'sunxi' { 'arm_cortex-a7_neon-vfpv4' }
        'layerscape' { if ($Subtarget -eq '64b') { 'aarch64_generic' } else { 'arm_cortex-a7_neon-vfpv4' } }
        '*64*' { 'aarch64_generic' }
        default { $null }
    }
    if ([string]::IsNullOrWhiteSpace($arch)) { throw (Get-HelperText Wizard_TargetUnsupported @($Target, $Subtarget)) }
    return $arch
}

function Get-ImageBuilderUrl([string]$Source, [string]$FinalUrl, [string]$Html, [string]$Mirror) {
    $match = [regex]::Match($Html, 'href="((openwrt|immortalwrt)-imagebuilder-[^"]+\.tar\.(xz|zst))"')
    if (-not $match.Success) { throw (Get-HelperText Wizard_NoImageBuilder) }
    $url = "$FinalUrl$($match.Groups[1].Value)"
    if ($Source -eq "ImmortalWrt") {
        switch ($Mirror) {
            "official" { }
            "sjtu" { $url = $url.Replace("https://downloads.immortalwrt.org", "https://mirrors.sjtug.sjtu.edu.cn/immortalwrt") }
            "kyaru" { $url = $url.Replace("https://downloads.immortalwrt.org", "https://immortalwrt.kyarucloud.moe") }
            default { $url = $url.Replace("https://downloads.immortalwrt.org", "https://mirrors.pku.edu.cn/immortalwrt") }
        }
    }
    return $url
}

function Normalize-ProfileName([string]$Value, [string]$Default) {
    $name = if ([string]::IsNullOrWhiteSpace($Value)) { $Default } else {
        $Value.Trim().ToLowerInvariant() -replace '[\s\-\.]+', '_' -replace '[^a-z0-9_]', ''
    }
    if ([string]::IsNullOrWhiteSpace($name) -or $name -eq '.' -or $name -eq '..') {
        throw (Get-HelperText Wizard_BadName)
    }
    return $name
}

function Render-Profile($Values) {
    return @"
# === Profile for $($Values.ModelID) ($($Values.Source) $($Values.Release)) ===

PROFILE_NAME="$($Values.ProfileName)"
TARGET_PROFILE="$($Values.ModelID)"

COMMON_LIST="$($Values.Packages)"

# === IMAGE BUILDER CONFIG
IMAGEBUILDER_URL="$($Values.IBUrl)"
#CUSTOM_KEYS="https://fantastic-packages.github.io/packages/releases/24.10/53ff2b6672243d28.pub"
#CUSTOM_REPOS="src/gz fantastic_luci https://fantastic-packages.github.io/packages/releases/24.10/packages/$($Values.Arch)/luci
#src/gz fantastic_packages https://fantastic-packages.github.io/packages/releases/24.10/packages/$($Values.Arch)/packages
#src/gz fantastic_special https://fantastic-packages.github.io/packages/releases/24.10/packages/$($Values.Arch)/special"
#DISABLED_SERVICES="transmission-daemon minidlna"
IMAGE_PKGS="`$COMMON_LIST"
#IMAGE_EXTRA_NAME="custom"

# === Extra config options
#ROOTFS_SIZE="512"
#KERNEL_SIZE="64"

# === SOURCE BUILDER CONFIG
SRC_REPO="$($Values.RepoUrl)"
SRC_BRANCH="$($Values.Branch)"
SRC_TARGET="$($Values.Target)"
SRC_SUBTARGET="$($Values.Subtarget)"
SRC_ARCH="$($Values.Arch)"
SRC_PACKAGES="`$IMAGE_PKGS"
# Number of cores, "safe" (all-1), or "debug" for single-core verbose build
SRC_CORES="safe"

# Master switch: SRC_PREBUILT=off | auto | required.
# off disables prebuilt components; auto tries selected compatible components and falls back to in-tree tools on a fresh workdir; required fails if selected components cannot be verified/prepared.
SRC_PREBUILT="off"
# These component selectors are subordinate to SRC_PREBUILT and have no effect when it is off.
# Per component: auto = include when compatible; off = exclude.
# Components: HOST_TOOLS, TOOLCHAIN, LLVM.
SRC_PREBUILT_HOST_TOOLS="auto"
SRC_PREBUILT_TOOLCHAIN="auto"
SRC_PREBUILT_LLVM="auto"

## SPACE SAVING (For 4MB / 8MB flash devices)
#    - CONFIG_LUCI_SRCDIET=y      -> Compresses Lua/JS in LuCI (saves ~100-200KB)
#    - CONFIG_IPV6=n              -> Completely removes IPv6 support (saves ~300KB)
#    - CONFIG_KERNEL_DEBUG_INFO=n -> Removes debugging information from the kernel
#    - CONFIG_STRIP_KERNEL_EXPORTS=y -> Strips kernel export symbols (if no external kmods needed)
## FILE SYSTEMS (For SD cards / x86 / NanoPi)
#    By default, SquashFS (Read-Only) is created. EXT4 is recommended for SBCs.
#    - CONFIG_TARGET_ROOTFS_SQUASHFS=n -> Disable SquashFS
#    - CONFIG_TARGET_ROOTFS_EXT4FS=y   -> Enable EXT4 (Read/Write partition)
#    - CONFIG_TARGET_ROOTFS_TARGZ=y    -> Create an archive (for containers/backups)
## DEBUGGING AND LOGS
#    - CONFIG_KERNEL_PRINTK=n     -> Disables boot log output to console (quiet boot)
#    - CONFIG_BUILD_LOG=y         -> Saves build logs for each package (to debug build errors)
## FORCED MODULE INCLUSION
#    If a package fails to install via SRC_PACKAGES, you can force-enable it here.
# CONFIG_PACKAGE_kmod-usb-net-rndis=y

SRC_EXTRA_CONFIG='CONFIG_TARGET_$($Values.Target)=y
CONFIG_TARGET_$($Values.Target)_$($Values.Subtarget)=y
CONFIG_TARGET_$($Values.Target)_$($Values.Subtarget)_DEVICE_$($Values.ModelID)=y
CONFIG_DEVEL=y
CONFIG_CCACHE=y
CONFIG_CCACHE_DIR="/ccache"'

"@
}

function Write-ProfileSafely([string]$Path, [string]$Content, [switch]$AllowOverwrite) {
    if ((Test-Path -LiteralPath $Path) -and -not $AllowOverwrite) { throw (Get-HelperText Wizard_OverwriteUnauthorized) }
    $parent = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $parent -PathType Container)) { throw (Get-HelperText Wizard_NoOutputDirectory) }
    $temporaryPath = Join-Path $parent ("." + [System.IO.Path]::GetFileName($Path) + "." + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [System.IO.File]::WriteAllText($temporaryPath, $Content, (New-Object System.Text.UTF8Encoding($false)))
        if ($AllowOverwrite) {
            Move-Item -LiteralPath $temporaryPath -Destination $Path -Force
        } else {
            [System.IO.File]::Move($temporaryPath, $Path)
        }
    } finally {
        if (Test-Path -LiteralPath $temporaryPath) { Remove-Item -LiteralPath $temporaryPath -Force }
    }
}

function Invoke-ContractTest {
    $repoRoot = Split-Path -Parent $PSScriptRoot
    $fixtureRootFull = [System.IO.Path]::GetFullPath($FixtureRoot)
    $expectedFixtureRoot = [System.IO.Path]::GetFullPath((Join-Path $repoRoot "tests\wizard\fixtures"))
    if (-not $fixtureRootFull.Equals($expectedFixtureRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Fixture root is not the checked-in wizard fixture directory"
    }
    $outputFull = [System.IO.Path]::GetFullPath($OutputDir)
    $tmpRoot = [System.IO.Path]::GetFullPath((Join-Path $repoRoot "tmp")) + [System.IO.Path]::DirectorySeparatorChar
    if (-not $outputFull.StartsWith($tmpRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Contract output must stay under repository tmp"
    }
    $cases = Get-Content -LiteralPath (Join-Path $fixtureRootFull "cases.json") -Raw | ConvertFrom-Json
    $caseData = $cases.PSObject.Properties[$Case].Value
    if (-not $caseData) { throw "Unknown wizard fixture case: $Case" }
    $sourceInfo = Get-SourceDetails $caseData.source
    $releasePath = if ($caseData.release -eq "snapshots") { "snapshots" } else { "releases/$($caseData.release)" }
    $finalUrl = "$($sourceInfo.BaseUrl)/$releasePath/targets/$($caseData.target)/$($caseData.subtarget)/"
    $profileJson = Get-Content -LiteralPath (Join-Path $fixtureRootFull $caseData.profiles_json) -Raw | ConvertFrom-Json
    $selection = Get-ProfilePackages $profileJson $caseData.model_id
    $packages = Merge-Packages $selection.Packages $caseData.extra_packages
    $html = Get-Content -LiteralPath (Join-Path $fixtureRootFull $caseData.listing) -Raw
    $ibUrl = Get-ImageBuilderUrl $caseData.source $finalUrl $html $caseData.mirror
    $arch = Get-TargetArch $caseData.target $caseData.subtarget
    $profileName = Normalize-ProfileName $caseData.profile_name $caseData.profile_name
    $branch = if ($caseData.release -eq "snapshots") { "master" } else { "v$($caseData.release)" }
    $content = Render-Profile @{ ProfileName = $profileName; ModelID = $caseData.model_id;
        Source = $caseData.source; Release = $caseData.release; Packages = $packages; IBUrl = $ibUrl;
        RepoUrl = $sourceInfo.RepoUrl; Branch = $branch; Target = $caseData.target;
        Subtarget = $caseData.subtarget; Arch = $arch }
    New-Item -ItemType Directory -Path $outputFull -Force | Out-Null
    Write-ProfileSafely (Join-Path $outputFull "$profileName.conf") $content -AllowOverwrite:$Overwrite
    Write-Output "[OK] $Case $arch"
}

if ($ContractTest) {
    try { Invoke-ContractTest; exit 0 }
    catch { [Console]::Error.WriteLine("[WIZARD CONTRACT ERROR] $($_.Exception.Message)"); exit 2 }
}

# Логика скрипта построена на машине состояний.
# Переменная $Step определяет текущий экран.
# --- ОСНОВНОЙ ЦИКЛ ---
$Step = 1
:MainLoop while ($true) {
    try {
        switch ($Step) {
            # ШАГ 1: ВЫБОР ИСТОЧНИКА
            1 {
                # Сброс состояния при возврате в начало
                $GlobalState.Source = $null
                $sel = Read-WizardPage $L.Step1_Title (Get-HelperText Wizard_ExplainSource) @($L.Step1_OW, $L.Step1_IW) -FirstStep
                if ($sel -eq 1) {
                    $GlobalState.Source = "OpenWrt"
                } else {
                    $GlobalState.Source = "ImmortalWrt"
                }
                $sourceInfo = Get-SourceDetails $GlobalState.Source
                $GlobalState.BaseUrl = $sourceInfo.BaseUrl
                $GlobalState.RepoUrl = $sourceInfo.RepoUrl
                $GlobalState.LastStep = 1; $Step++ 
            }

            # ШАГ 2: ВЫБОР РЕЛИЗА
            2 {
                $GlobalState.Release = $null; $GlobalState.Target = $null; $GlobalState.Subtarget = $null; $GlobalState.ModelName = $null
                $url = "$($GlobalState.BaseUrl)/releases/"
                $html = (Invoke-WebRequest -Uri $url -UseBasicParsing).Content
                # Regex парсит ссылки вида "23.05.0/" или "snapshots/"
                $releases = @([regex]::Matches($html, 'href="(\d{2}\.\d{2}\.[^"/]+/|snapshots/)"') | 
                            ForEach-Object { $_.Groups[1].Value.TrimEnd('/') } | 
                            Select-Object -Unique | Sort-Object -Descending)
                $idx = Read-WizardPage $L.Step2_Title (Get-HelperText Wizard_ExplainRelease) $releases
                if ($idx -eq -1) { $Step--; continue }
                $GlobalState.Release = $releases[($idx-1)]
                $GlobalState.LastStep = 2; $Step++
            }

            # ШАГ 3: ВЫБОР АРХИТЕКТУРЫ (TARGET)
            3 {
                $GlobalState.Target = $null; $GlobalState.Subtarget = $null; $GlobalState.ModelName = $null
                $rel = $GlobalState.Release
                $baseUrl = $GlobalState.BaseUrl
                # Формируем URL в зависимости от того, релиз это или снапшот
                $targetUrl = if ($rel -eq "snapshots") { "$baseUrl/snapshots/targets/" } else { "$baseUrl/releases/$rel/targets/" }
                $html = (Invoke-WebRequest -Uri $targetUrl -UseBasicParsing).Content
                # Исключаем служебные папки (backups, kmodindex)
                $targets = @([regex]::Matches($html, 'href="([^"\./ ]+/)"') | 
                        ForEach-Object { $_.Groups[1].Value.TrimEnd('/') } | 
                        Where-Object { $_ -notin @('backups', 'kmodindex', 'parent') })
                $idx = Read-WizardPage $L.Step3_Title (Get-HelperText Wizard_ExplainTarget) $targets
                if ($idx -eq -1) { $Step--; continue }
                $GlobalState.Target = $targets[($idx-1)]
                $GlobalState.LastStep = 3; $Step++
            }

            # ШАГ 4: ВЫБОР ПОД-АРХИТЕКТУРЫ (SUBTARGET)
            4 {
                $GlobalState.Subtarget = $null; $GlobalState.ModelName = $null
                $rel = $GlobalState.Release; $baseUrl = $GlobalState.BaseUrl; $tar = $GlobalState.Target
                $baseTargetUrl = if ($rel -eq "snapshots") { "$baseUrl/snapshots/targets/$tar/" } else { "$baseUrl/releases/$rel/targets/$tar/" }
                $GlobalState.CurrentTargetUrl = $baseTargetUrl
                $html = (Invoke-WebRequest -Uri $baseTargetUrl -UseBasicParsing).Content
                $subtargets = @([regex]::Matches($html, 'href="([^"\./ ]+/)"') | 
                            ForEach-Object { $_.Groups[1].Value.TrimEnd('/') } | 
                            Where-Object { $_ -notin @('backups', 'kmodindex', 'packages', 'parent') })

                # АВТОМАТИЗАЦИЯ: Если папка одна (часто generic), пропускаем выбор
                if ($subtargets.Count -le 1) {
                    # АВТО-ПЕРЕХОД
                    if ($GlobalState.LastStep -eq 5) { $Step--; continue } # Если шли назад с 5-го, прыгаем на 3-й
                    $GlobalState.Subtarget = if ($subtargets.Count -eq 1) { $subtargets[0] } else { "generic" }
                    $GlobalState.LastStep = 4; $Step++ 
                    continue
                } else {
                    $idx = Read-WizardPage $L.Step4_Title (Get-HelperText Wizard_ExplainSubtarget) $subtargets
                    if ($idx -eq -1) { $Step--; continue }
                    $GlobalState.Subtarget = $subtargets[($idx-1)]
                    $GlobalState.LastStep = 4; $Step++
                }
            }

            # ШАГ 5: ВЫБОР МОДЕЛИ И АНАЛИЗ ПАКЕТОВ
            5 {
                $GlobalState.ModelID = $null; $GlobalState.ModelName = $null
                $finalUrl = "$($GlobalState.CurrentTargetUrl)$($GlobalState.Subtarget)/"
                $GlobalState.FinalUrl = $finalUrl
                try {
                    $data = Invoke-RestMethod -Uri "$($finalUrl)profiles.json"
                } catch {
                    $data = $null
                }
                # Собираем идентификаторы устройств из ключей profiles.
                # Не показываем выбор «1–0», если каталог пуст или не загрузился.
                $profileIds = @()
                if ($null -ne $data.profiles) {
                    $profileIds = @($data.profiles.PSObject.Properties.Name | Where-Object { $_ } | Sort-Object)
                }
                if ($profileIds.Count -eq 0) {
                    # Иначе единственный subtarget автоматически вернёт нас к тому же сбою.
                    $GlobalState.LastStep = 5
                    Write-Host "$($L.Step5_Err)" -ForegroundColor Red; Start-Sleep 2; $Step--; continue
                }
                $profileList = @()
                for ($i=0; $i -lt $profileIds.Count; $i++) {
                    $id = $profileIds[$i]
                    $pObj = $data.profiles.$id
                    # Prioritize 'titles' array, fallback to 'title' string, fallback to ID
                    $title = if ($pObj.titles) { $pObj.titles[0].title } else { $pObj.title }
                    if (-not $title) { $title = $id }

                    $profileList += [PSCustomObject]@{ ID = $id; Title = $title }
                }
                $idx = Read-WizardPage $L.Step5_Title (Get-HelperText Wizard_ExplainModel) $profileList.Title $profileIds
                if ($idx -eq -1) { $GlobalState.LastStep = 5; $Step--; continue }
                
                $selectedProfile = $profileList[($idx-1)]
                $GlobalState.ModelID = $selectedProfile.ID
                $GlobalState.ModelName = $selectedProfile.Title
                # Analyze device package additions and exclusions through the shared pure helper.
                $selection = Get-ProfilePackages $data $selectedProfile.ID
                $GlobalState.ModelName = $selection.Title
                $GlobalState.DefPkgs = $selection.Packages
                $GlobalState.LastStep = 5; $Step++
            }

            # --- ШАГ 6: ФИНАЛИЗАЦИЯ И ГЕНЕРАЦИЯ ---
            6 {
                Show-WizardFinalScreen
                
                # 1. Поиск ImageBuilder
                $folderHtml = (Invoke-WebRequest -Uri $GlobalState.FinalUrl -UseBasicParsing).Content
                if ($folderHtml -match 'href="((openwrt|immortalwrt)-imagebuilder-[^"]+\.tar\.(xz|zst))"') {
                    $mirror = "official"
                    if ($GlobalState.Source -eq "ImmortalWrt") {
                        Show-WizardFinalScreen (Get-HelperText Wizard_FinishMirror)
                        Show-WizardHint $L.Step6_Mirror
                        $mirrors = @('PKU (mirrors.pku.edu.cn)', 'SJTU (mirrors.sjtug.sjtu.edu.cn)',
                                     (Get-HelperText Wizard_Official), 'KyaruCloud (CDN)')
                        for ($i=0; $i -lt $mirrors.Count; $i++) {
                            Show-WizardHint ("[{0}] {1}" -f ($i+1), $mirrors[$i]) Cyan
                        }

                        do {
                            Show-WizardHint (Get-HelperText Wizard_MirrorChoice)
                            $mirrorSel = Read-Host ">"
                            if ($null -eq $mirrorSel) { exit 1 }
                            if ($mirrorSel -eq "" -or $mirrorSel -match '^[1-4]$') { break }
                            Write-Host (Get-HelperText Wizard_ErrInput) -ForegroundColor Red
                        } while ($true)
                        $mirror = switch ($mirrorSel) { '2' { 'sjtu' } '3' { 'official' } '4' { 'kyaru' } default { 'pku' } }
                    }
                    $GlobalState.IBUrl = Get-ImageBuilderUrl $GlobalState.Source $GlobalState.FinalUrl $folderHtml $mirror
                } else {
                    Write-Host "$($L.Step6_ErrIB)" -ForegroundColor Red

                    if ($null -eq (Read-Host (Get-HelperText Wizard_ReturnDevice))) { exit 1 }
                    $Step--; continue
                }

                # 2. Обработка пакетов (Объединяем всё в один COMMON_LIST как в образце)
                $defaultPackages = @($GlobalState.DefPkgs -split '\s+' | Where-Object { $_ })
                do {
                    Show-WizardFinalScreen $L.Step6_DefPkgs
                    Show-WizardHint (Get-HelperText Wizard_FinishPackageCount @($defaultPackages.Count))
                    Show-WizardHint (Get-HelperText Wizard_PagePackages)
                    Show-WizardHint (Get-HelperText Wizard_ExplainPackages)
                    Show-WizardHint $L.Step6_AddPkgs
                    $inputPkgs = Read-Host ">"
                    if ($null -eq $inputPkgs) { exit 1 }
                    if ($inputPkgs.Trim() -ne '?') { break }
                    $null = Read-WizardPage $L.Step6_DefPkgs (Get-HelperText Wizard_PagePackages) $defaultPackages -ViewOnly
                } while ($true)
                if ($inputPkgs.ToLower() -eq 'z') { $GlobalState.LastStep = 6; $Step--; continue }
                
                $extraPkgs = if ([string]::IsNullOrWhiteSpace($inputPkgs)) { "luci" } else { $inputPkgs }
                # Собираем базу + ввод пользователя в одну строку без дубликатов
                $finalCommonList = Merge-Packages $GlobalState.DefPkgs $extraPkgs
                # Resolve package architecture with the same fail-closed helper as contract tests.
                $arch = Get-TargetArch $GlobalState.Target $GlobalState.Subtarget

                # 4. Формирование имени файла (Полное, как вы просили)
                $verClean = ($GlobalState.Release -replace '\.', '') -replace 'snapshots', 'snap'
                $srcShort = if ($GlobalState.Source -eq 'ImmortalWrt') { 'iw' } else { 'ow' }
                $modClean = $GlobalState.ModelID -replace '-', '_'
                $defaultName = "${modClean}_${verClean}_${srcShort}_full"

                $profileName = $null
                $allowOverwrite = $false
                $nameError = ''
                do {
                    Show-WizardFinalScreen (Get-HelperText Wizard_FinishName)
                    Show-WizardHint (Get-HelperText Wizard_ExplainFilename)
                    Show-WizardHint "[$defaultName]" Cyan
                    Show-WizardHint $L.Step6_FileName
                    if ($nameError) { Show-WizardHint $nameError Red }
                    $inputName = Read-Host ">"
                    if ($null -eq $inputName) { exit 1 }
                    if ($inputName.ToLower() -eq 'z') { $GlobalState.LastStep = 6; $Step--; continue MainLoop }
                    $nameError = ''
                    try {
                        $profileName = Normalize-ProfileName $inputName $defaultName
                    } catch {
                        $nameError = $_.Exception.Message
                        continue
                    }

                    # Проверка на существование
                    $candidatePath = Join-Path $ProfilesDir "$profileName.conf"
                    if (Test-Path $candidatePath) {
                        Show-WizardFinalScreen (Get-HelperText Wizard_FinishName)
                        Show-WizardHint "$($L.Step6_Exists) profiles/$profileName.conf" Yellow
                        Show-WizardHint (Get-HelperText Wizard_OverwriteNote)
                        Show-WizardHint $L.Step6_Overwrite
                        $ovr = Read-Host ">"
                        if ($null -eq $ovr) { exit 1 }
                        if ($ovr.Trim().ToLower() -ne 'y') { continue }
                        $allowOverwrite = $true
                    }
                    break 
                } while ($true)

                # 5. СОХРАНЕНИЕ (СТРУКТУРА ПО ВАШЕМУ ОБРАЗЦУ)
                $confPath = Join-Path $ProfilesDir "$profileName.conf"
                $gitBranch = if ($GlobalState.Release -eq "snapshots") { "master" } else { "v$($GlobalState.Release)" }
                
                $content = Render-Profile @{ ProfileName = $profileName; ModelID = $GlobalState.ModelID;
                    Source = $GlobalState.Source; Release = $GlobalState.Release; Packages = $finalCommonList;
                    IBUrl = $GlobalState.IBUrl; RepoUrl = $GlobalState.RepoUrl; Branch = $gitBranch;
                    Target = $GlobalState.Target; Subtarget = $GlobalState.Subtarget; Arch = $arch }
                Write-ProfileSafely $confPath $content -AllowOverwrite:$allowOverwrite
                Show-WizardFinalScreen (Get-HelperText Wizard_FinishSaved)
                Show-WizardHint "[OK] $($L.Step6_Saved) profiles/$profileName.conf" Green
                
                Show-WizardHint $L.FinalAction
                $nextAction = Read-Host ">"
                if ($null -eq $nextAction -or $nextAction.Trim() -eq '0') { exit 0 }
                $Step = 1
            } # <-- Закрывает Шаг 6
        } # <-- Закрывает Switch
    } catch {
        Write-Host "`n$(Get-HelperText Wizard_Fatal @($_.Exception.Message))" -ForegroundColor Red
        # Redirected stdin has no interactive user and reaches EOF immediately.
        # Prompting for a retry would spin forever, so fail closed instead.
        if ([Console]::IsInputRedirected) { exit 1 }

        $null = Read-Host (Get-HelperText Wizard_Retry)
    }
} # <-- Закрывает While
# checksum:MD5=b40b42bb535df968e3d515fb2bb404ef