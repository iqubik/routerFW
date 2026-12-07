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
Write-Host "`n==========================================================" -ForegroundColor Cyan
Write-Host "  $T_SCAN_TITLE v$ScriptVersion" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
$profDisp = if ($ProfileID) { $ProfileID } else { (Get-HelperText Helper_Global) }
Write-Host "[$(Get-HelperText Helper_Target)]  " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Scan_Profile) " -NoNewline -ForegroundColor Gray
Write-Host "$profDisp" -ForegroundColor White
Write-Host "          " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Scan_Architecture) " -NoNewline -ForegroundColor Gray
Write-Host "$(if ($TargetArch) { $TargetArch } else { Get-HelperText Scan_Undefined })" -ForegroundColor White
Write-Host "[$(Get-HelperText Helper_Paths)]   " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Scan_Source) " -NoNewline -ForegroundColor Gray
Write-Host "$apkDir" -ForegroundColor Gray
Write-Host "==========================================================" -ForegroundColor Cyan

# --- ПРОВЕРКА ---
if (-not (Test-Path -LiteralPath $apkDir -PathType Container)) {
    Write-Host "[!] $(Get-HelperText Scan_MissingPath @($apkDir))" -ForegroundColor Yellow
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
if ($apkFiles.Count -eq 0) {
    Write-Host "[+] $T_NO_FILES" -ForegroundColor Green
    exit 0
}

$ContainerRuntime = Resolve-ContainerRuntime
if (-not $ContainerRuntime) {
    Write-Host "[ERROR] $(Get-HelperText Scan_Runtime)" -ForegroundColor Red
    exit 1
}
$ContainerRuntimeName = Split-Path -Leaf $ContainerRuntime
$IsPodmanRuntime = ($ContainerRuntimeName -match '^podman(\.exe)?$')

Write-Host "[*] $T_SCANNING $apkDir ($(Get-HelperText Scan_Files @($apkFiles.Count)))" -ForegroundColor Cyan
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
        if ($CheckOnly) {
            # No -i or -t: container has no terminal input. Keep runtime stderr visible.
            $adbdumpOutput = & $ContainerRuntime run --rm --network none -v $mountArg alpine:latest apk adbdump "/data/$apkName"
            if ($LASTEXITCODE -ne 0) { throw "exit=$LASTEXITCODE" }
        } else {
            $adbdumpOutput = & $ContainerRuntime run --rm -v $mountArg alpine:latest apk adbdump "/data/$apkName"
        }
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

    $correctName = "${pkgName}-${pkgVersion}.apk"
    if ($CheckOnly) {
        $nameMismatch = $correctName -cne $apkName
    }

    if ($nameMismatch) {
        Write-Host "    --- $T_NAME_WARN ---" -ForegroundColor Yellow
        Write-Host "$T_NAME_FILE $apkName"
        Write-Host "$T_NAME_INT ${pkgName}-${pkgVersion}"

        if ($CheckOnly) {
            Write-Host "    $(Get-HelperText Scan_NeedsManual)" -ForegroundColor Yellow
            $warnings++
        } elseif ($correctName -ne $apkName) {
            $correctPath = Join-Path $apk.DirectoryName $correctName
            $choice = Read-Host (Get-HelperText Scan_RenamePrompt @($apkName, $correctName))
            if ($null -eq $choice -or ($choice -ne "" -and $choice -ne "y")) {
                Write-Host "    $T_SKIPPED" -ForegroundColor Gray
                $warnings++
            } elseif (Test-Path -LiteralPath $correctPath) {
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
            $warnings++
        }
    } elseif ($CheckOnly) {
        Write-Host "    [WARN] $(Get-HelperText Scan_MissingTargetArch) ($pkgArch)" -ForegroundColor Yellow
        $warnings++
    } else {
        Write-Host "    [INFO] $pkgArch ($(Get-HelperText Scan_Unchecked))" -ForegroundColor Gray
    }

    Write-Host ""
    $scanned++
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ($T_DONE -f $scanned, $renamed, $warnings) -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# Пауза
if (-not $CheckOnly -and -not [Console]::IsInputRedirected) {

    $null = Read-Host "`n $(Get-HelperText Scan_Enter)"
}

if ($warnings -gt 0) {
    exit 1
}
exit 0
# checksum:MD5=dce201608c096a41c750b933394fbb45