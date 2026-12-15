# file : system/apk_scanner.ps1
# Скрипт сканирования и валидации APK-пакетов в custom_packages

param (
    [Parameter(Mandatory = $false)]
    [string]$ProfileID = "",
    [Parameter(Mandatory = $false)]
    [string]$TargetArch = "",
    [Parameter(Mandatory = $false)]
    [string]$Lang = "",
    [switch]$CheckOnly
)

$ScriptVersion = "1.0"
if ($CheckOnly -and $TargetArch -eq "unknown") { $TargetArch = "" }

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

    if ($CheckOnly) {
        # The builder has already selected the runtime. Never probe a different backend.
        if ($requested -eq "auto") { return $null }
        $runtime = Get-Command -Name $requested -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($runtime) { return $runtime.Path }
        return $null
    }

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
$T_SCAN_TITLE = Get-HelperText Scan_Title
$T_SCANNING = Get-HelperText Scan_Scanning
$T_NO_FILES = Get-HelperText Scan_NoFiles
$T_PARSE_FAIL = Get-HelperText Scan_ParseFail
$T_ARCH_UNIV = Get-HelperText Scan_Universal
$T_ARCH_MATCH = Get-HelperText Scan_Match
$T_ARCH_WARN = Get-HelperText Scan_ArchWarn
$T_ARCH_DETAIL = Get-HelperText Scan_ArchDetail
$T_NAME_OK = Get-HelperText Scan_NameOk
$T_NAME_WARN = Get-HelperText Scan_NameWarn
$T_NAME_FILE = Get-HelperText Scan_NameFile
$T_NAME_INT = Get-HelperText Scan_NameInternal
$T_RENAMED = Get-HelperText Scan_Renamed
$T_SKIPPED = Get-HelperText Scan_Skipped
$T_DONE = Get-HelperText Scan_DonePs
$T_RENAME_FAIL = Get-HelperText Scan_RenameFail

# --- ПУТИ ---
if ($ProfileID -ne "") {
    $apkDir = "custom_packages\$ProfileID"
} else {
    $apkDir = "custom_packages"
}

# --- ЗАГОЛОВОК ---
if (-not $env:ROUTERFW_PACKAGE_STATS) {
    Show-RouterFwFrame "$T_SCAN_TITLE v$ScriptVersion" $Lang
    $profDisp = if ($ProfileID) { $ProfileID } else { Get-HelperText Helper_Global }
    $archDisplay = if ($TargetArch) { $TargetArch } else { Get-HelperText Scan_Undefined }
    $archTone = if ($TargetArch) { 'Green' } else { 'Yellow' }
    Show-RouterFwField (Get-HelperText Scan_Profile) $profDisp
    Show-RouterFwField (Get-HelperText Scan_Architecture) $archDisplay $archTone
    Show-RouterFwField (Get-HelperText Scan_Source) $apkDir
    Show-RouterFwRule
}

# --- ПРОВЕРКА ---
$found = 0
$scanned = 0
$renamed = 0
$warnings = 0
$apkFiles = @()
$pendingReason = ''
try {
if (-not (Test-Path -LiteralPath $apkDir -PathType Container)) {
    if (-not $env:ROUTERFW_PACKAGE_STATS) { Write-Host "[!] $(Get-HelperText Scan_MissingPath @($apkDir))" -ForegroundColor Yellow }
    exit 0
}

try {
    $apkFiles = @(Get-ChildItem -LiteralPath $apkDir -File -ErrorAction Stop | Where-Object { $_.Extension -eq ".apk" })
} catch {
    if ($CheckOnly) {
        Write-Host "[ERR] $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }
    throw
}
$found = $apkFiles.Count
if ($found -eq 0) {
    if (-not $env:ROUTERFW_PACKAGE_STATS) { Write-Host "[+] $T_NO_FILES" -ForegroundColor Green }
    exit 0
}

if ($env:ROUTERFW_PACKAGE_STATS) {
    Write-Host ""
    Show-RouterFwField (Get-HelperText Scan_Profile) $ProfileID
}

$ContainerRuntime = Resolve-ContainerRuntime
if (-not $ContainerRuntime) {
    $pendingReason = Get-HelperText Scan_Runtime
    Write-Host "[ERROR] $pendingReason" -ForegroundColor Red
    exit 1
}
$ContainerRuntimeName = Split-Path -Leaf $ContainerRuntime
$IsPodmanRuntime = ($ContainerRuntimeName -match '^podman(\.exe)?$')

Write-Host "[*] $T_SCANNING $apkDir ($(Get-HelperText Scan_Files @($apkFiles.Count)))" -ForegroundColor Cyan
Write-Host ""

foreach ($apk in $apkFiles) {
    $apkName = $apk.Name
    $apkPath = $apk.FullName
    $scanReasons = @()
    Write-Host "[$scanned] $apkName" -ForegroundColor Cyan

    # --- 1. Runtime adbdump ---
    try {
        $mountArg = if ($IsPodmanRuntime) { "$($apk.DirectoryName):/data:ro,z" } else { "$($apk.DirectoryName):/data:ro" }
        # Локальный adbdump не требует сети и ввода с терминала. Даже полный
        # вывод не считаем достоверным, если контейнер вернул ошибку.
        $adbdumpOutput = & $ContainerRuntime run --rm --network none -v $mountArg alpine:latest apk adbdump "/data/$apkName"
        if ($LASTEXITCODE -ne 0) { throw "exit=$LASTEXITCODE" }
        $adbdumpString = $adbdumpOutput -join "`n"

        if (-not $adbdumpString) { throw (Get-HelperText Scan_NoMetadataOutput) }

        # Парсинг
        $pkgName    = ""
        $pkgVersion = ""
        $pkgArch    = ""

        foreach ($line in ($adbdumpString -split '\r?\n')) {
            if ($line -match "^  name:\s*(.*)$")    { $pkgName    = $matches[1].Trim(); continue }
            if ($line -match "^  version:\s*(.*)$") { $pkgVersion = $matches[1].Trim(); continue }
            if ($line -match "^  arch:\s*(.*)$")    { $pkgArch    = $matches[1].Trim(); continue }
        }

        if ($CheckOnly -and (-not $pkgName -or -not $pkgVersion -or -not $pkgArch)) {
            throw (Get-HelperText Scan_IncompleteMetadata)
        }
        if (-not $pkgName -or -not $pkgVersion) {
            throw (Get-HelperText Scan_Empty)
        }

    } catch {
        Write-Host "    [ERR] $T_PARSE_FAIL : $apkName" -ForegroundColor Red
        if ($CheckOnly) { Write-Host "    $($_.Exception.Message)" -ForegroundColor Red }
        Write-RouterFwPackageResult Result_Error $apkName $_.Exception.Message
        $warnings++
        Write-Host ""
        $scanned++
        continue
    }

    # --- 2. Проверка имени файла ---
    # Имя и версия могут содержать дефисы. Составляем имя из метаданных,
    # не угадывая границу между ними ни в меню, ни в пакетной проверке.
    $correctName = "${pkgName}-${pkgVersion}.apk"
    if ($correctName -cne $apkName) {
        Write-Host "    --- $T_NAME_WARN ---" -ForegroundColor Yellow
        Write-Host "$T_NAME_FILE $apkName"
        Write-Host "$T_NAME_INT ${pkgName}-${pkgVersion}"

        if ($CheckOnly) {
            Write-Host "    $(Get-HelperText Scan_NeedsManual)" -ForegroundColor Yellow
            $scanReasons += "${T_NAME_WARN}: $correctName"
            $warnings++
        } else {
            # На NTFS Test-Path находит и сам исходный файл при смене регистра.
            # Если существует отдельный файл с точным именем, замена запрещена.
            $correctPath = Join-Path $apk.DirectoryName $correctName
            $choice = Read-Host (Get-HelperText Scan_RenamePrompt @($apkName, $correctName))
            if ($null -eq $choice -or ($choice -ne "" -and $choice -ne "y")) {
                Write-Host "    $T_SKIPPED" -ForegroundColor Gray
                $warnings++
            } elseif ((Test-Path -LiteralPath $correctPath) -and
                      ($correctName -ne $apkName -or
                       [IO.Directory]::EnumerateFileSystemEntries($apk.DirectoryName) -ccontains $correctPath)) {
                Write-Host "    [ERR] $(Get-HelperText Scan_RenameOccupied @($correctName))" -ForegroundColor Red
                $warnings++
            } else {
                try {
                    Rename-Item -LiteralPath $apkPath -NewName $correctName -ErrorAction Stop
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
        if (($CheckOnly -and $pkgArch -ceq $TargetArch) -or (-not $CheckOnly -and $pkgArch -eq $TargetArch)) {
            Write-Host "    [OK] $T_ARCH_MATCH ($pkgArch)" -ForegroundColor Green
        } else {
            Write-Host "    [WARN] $T_ARCH_WARN" -ForegroundColor Yellow
            Write-Host "    [WARN] $(Get-HelperText Scan_ArchComparison @($T_ARCH_DETAIL, $pkgArch, $TargetArch))" -ForegroundColor Yellow
            $scanReasons += "$T_ARCH_WARN ($pkgArch → $TargetArch)"
            $warnings++
        }
    } elseif ($CheckOnly) {
        $missingArch = Get-HelperText Scan_MissingTargetArch
        Write-Host "    [WARN] $missingArch ($pkgArch)" -ForegroundColor Yellow
        $scanReasons += $missingArch
        $warnings++
    } else {
        Write-Host "    [INFO] $pkgArch ($(Get-HelperText Scan_Unchecked))" -ForegroundColor Gray
    }

    if ($scanReasons.Count -gt 0) {
        Write-RouterFwPackageResult Result_Warning $apkName ($scanReasons -join '; ')
    } else {
        Write-RouterFwPackageResult Result_Checked $apkName
    }
    Write-Host ""
    $scanned++
}

Show-RouterFwRule
Write-Host ($T_DONE -f $scanned, $renamed, $warnings) -ForegroundColor Cyan
Show-RouterFwRule

# В пункте S паузу делает меню, даже если сканер завершится досрочно.
if (-not $CheckOnly -and $env:ROUTERFW_APK_MENU_WAITS -ne '1' -and -not [Console]::IsInputRedirected) {

    $null = Read-Host "`n $(Get-HelperText Scan_Enter)"
}

if ($warnings -gt 0) {
    exit 1
}
exit 0
} finally {
    if ($env:ROUTERFW_PACKAGE_STATS) {
        if (-not $pendingReason) { $pendingReason = Get-HelperText Result_Interrupted }
        for ($i = $scanned; $i -lt $found; $i++) {
            Write-RouterFwPackageResult Result_Pending $apkFiles[$i].Name $pendingReason
        }
    }
    Write-RouterFwPackageStats $found $scanned 0 $warnings
}
# checksum:MD5=820a4cc68c9aaa5e998ea25801b9465e