# file : system/apk_scanner.ps1
# Скрипт сканирования и валидации APK-пакетов в custom_packages

param (
    [Parameter(Mandatory = $false)]
    [string]$ProfileID = "",
    [Parameter(Mandatory = $false)]
    [string]$TargetArch = "",
    [Parameter(Mandatory = $false)]
    [string]$Lang = ""
)

$ScriptVersion = "1.0"

function Test-ContainerRuntime {
    param([Parameter(Mandatory=$true)][string]$Command)

    if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) {
        return $false
    }

    & $Command info *> $null
    return ($LASTEXITCODE -eq 0)
}

function Resolve-ContainerRuntime {
    $requested = if ($env:ROUTERFW_CONTAINER_RUNTIME) { $env:ROUTERFW_CONTAINER_RUNTIME } else { "auto" }

    switch -Regex ($requested.ToLowerInvariant()) {
        "^(|auto)$" { $candidates = @("docker", "podman", "docker.exe", "podman.exe"); break }
        "^podman$" { $candidates = @("podman", "podman.exe"); break }
        "^docker$" { $candidates = @("docker", "docker.exe"); break }
        default { $candidates = @($requested); break }
    }

    foreach ($candidate in $candidates) {
        if (Test-ContainerRuntime -Command $candidate) {
            return $candidate
        }
    }

    return $null
}

$ContainerRuntime = $null
$IsPodmanRuntime = $false

# --- ЯЗЫК (передаётся от билдера) ---
. (Join-Path $PSScriptRoot 'lang/helper.ps1')
if (-not $Lang) { $Lang = $env:SYS_LANG }
Initialize-HelperMessages $Lang
$IsRU = ($Lang -eq "RU")

if ($IsRU) {
    $T_SCAN_TITLE  = "APK СКАНЕР"
    $T_SCANNING    = "Сканирую APK в..."
    $T_NO_FILES    = "APK-файлы не найдены."
    $T_PARSE_FAIL  = "Ошибка чтения метаданных"
    $T_ARCH_UNIV   = "Универсальная"
    $T_ARCH_MATCH  = "Совпадение"
    $T_ARCH_WARN   = "⚠ НЕСОВПАДЕНИЕ АРХИТЕКТУРЫ"
    $T_ARCH_DETAIL = "Пакет имеет архитектуру, отличную от профиля"
    $T_NAME_OK     = "Имя соответствует"
    $T_NAME_WARN   = "⚠ НЕСООТВЕТСТВИЕ ИМЕНИ"
    $T_NAME_FILE   = "  Имя файла   :"
    $T_NAME_INT    = "  Внутреннее  :"
    $T_RENAME_PMT  = "  Переименовать @1@ в @2@? Изменится только имя файла, содержимое и архитектура не изменятся. Enter: переименовать; N: пропустить"
    $T_RENAMED     = "  ✓ Переименован в"
    $T_SKIPPED     = "  Пропущено"
    $T_DONE        = "ГОТОВО: проверено {0}, переименовано {1}, предупреждений {2}"
    $T_NOT_FOUND   = "не найдена"
    $T_RENAME_FAIL = "Не удалось переименовать"
} else {
    $T_SCAN_TITLE  = "APK SCANNER"
    $T_SCANNING    = "Scanning APKs in..."
    $T_NO_FILES    = "No APK files found."
    $T_PARSE_FAIL  = "Metadata parse failed"
    $T_ARCH_UNIV   = "Universal"
    $T_ARCH_MATCH  = "Match"
    $T_ARCH_WARN   = "⚠ ARCHITECTURE MISMATCH"
    $T_ARCH_DETAIL = "Package architecture differs from profile target"
    $T_NAME_OK     = "Name matches"
    $T_NAME_WARN   = "⚠ NAME MISMATCH"
    $T_NAME_FILE   = "  Filename   :"
    $T_NAME_INT    = "  Internal   :"
    $T_RENAME_PMT  = "  Rename @1@ to @2@? Only the filename changes; package bytes and architecture stay the same. Enter: rename; N: skip"
    $T_RENAMED     = "  ✓ Renamed to"
    $T_SKIPPED     = "  Skipped"
    $T_DONE        = "DONE: {0} scanned, {1} renamed, {2} warnings"
    $T_NOT_FOUND   = "not found"
    $T_RENAME_FAIL = "Failed to rename"
}

$T_SCAN_TITLE = Get-HelperText Scan_Title $T_SCAN_TITLE
$T_SCANNING = Get-HelperText Scan_Scanning $T_SCANNING
$T_NO_FILES = Get-HelperText Scan_NoFiles $T_NO_FILES
$T_PARSE_FAIL = Get-HelperText Scan_ParseFail $T_PARSE_FAIL
$T_ARCH_UNIV = Get-HelperText Scan_Universal $T_ARCH_UNIV
$T_ARCH_MATCH = Get-HelperText Scan_Match $T_ARCH_MATCH
$T_ARCH_WARN = Get-HelperText Scan_ArchWarn $T_ARCH_WARN
$T_ARCH_DETAIL = Get-HelperText Scan_ArchDetail $T_ARCH_DETAIL
$T_NAME_OK = Get-HelperText Scan_NameOk $T_NAME_OK
$T_NAME_WARN = Get-HelperText Scan_NameWarn $T_NAME_WARN
$T_NAME_FILE = Get-HelperText Scan_NameFile $T_NAME_FILE
$T_NAME_INT = Get-HelperText Scan_NameInternal $T_NAME_INT
$T_RENAMED = Get-HelperText Scan_Renamed $T_RENAMED
$T_SKIPPED = Get-HelperText Scan_Skipped $T_SKIPPED
$T_DONE = Get-HelperText Scan_DonePs $T_DONE
$T_NOT_FOUND = Get-HelperText Scan_NotFound $T_NOT_FOUND
$T_RENAME_FAIL = Get-HelperText Scan_RenameFail $T_RENAME_FAIL

# --- ПУТИ ---
if ($ProfileID -ne "") {
    $apkDir = "custom_packages\$ProfileID"
} else {
    $apkDir = "custom_packages"
}

# --- ЗАГОЛОВОК ---
Write-Host "`n==========================================================" -ForegroundColor Cyan
Write-Host "  $T_SCAN_TITLE v$ScriptVersion" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
$profDisp = if ($ProfileID) { $ProfileID } else { "GLOBAL" }
Write-Host "[$(Get-HelperText Helper_Target TARGET)]  " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Scan_Profile 'Profile:') " -NoNewline -ForegroundColor Gray
Write-Host "$profDisp" -ForegroundColor White
Write-Host "          " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Scan_Architecture 'Arch   :') " -NoNewline -ForegroundColor Gray
Write-Host "$(if ($TargetArch) { $TargetArch } else { $T_NOT_FOUND })" -ForegroundColor White
Write-Host "[$(Get-HelperText Helper_Paths PATHS)]   " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Scan_Source 'Source :') " -NoNewline -ForegroundColor Gray
Write-Host "$apkDir" -ForegroundColor Gray
Write-Host "==========================================================" -ForegroundColor Cyan

# --- ПРОВЕРКА ---
if (-not (Test-Path $apkDir)) {
    Write-Host "[!] $(Get-HelperText Scan_MissingPath "$apkDir $T_NOT_FOUND." @($apkDir))" -ForegroundColor Yellow
    exit 0
}

$apkFiles = Get-ChildItem -Path $apkDir -File | Where-Object { $_.Extension -eq ".apk" }
if ($apkFiles.Count -eq 0) {
    Write-Host "[+] $T_NO_FILES" -ForegroundColor Green
    exit 0
}

$ContainerRuntime = Resolve-ContainerRuntime
if (-not $ContainerRuntime) {
    Write-Host "[ERROR] $(Get-HelperText Scan_Runtime "Docker/Podman runtime is not available.")" -ForegroundColor Red
    exit 1
}
$ContainerRuntimeName = Split-Path -Leaf $ContainerRuntime
$IsPodmanRuntime = ($ContainerRuntimeName -match '^podman(\.exe)?$')

Write-Host "[*] $T_SCANNING $apkDir ($(Get-HelperText Scan_Files "$($apkFiles.Count) files" @($apkFiles.Count)))" -ForegroundColor Cyan
Write-Host ""

$scanned  = 0
$renamed  = 0
$warnings = 0

foreach ($apk in $apkFiles) {
    $apkName = $apk.Name
    $apkPath = $apk.FullName
    Write-Host "[$scanned] $apkName" -ForegroundColor Cyan

    # --- 1. Runtime adbdump ---
    try {
        $mountArg = if ($IsPodmanRuntime) { "$($apk.DirectoryName):/data:ro,z" } else { "$($apk.DirectoryName):/data:ro" }
        $adbdumpOutput = & $ContainerRuntime run --rm -v $mountArg alpine:latest apk adbdump "/data/$apkName"
        $adbdumpString = $adbdumpOutput -join "`n"

        if (-not $adbdumpString) { throw "No output" }

        # Парсинг
        $pkgName    = ""
        $pkgVersion = ""
        $pkgArch    = ""

        foreach ($line in ($adbdumpString -split '\r?\n')) {
            if ($line -match "^  name:\s*(.*)$")    { $pkgName    = $matches[1].Trim(); continue }
            if ($line -match "^  version:\s*(.*)$") { $pkgVersion = $matches[1].Trim(); continue }
            if ($line -match "^  arch:\s*(.*)$")    { $pkgArch    = $matches[1].Trim(); continue }
        }

        if (-not $pkgName -or -not $pkgVersion) {
            throw "Empty name/version"
        }

    } catch {
        Write-Host "    [ERR] $T_PARSE_FAIL : $apkName" -ForegroundColor Red
        $warnings++
        Write-Host ""
        $scanned++
        continue
    }

    # --- 2. Проверка имени файла ---
    $fileBase = $apk.BaseName
    $expectedName = ""
    $expectedVer  = ""

    # Пытаемся распарсить {name}-{version}
    if ($fileBase -match "^(.*)-([0-9].*)$") {
        $expectedName = $matches[1].Trim()
        $expectedVer  = $matches[2].Trim()
    } else {
        $expectedName = $fileBase.Trim()
        $expectedVer  = ""
    }

    $nameMismatch = $false
    if ($expectedName -ne $pkgName) { $nameMismatch = $true }
    if ($expectedVer -and $expectedVer -ne $pkgVersion) { $nameMismatch = $true }

    if ($nameMismatch) {
        Write-Host "    --- $T_NAME_WARN ---" -ForegroundColor Yellow
        Write-Host "$T_NAME_FILE $apkName"
        Write-Host "$T_NAME_INT ${pkgName}-${pkgVersion}"

        $correctName = "${pkgName}-${pkgVersion}.apk"
        $correctPath = Join-Path $apk.DirectoryName $correctName

        if ($correctName -ne $apkName) {
            $choice = Read-Host (Get-HelperText Scan_RenamePrompt $T_RENAME_PMT @($apkName, $correctName) -TemplateFallback)
            if ($choice -eq "N" -or $choice -eq "n") {
                Write-Host "    $T_SKIPPED" -ForegroundColor Gray
                $warnings++
            } else {
                try {
                    Rename-Item -Path $apkPath -NewName $correctName -ErrorAction Stop
                    Write-Host "    $T_RENAMED $correctName" -ForegroundColor Green
                    $renamed++
                } catch {
                    Write-Host "    [ERR] $T_RENAME_FAIL : $apkName" -ForegroundColor Red
                    $warnings++
                }
            }
        }
    } else {
        Write-Host "    [OK] $T_NAME_OK" -ForegroundColor Green
    }

    # --- 3. Проверка архитектуры ---
    if ($pkgArch -eq "all" -or $pkgArch -eq "noarch") {
        Write-Host "    [OK] $T_ARCH_UNIV ($pkgArch)" -ForegroundColor Green
    } elseif ($TargetArch -ne "") {
        if ($pkgArch -eq $TargetArch) {
            Write-Host "    [OK] $T_ARCH_MATCH ($pkgArch)" -ForegroundColor Green
        } else {
            Write-Host "    [WARN] $T_ARCH_WARN" -ForegroundColor Yellow
            Write-Host "    [WARN] $T_ARCH_DETAIL : $pkgArch vs $TargetArch" -ForegroundColor Yellow
            $warnings++
        }
    } else {
        Write-Host "    [INFO] $pkgArch ($(Get-HelperText Scan_Unchecked "unchecked"))" -ForegroundColor Gray
    }

    Write-Host ""
    $scanned++
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ($T_DONE -f $scanned, $renamed, $warnings) -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# Пауза
if (-not [Console]::IsInputRedirected) {
    $closePrompt = if ($IsRU) { "Нажмите Enter, чтобы закрыть сканер." } else { "Press Enter to close the scanner." }
    $null = Read-Host "`n $(Get-HelperText Scan_Enter $closePrompt)"
}

if ($warnings -gt 0) {
    exit 1
}
exit 0
# checksum:MD5=ae9b5db7da9849e6a0ec57b2ec35be00