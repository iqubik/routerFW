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
if ($Lang -eq "RU") {
    $L.HeaderTitle    = "UNIVERSAL Profile Creator (v2.30 UX++)"
    $L.StructureLabel = "СТРУКТУРА ТИПОВОГО ИМЕНИ ПРОШИВКИ:"
    $L.PathLabel      = "ПУТЬ: "
    $L.PromptSelect   = "Выберите номер"
    $L.PromptBack     = "Назад"
    $L.PromptExit     = "Выход"
    $L.ErrInput       = "Ошибка: Некорректный ввод."
    $L.Step1_Title    = "Шаг 1: Выбор источника прошивки"
    $L.Step1_OW       = "OpenWrt (Официальная, стабильная)"
    $L.Step1_IW       = "ImmortalWrt (Больше пакетов, оптимизации)"
    $L.Step2_Title    = "Шаг 2: Выбор релиза"
    $L.Step2_Fetch    = "Получение списка..."
    $L.Step3_Title    = "Шаг 3: Выбор Target"
    $L.Step4_Title    = "Шаг 4: Выбор Subtarget"
    $L.Step5_Title    = "Шаг 5: Выбор модели устройства"
    $L.Step5_Err      = "Ошибка загрузки profiles.json."
    $L.Step6_Title    = "Шаг 6: Финализация"
    $L.Step6_ErrIB    = "ОШИБКА: ImageBuilder не найден!"
    $L.Step6_Mirror   = "Откуда скачать ImageBuilder? Меняется только сервер загрузки, не версия и не устройство:"
    $L.Step6_DefPkgs  = "Пакеты по умолчанию:"
    $L.Step6_AddPkgs  = "Дополнительные пакеты через пробел (Enter: добавить luci, Z: назад)"
    $L.Step6_FileName = "Имя файла без .conf (Enter: имя в скобках, Z: назад)"
    $L.Step6_Exists   = "[!] Профиль уже существует:"
    $L.Step6_Overwrite= "Заменить существующий профиль? y: заменить; Enter: сохранить старый и выбрать другое имя"
    $L.Step6_Saved    = "Конфиг успешно сохранен:"
    $L.FinalAction    = "Enter: создать ещё один профиль; 0: выйти"
} else {
    $L.HeaderTitle    = "UNIVERSAL Profile Creator (v2.28 UX+)"
    $L.StructureLabel = "TYPICAL FIRMWARE FILENAME STRUCTURE:"
    $L.PathLabel      = "PATH: "
    $L.PromptSelect   = "Select number"
    $L.PromptBack     = "Back"
    $L.PromptExit     = "Exit"
    $L.ErrInput       = "Error: Invalid input."
    $L.Step1_Title    = "Step 1: Firmware Source Selection"
    $L.Step1_OW       = "OpenWrt (Official, stable)"
    $L.Step1_IW       = "ImmortalWrt (More packages, optimized)"
    $L.Step2_Title    = "Step 2: Release Selection"
    $L.Step2_Fetch    = "Fetching list..."
    $L.Step3_Title    = "Step 3: Target Selection"
    $L.Step4_Title    = "Step 4: Subtarget Selection"
    $L.Step5_Title    = "Step 5: Device Model Selection"
    $L.Step5_Err      = "Error loading profiles.json."
    $L.Step6_Title    = "Step 6: Finalization"
    $L.Step6_ErrIB    = "ERROR: ImageBuilder not found!"
    $L.Step6_Mirror   = "Where should ImageBuilder be downloaded from? Only the download server changes, not the release or device:"
    $L.Step6_DefPkgs  = "Default packages:"
    $L.Step6_AddPkgs  = "Additional package names separated by spaces (Enter: add luci; Z: go back)"
    $L.Step6_FileName = "Profile filename without .conf (Enter: use the name in brackets; Z: go back)"
    $L.Step6_Exists   = "[!] Profile already exists:"
    $L.Step6_Overwrite= "Replace the existing profile? y: replace; Enter: keep it and choose a different name"
    $L.Step6_Saved    = "Config successfully saved:"
    $L.FinalAction    = "Enter: create another profile; 0: exit"
}

foreach ($key in @($L.Keys)) {
    $L[$key] = Get-HelperText "Wizard_$key" $L[$key]
}
if (-not $L.PathLabel.EndsWith(" ")) { $L.PathLabel += " " }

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

function Show-Header {
    <#
    .SYNOPSIS
        Отображает шапку и текущий статус выбора (хлебные крошки).
    .PARAMETER StepName
        Название текущего шага для заголовка.
    #>
    param([string]$StepName, [int]$StepNum)
    # Clear-Host throws "Invalid handle" when stdout is redirected (pipes, test runners).
    if (-not [Console]::IsOutputRedirected) { Clear-Host }
    Write-Host "==========================================================================" -ForegroundColor Cyan
    Write-Host "  $($L.HeaderTitle) [$Lang]" -ForegroundColor Cyan
    Write-Host "  $StepName" -ForegroundColor Yellow
    Write-Host "==========================================================================" -ForegroundColor Cyan
    
    # --- ВИЗУАЛИЗАЦИЯ ИМЕНИ ФАЙЛА ---
    Write-Host "  $($L.StructureLabel)" -ForegroundColor Gray
    Write-Host "  " -NoNewline
    # Функция-помощник для покраски сегментов
    
    function Out-Part {
        param($Value, $Default, $PartStep)
        $display = if ($Value) { $Value.ToLower() } else { $Default }
        if ($StepNum -eq $PartStep) { Write-Host "[$display]" -NoNewline -ForegroundColor Magenta }
        elseif ($Value) { Write-Host $display -NoNewline -ForegroundColor Green }
        else { Write-Host $display -NoNewline -ForegroundColor DarkGray }
    }

    # Собираем структуру: source-target-subtarget-model-suffix
    Out-Part $GlobalState.Source "source" 1; Write-Host "-" -NoNewline -ForegroundColor DarkGray
    Out-Part $GlobalState.Target "target" 3; Write-Host "-" -NoNewline -ForegroundColor DarkGray
    Out-Part $GlobalState.Subtarget "subtarget" 4; Write-Host "-" -NoNewline -ForegroundColor DarkGray
    Out-Part $GlobalState.ModelID "model" 5; Write-Host "-squashfs-sysupgrade.bin" -ForegroundColor DarkGray    

    # --- ХЛЕБНЫЕ КРОШКИ ---
    $crumbs = @()
    if ($GlobalState.Source)    { $crumbs += $GlobalState.Source }
    if ($GlobalState.Release)   { $crumbs += $GlobalState.Release }
    if ($GlobalState.Target)    { $crumbs += $GlobalState.Target }
    if ($GlobalState.Subtarget) { $crumbs += $GlobalState.Subtarget }
    if ($GlobalState.ModelName) { $crumbs += $GlobalState.ModelName }
    
    # 2. Выводим разноцветную строку
    if ($crumbs.Count -gt 0) {
        Write-Host "  $($L.PathLabel)" -NoNewline -ForegroundColor Gray
        for ($i = 0; $i -lt $crumbs.Count; $i++) {
            # Значение (Ярко-зеленый)
            Write-Host $crumbs[$i] -NoNewline -ForegroundColor Green
            # Разделитель (Только если это не последний элемент)
            if ($i -lt ($crumbs.Count - 1)) { Write-Host " > " -NoNewline -ForegroundColor DarkGray }
        }
        Write-Host ""
    }
    Write-Host "--------------------------------------------------------------------------" -ForegroundColor DarkGray
}

function Read-Selection {
    <#
    .SYNOPSIS
        Безопасное чтение ввода пользователя с валидацией и навигацией.
    .PARAMETER MaxCount
        Максимальное число в списке выбора.
    .PARAMETER AllowBack
        Разрешить ли ввод 'Z' для возврата назад.
    .OUTPUTS
        Число (индекс) или -1 (код возврата).
    #>
    param($MaxCount, $AllowBack = $true)
    do {
        $prompt = "`n$($L.PromptSelect) (1-$MaxCount)"
        if ($AllowBack) { $prompt += ", [Z] $($L.PromptBack)" }
        $prompt += ", [0] $($L.PromptExit): "
        $inputVal = Read-Host $prompt
        # Игнорируем пустой ввод
        if ([string]::IsNullOrWhiteSpace($inputVal)) { continue }
        $val = $inputVal.Trim()
        # Обработка выхода
        if ($val -eq '0') { exit }
        if ($AllowBack -and $val -eq 'z') { return -1 } 
        # Валидация числа
        if ($val -match '^\d+$') {
            $idx = [int]$val
            if ($idx -ge 1 -and $idx -le $MaxCount) { return $idx }
        }
        Write-Host "$($L.ErrInput)" -ForegroundColor Red
    } while ($true)
}

function Get-SourceDetails($Source) {
    switch ($Source) {
        "OpenWrt" { return @{ BaseUrl = "https://downloads.openwrt.org"; RepoUrl = "https://github.com/openwrt/openwrt.git" } }
        "ImmortalWrt" { return @{ BaseUrl = "https://downloads.immortalwrt.org"; RepoUrl = "https://github.com/immortalwrt/immortalwrt.git" } }
        default { throw (Get-HelperText Wizard_SourceUnsupported "Unsupported firmware source: $Source" @($Source)) }
    }
}

function Get-ProfilePackages($Data, [string]$ModelID) {
    if (-not $Data -or -not ($Data.default_packages -is [array]) -or -not $Data.profiles -or
        -not $Data.profiles.PSObject.Properties[$ModelID]) { throw (Get-HelperText Wizard_NoProfile "Invalid profiles.json or missing profile: $ModelID" @($ModelID)) }
    $profile = $Data.profiles.PSObject.Properties[$ModelID].Value
    $devicePackages = @($profile.device_packages | Where-Object { $_ -is [string] })
    if ($profile.device_packages -and $devicePackages.Count -ne @($profile.device_packages).Count) {
        throw (Get-HelperText Wizard_DevicePackages "Invalid device_packages for profile: $ModelID" @($ModelID))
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
    if ([string]::IsNullOrWhiteSpace($arch)) { throw (Get-HelperText Wizard_TargetUnsupported "Unsupported target architecture: $Target/$Subtarget" @($Target, $Subtarget)) }
    return $arch
}

function Get-ImageBuilderUrl([string]$Source, [string]$FinalUrl, [string]$Html, [string]$Mirror) {
    $match = [regex]::Match($Html, 'href="((openwrt|immortalwrt)-imagebuilder-[^"]+\.tar\.(xz|zst))"')
    if (-not $match.Success) { throw (Get-HelperText Wizard_NoImageBuilder "ImageBuilder archive is missing") }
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
        $Value.Trim().ToLower() -replace '[\s\-\.]+', '_' -replace '[^a-z0-9_]', ''
    }
    if ([string]::IsNullOrWhiteSpace($name) -or $name -eq '.' -or $name -eq '..') {
        throw (Get-HelperText Wizard_BadName "Profile name must contain at least one ASCII letter, digit, or underscore")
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
    if ((Test-Path -LiteralPath $Path) -and -not $AllowOverwrite) { throw (Get-HelperText Wizard_OverwriteUnauthorized "Profile already exists; overwrite was not authorized") }
    $parent = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $parent -PathType Container)) { throw (Get-HelperText Wizard_NoOutputDirectory "Profile output directory is missing") }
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
                Show-Header "$($L.Step1_Title)" 1
                Write-Host " 1. $($L.Step1_OW)"
                Write-Host " 2. $($L.Step1_IW)"
                $sel = Read-Selection -MaxCount 2 -AllowBack $false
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
                $GlobalState.Release = $null
                Show-Header "$($L.Step2_Title) ($($GlobalState.Source))" 2
                Write-Host "$($L.Step2_Fetch)"
                $url = "$($GlobalState.BaseUrl)/releases/"
                $html = (Invoke-WebRequest -Uri $url -UseBasicParsing).Content
                # Regex парсит ссылки вида "23.05.0/" или "snapshots/"
                $releases = @([regex]::Matches($html, 'href="(\d{2}\.\d{2}\.[^"/]+/|snapshots/)"') | 
                            ForEach-Object { $_.Groups[1].Value.TrimEnd('/') } | 
                            Select-Object -Unique | Sort-Object -Descending)
                for ($i=0; $i -lt $releases.Count; $i++) { Write-Host (" {0,2}. {1}" -f ($i+1), $releases[$i]) }
                $idx = Read-Selection -MaxCount $releases.Count
                if ($idx -eq -1) { $Step--; continue }
                $GlobalState.Release = $releases[($idx-1)]
                $GlobalState.LastStep = 2; $Step++
            }

            # ШАГ 3: ВЫБОР АРХИТЕКТУРЫ (TARGET)
            3 {
                $GlobalState.Target = $null
                Show-Header "$($L.Step3_Title)" 3
                $rel = $GlobalState.Release
                $baseUrl = $GlobalState.BaseUrl
                # Формируем URL в зависимости от того, релиз это или снапшот
                $targetUrl = if ($rel -eq "snapshots") { "$baseUrl/snapshots/targets/" } else { "$baseUrl/releases/$rel/targets/" }
                $html = (Invoke-WebRequest -Uri $targetUrl -UseBasicParsing).Content
                # Исключаем служебные папки (backups, kmodindex)
                $targets = @([regex]::Matches($html, 'href="([^"\./ ]+/)"') | 
                        ForEach-Object { $_.Groups[1].Value.TrimEnd('/') } | 
                        Where-Object { $_ -notin @('backups', 'kmodindex', 'parent') })
                for ($i=0; $i -lt $targets.Count; $i++) { Write-Host (" {0,2}. {1}" -f ($i+1), $targets[$i]) }
                $idx = Read-Selection -MaxCount $targets.Count
                if ($idx -eq -1) { $Step--; continue }
                $GlobalState.Target = $targets[($idx-1)]
                $GlobalState.LastStep = 3; $Step++
            }

            # ШАГ 4: ВЫБОР ПОД-АРХИТЕКТУРЫ (SUBTARGET)
            4 {
                $GlobalState.Subtarget = $null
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
                    Show-Header "$($L.Step4_Title)" 4
                    for ($i=0; $i -lt $subtargets.Count; $i++) { Write-Host (" {0,2}. {1}" -f ($i+1), $subtargets[$i]) }
                    $idx = Read-Selection -MaxCount $subtargets.Count
                    if ($idx -eq -1) { $Step--; continue }
                    $GlobalState.Subtarget = $subtargets[($idx-1)]
                    $GlobalState.LastStep = 4; $Step++
                }
            }

            # ШАГ 5: ВЫБОР МОДЕЛИ И АНАЛИЗ ПАКЕТОВ
            5 {
                $GlobalState.ModelID = $null; $GlobalState.ModelName = $null
                Show-Header "$($L.Step5_Title)" 5
                $finalUrl = "$($GlobalState.CurrentTargetUrl)$($GlobalState.Subtarget)/"
                $GlobalState.FinalUrl = $finalUrl
                try {
                    $data = Invoke-RestMethod -Uri "$($finalUrl)profiles.json"
                } catch {
                    Write-Host "$($L.Step5_Err)" -ForegroundColor Red; Start-Sleep 2; $Step--; continue
                }
                # Получаем список ID профилей и их названий
                $profileIds = @($data.profiles.PSObject.Properties.Name | Sort-Object)
                $profileList = @()
                for ($i=0; $i -lt $profileIds.Count; $i++) {
                    $id = $profileIds[$i]
                    $pObj = $data.profiles.$id
                    # Prioritize 'titles' array, fallback to 'title' string, fallback to ID
                    $title = if ($pObj.titles) { $pObj.titles[0].title } else { $pObj.title }
                    if (-not $title) { $title = $id }

                    Write-Host (" {0,3}. {1} ({2})" -f ($i+1), $title, $id)
                    $profileList += [PSCustomObject]@{ ID = $id; Title = $title }
                }
                $idx = Read-Selection -MaxCount $profileList.Count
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
                Show-Header "$($L.Step6_Title)" 6
                
                # 1. Поиск ImageBuilder
                $folderHtml = (Invoke-WebRequest -Uri $GlobalState.FinalUrl -UseBasicParsing).Content
                if ($folderHtml -match 'href="((openwrt|immortalwrt)-imagebuilder-[^"]+\.tar\.(xz|zst))"') {
                    $mirror = "official"
                    if ($GlobalState.Source -eq "ImmortalWrt") {
                        Write-Host "$($L.Step6_Mirror)`n 1. PKU (mirrors.pku.edu.cn)`n 2. SJTU (mirrors.sjtug.sjtu.edu.cn)`n 3. $(Get-HelperText Wizard_Official Official)`n 4. KyaruCloud (CDN)" -ForegroundColor Yellow
                        $mirrorPrompt = if ($Lang -eq 'RU') { "Выберите 1–4 (Enter: 1, PKU)" } else { "Choose 1–4 (Enter: 1, PKU)" }
                        $mirrorSel = Read-Host "`n$(Get-HelperText Wizard_MirrorChoice $mirrorPrompt)"
                        $mirror = switch ($mirrorSel) { '2' { 'sjtu' } '3' { 'official' } '4' { 'kyaru' } default { 'pku' } }
                    }
                    $GlobalState.IBUrl = Get-ImageBuilderUrl $GlobalState.Source $GlobalState.FinalUrl $folderHtml $mirror
                } else {
                    Write-Host "$($L.Step6_ErrIB)" -ForegroundColor Red
                    $ibContinue = if ($Lang -eq 'RU') { "Нажмите Enter, чтобы вернуться к выбору устройства" } else { "Press Enter to return to device selection" }
                    $null = Read-Host (Get-HelperText Wizard_ReturnDevice $ibContinue)
                    $Step--; continue
                }

                # 2. Обработка пакетов (Объединяем всё в один COMMON_LIST как в образце)
                Write-Host "$($L.Step6_DefPkgs)`n$($GlobalState.DefPkgs)`n" -ForegroundColor Gray
                $inputPkgs = Read-Host "$($L.Step6_AddPkgs)"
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
                do {
                    # Навигация
                    Write-Host "`n$($L.Step6_FileName) [$defaultName]: " -NoNewline -ForegroundColor Gray
                    $inputName = Read-Host
                    # continue MainLoop выбрасывает нас из do-while и из switch сразу к началу :MainLoop
                    if ($inputName.ToLower() -eq 'z') { $GlobalState.LastStep = 6; $Step--; continue MainLoop }
                    # Логика выбора и нормализации
                        # Форматирование: только мелкие буквы, цифры и подчеркивания
                    
                    $profileName = Normalize-ProfileName $inputName $defaultName

                    # Проверка на существование
                    $candidatePath = Join-Path $ProfilesDir "$profileName.conf"
                    if (Test-Path $candidatePath) {
                        Write-Host " $($L.Step6_Exists) $candidatePath" -ForegroundColor Yellow
                        $ovr = Read-Host " $($L.Step6_Overwrite)"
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
                Write-Host "`n[OK] $($L.Step6_Saved) $confPath" -ForegroundColor Green
                
                Write-Host "`n$($L.FinalAction)"
                if ((Read-Host).Trim() -eq '0') { exit }
                $Step = 1
            } # <-- Закрывает Шаг 6
        } # <-- Закрывает Switch
    } catch {
        Write-Host "`n$(Get-HelperText Wizard_Fatal "FATAL ERROR: $($_.Exception.Message)" @($_.Exception.Message))" -ForegroundColor Red
        # Redirected stdin has no interactive user and reaches EOF immediately.
        # Prompting for a retry would spin forever, so fail closed instead.
        if ([Console]::IsInputRedirected) { exit 1 }
        $retryPrompt = if ($Lang -eq 'RU') { "Нажмите Enter, чтобы повторить текущий шаг" } else { "Press Enter to retry the current step" }
        $null = Read-Host (Get-HelperText Wizard_Retry $retryPrompt)
    }
} # <-- Закрывает While
# checksum:MD5=0d081368265b22dc13a72ae3ef981044