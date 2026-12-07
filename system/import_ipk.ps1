# file : system/import_ipk.ps1
# Скрипт импорта IPK/APK (APK support)

param (
    [Parameter(Mandatory=$false)]
    [string]$ProfileID = "",
    [Parameter(Mandatory=$false)]
    [string]$TargetArch = ""  # Подхватывается из батника (SRC_ARCH)
)

$ScriptVersion = "3.0"
. (Join-Path $PSScriptRoot 'lang/helper.ps1')
Initialize-HelperMessages $env:SYS_LANG
if ($env:SYS_LANG -eq 'RU') {
    $compatibilityPrompt = "Целевая архитектура в профиле не задана: совместимость пакета проверить нельзя. Y: импортировать без проверки; N или Enter: пропустить"
    $overwritePrompt = "Y: перезаписать этот пакет; N или Enter: пропустить; A: перезаписать этот и все следующие конфликты в этом запуске"
} else {
    $compatibilityPrompt = "The profile has no target architecture, so package compatibility cannot be checked. Y: import without checking; N or Enter: skip"
    $overwritePrompt = "Y: overwrite this package; N or Enter: skip; A: overwrite this and all later conflicts in this run"
}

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

# --- ИНИЦИАЛИЗАЦИЯ ПУТЕЙ ---
if ($ProfileID -ne "") {
    $ipkDir = "custom_packages\$ProfileID"
    $outDir = "src_packages\$ProfileID"
} else {
    $ipkDir = "custom_packages"
    $outDir = "src_packages"
}

$tempDir = "system\.ipk_temp"
$overwriteAll = $false
$importedCount = 0

Write-Host "`n==========================================================" -ForegroundColor Cyan
Write-Host "  $(Get-HelperText Imp_Title "IPK IMPORT WIZARD v$ScriptVersion [$TargetArch][Source Mode]" @($ScriptVersion, $TargetArch))" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "[$(Get-HelperText Helper_Context CONTEXT)] " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Imp_Profile 'Profile:') " -NoNewline -ForegroundColor Gray
$ProfileDisplay = if ($ProfileID) { $ProfileID } else { "GLOBAL" }
Write-Host "$ProfileDisplay" -ForegroundColor White

Write-Host " [$(Get-HelperText Helper_Target TARGET)]  " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Imp_Architecture 'Arch   :') " -NoNewline -ForegroundColor Gray
if ($TargetArch) { 
    Write-Host "$TargetArch" -ForegroundColor Green 
} else { 
    Write-Host "$(Get-HelperText Imp_Undefined "NOT DEFINED (Validation Disabled)")" -ForegroundColor Red
}

Write-Host " [$(Get-HelperText Helper_Paths PATHS)]   " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Imp_Source 'Source :') " -NoNewline -ForegroundColor Gray
Write-Host "$ipkDir" -ForegroundColor Gray
Write-Host "           $(Get-HelperText Imp_Output 'Output :') " -NoNewline -ForegroundColor Gray
Write-Host "$outDir" -ForegroundColor Gray
Write-Host "           $(Get-HelperText Imp_Temp 'Temp   :') " -NoNewline -ForegroundColor Gray
Write-Host "$tempDir" -ForegroundColor Gray
Write-Host "==========================================================" -ForegroundColor Cyan

# --- ПРОВЕРКИ ОКРУЖЕНИЯ ---
if (-not (Test-Path $ipkDir)) { Write-Host "[!] $(Get-HelperText Imp_NoFolder "Folder $ipkDir not found." @($ipkDir))" -ForegroundColor Yellow; exit }
$ipkFiles = Get-ChildItem -Path $ipkDir | Where-Object { $_.Extension -match '\.(ipk|apk)$' }
if ($ipkFiles.Count -eq 0) { Write-Host "[!] $(Get-HelperText Imp_NoFiles "No .ipk or .apk files found in $ipkDir" @($ipkDir))" -ForegroundColor Yellow; exit }
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }

foreach ($ipk in $ipkFiles) {
    Write-Host "[+] $(Get-HelperText Imp_Processing "Processing: $($ipk.Name)..." @($ipk.Name))" -ForegroundColor Cyan
    
    # 1. Подготовка папок
    if (Test-Path $tempDir) { Remove-Item -Recurse -Force $tempDir -ErrorAction SilentlyContinue }
    $null = New-Item -ItemType Directory -Path "$tempDir\unpack" -Force
    $null = New-Item -ItemType Directory -Path "$tempDir\control_data" -Force
    
    $isApk = ($ipk.Extension -eq ".apk")
    $pkgName = ""; $pkgVersion = ""; $pkgDeps = ""; $pkgArch = ""; $postinst = ""; $prerm = ""; $depsList = @()

    if ($isApk) {
        # 2a. Распаковка APK v3 через выбранный контейнерный runtime.
        if (-not $ContainerRuntime) {
            $ContainerRuntime = Resolve-ContainerRuntime
            if (-not $ContainerRuntime) {
                Write-Host "[ERROR] $(Get-HelperText Imp_Runtime "Docker/Podman runtime is not available.")" -ForegroundColor Red
                exit 1
            }
            $ContainerRuntimeName = Split-Path -Leaf $ContainerRuntime
            $IsPodmanRuntime = ($ContainerRuntimeName -match '^podman(\.exe)?$')
        }
        Write-Host "    [*] $(Get-HelperText Imp_AdbDump "APK v3 detected. Using $ContainerRuntime 'apk adbdump'..." @($ContainerRuntime))" -ForegroundColor Cyan
        
        $apkFullPath = $ipk.FullName
        $apkParentDir = $ipk.DirectoryName
        $apkFileName = $ipk.Name
        
        try {
            $mountArg = if ($IsPodmanRuntime) { "${apkParentDir}:/data:ro,z" } else { "${apkParentDir}:/data:ro" }
            $adbdumpOutput = & $ContainerRuntime run --rm -v $mountArg alpine:latest apk adbdump "/data/$apkFileName"
            $adbdumpOutputString = $adbdumpOutput -join "`n"

            # Если команда не вернула вывод, считаем это ошибкой
            if (-not $adbdumpOutputString) { throw "Docker command returned no output." }

#START
            # Парсинг вывода Docker (строгий построчный алгоритм, аналог awk в bash)
            $pkgName = ""; $pkgVersion = ""; $pkgArch = ""
            $postinstLines = @(); $prermLines = @(); $depsList = @()
            $inDeps = $false; $inPostinst = $false; $inPrerm = $false

            foreach ($line in ($adbdumpOutputString -split '\r?\n')) {
                # Основные поля
                if ($line -match "^  name:\s*(.*)$") { $pkgName = $matches[1].Trim(); continue }
                if ($line -match "^  version:\s*(.*)$") { $pkgVersion = $matches[1].Trim(); continue }
                if ($line -match "^  arch:\s*(.*)$") { $pkgArch = $matches[1].Trim(); continue }

                # Определение начала многострочных блоков
                if ($line -match "^  depends:") { $inDeps = $true; $inPostinst = $false; $inPrerm = $false; continue }
                if ($line -match "^  post-install:\s*\|") { $inPostinst = $true; $inDeps = $false; $inPrerm = $false; continue }
                if ($line -match "^  pre-deinstall:\s*\|") { $inPrerm = $true; $inDeps = $false; $inPostinst = $false; continue }

                # Выход из блоков при встрече нового ключа или комментария
                if ($line -match "^  [a-z]" -or $line -match "^#") {
                    $inDeps = $false; $inPostinst = $false; $inPrerm = $false
                }

                # Сбор данных внутри блоков
                if ($inDeps) {
                    if ($line -match "^    -\s+(.*)$") { $depsList += $matches[1].Trim() }
                }
                elseif ($inPostinst) {
                    if ($line -match "^ {4}(.*)$") { $postinstLines += $matches[1] }
                    elseif ([string]::IsNullOrWhiteSpace($line)) { $postinstLines += "" }
                }
                elseif ($inPrerm) {
                    if ($line -match "^ {4}(.*)$") { $prermLines += $matches[1] }
                    elseif ([string]::IsNullOrWhiteSpace($line)) { $prermLines += "" }
                }
            }

            $postinst = ($postinstLines -join "`n").Trim()
            $prerm = ($prermLines -join "`n").Trim()
            Write-Host "[+] $(Get-HelperText Imp_Metadata "Metadata extracted successfully via Docker.")" -ForegroundColor Green
# END            
        } catch {
            Write-Host "    [!] $(Get-HelperText Imp_DockerError "Docker command failed. Error: $($_.Exception.Message.Split([Environment]::NewLine)[0])" @($_.Exception.Message.Split([Environment]::NewLine)[0]))" -ForegroundColor Red
            $pkgName = $null # Позволяем сработать фоллбеку (старому методу)
        }

    } else {
        # 2b. Распаковка IPK
        tar -xf "$ipkDir\$($ipk.Name)" -C "$tempDir\unpack" 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "    [!] $(Get-HelperText Imp_BadData "Failed to extract data from $($ipk.Name). The file might be corrupted." @($ipk.Name))" -ForegroundColor Red
            continue
        }
        
        if (Test-Path "$tempDir\unpack\control.tar.gz") {
            tar -xf "$tempDir\unpack\control.tar.gz" -C "$tempDir\control_data" 2>$null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "    [!] $(Get-HelperText Imp_NoControl "Failed to extract control.tar.gz from $($ipk.Name)." @($ipk.Name))" -ForegroundColor Red
                continue
            }
        }
        
        # 3. Парсинг файла control
        if (Test-Path "$tempDir\control_data\control") {
            $controlContent = Get-Content "$tempDir\control_data\control"
            foreach($line in $controlContent) {
                if ($line -match "^Package:\s*(.*)") { $pkgName = $matches[1].Trim() }
                if ($line -match "^Version:\s*(.*)") { $pkgVersion = $matches[1].Trim() }
                if ($line -match "^Architecture:\s*(.*)") { $pkgArch = $matches[1].Trim() }
                if ($line -match "^Depends:\s*(.*)") { 
                    $depsList += ($matches[1] -replace ",", " ") -split "\s+" | ForEach-Object { $_.Trim() }
                }
            }
        }
        $postinst = ""
        $prerm = ""
        # Собираем основной postinst
        if (Test-Path "$tempDir\control_data\postinst") { $postinst = Get-Content "$tempDir\control_data\postinst" -Raw }
        # Добавляем логику LuCI (postinst-pkg)
        if (Test-Path "$tempDir\control_data\postinst-pkg") { 
            $postinst += "`n" + (Get-Content "$tempDir\control_data\postinst-pkg" -Raw) 
        }
        # Захватываем скрипт удаления
        if (Test-Path "$tempDir\control_data\prerm") { $prerm = Get-Content "$tempDir\control_data\prerm" -Raw }
    }

    # 4. Общая обработка зависимостей (Маппинг)
    if ($depsList) {
        $mappedDeps = $depsList | Where-Object { $_ -ne "" } | ForEach-Object {
            if ($_ -match "^(so|cmd|pc):") { $null } # Игнорируем виртуальные зависимости APK
            elseif ($_ -eq "libnetfilter-queue1") { "libnetfilter-queue" }
            elseif ($_ -eq "libnfnetlink0") { "libnfnetlink" }
            elseif ($_ -eq "libopenssl1.1") { "libopenssl" }
            else { $_ }
        } | Where-Object { $null -ne $_ }
        if ($mappedDeps) { $pkgDeps = "+" + ($mappedDeps -join " +") }
    }

    # --- 4.5 СМАРТ-ФОЛЛБЕК (Если Windows не смог прочитать APK) ---
    if (-not $pkgName) { 
        Write-Host "    [!] $(Get-HelperText Imp_WindowsLimit "Warning: Windows failed to extract metadata (tar format limitation).")" -ForegroundColor Yellow
        Write-Host "    [*] $(Get-HelperText Imp_Fallback "Activating Smart Filename Fallback...")" -ForegroundColor Cyan
        
        # Пытаемся вытащить имя и версию из названия файла (например fastfetch-2.59.0-r1.apk)
        if ($ipk.Name -match "^(.*?)-v?(\d.*)\.(apk|ipk)$") {
            $pkgName = $matches[1].Trim()
            $pkgVersion = $matches[2].Trim()
        } else {
            # Если формат нестандартный, просто берем имя файла без расширения
            $pkgName = $ipk.BaseName.Trim()
            $pkgVersion = "binary"
        }
        
        # Обходим проверку архитектуры, так как мы ее не знаем (передаем ответственность на Linux)
        if ($TargetArch) { $pkgArch = $TargetArch } else { $pkgArch = "all" }
        
        Write-Host "    [+] $(Get-HelperText Imp_Guessed "Guessed Name: $pkgName | Ver: $pkgVersion" @($pkgName, $pkgVersion))" -ForegroundColor Green
    }
    if (-not $pkgVersion) { $pkgVersion = "binary" }

    # --- 4.7 НОРМАЛИЗАЦИЯ ВЕРСИИ И РЕЛИЗА (Fix for APK r-suffixes) ---
    $pkgRelease = "1"
    if ($pkgVersion -match "-") {
        $vParts = $pkgVersion -split "-"
        $pkgVersion = $vParts[0] # Забираем чистую версию (напр. 2.59.0)
        $revPart = $vParts[1] -replace '\D', '' # Оставляем только цифры из хвоста (r1 -> 1)
        if ($revPart) { $pkgRelease = $revPart }
    }

    # --- 5. УМНАЯ ВАЛИДАЦИЯ АРХИТЕКТУРЫ ---
    if ($pkgArch -eq "all" -or $pkgArch -eq "noarch") {
        Write-Host "    $(Get-HelperText Imp_Universal "Architecture: $pkgArch (Universal)" @($pkgArch)) - OK" -ForegroundColor Green
    } elseif ($TargetArch -ne "") {
        if ($pkgArch -eq $TargetArch) {
            Write-Host "    $(Get-HelperText Imp_Match "Architecture: $pkgArch (Match)" @($pkgArch)) - OK" -ForegroundColor Green
        } else {
            Write-Host "    ----------------------------------------------------------" -ForegroundColor Red
            Write-Host "    $(Get-HelperText Imp_Mismatch "CRITICAL ERROR: ARCHITECTURE MISMATCH!")" -ForegroundColor Red
            Write-Host "    $(Get-HelperText Imp_Package "Package: $pkgArch" @($pkgArch))" -ForegroundColor Yellow
            Write-Host "    $(Get-HelperText Imp_ProfileArch "Profile: $TargetArch" @($TargetArch))" -ForegroundColor White
            Write-Host "    ----------------------------------------------------------" -ForegroundColor Red
            Write-Host "    [SKIP] $(Get-HelperText Imp_Brick "Import of $pkgName blocked to prevent bricking." @($pkgName))" -ForegroundColor Gray
            continue
        }
    } else {
        Write-Host "    $(Get-HelperText Imp_Unchecked "Architecture: $pkgArch (Unchecked)" @($pkgArch))" -ForegroundColor Yellow
        $confirm = Read-Host "    $(Get-HelperText Imp_Continue $compatibilityPrompt)"
        if ($confirm -ne "Y" -and $confirm -ne "y") { continue }
    }

    # 6. Обработка управляющих скриптов (Очистка и экранирование для Makefile)
    $cleanPostinst = ""
    if (-not [string]::IsNullOrWhiteSpace($postinst)) {
        $cleanPostinst = ($postinst -replace '(?m)^#!/.+$', '').Trim()
        $cleanPostinst = $cleanPostinst -replace '\$', '$$$$'
    }

    $cleanPrerm = ""
    if (-not [string]::IsNullOrWhiteSpace($prerm)) {
        $cleanPrerm = ($prerm -replace '(?m)^#!/.+$', '').Trim()
        $cleanPrerm = $cleanPrerm -replace '\$', '$$$$'
    }

    # 7. Логика перезаписи
    $targetPkgDir = "$outDir\$pkgName"
    if (Test-Path $targetPkgDir) {
        if (-not $overwriteAll) {
            Write-Host "    [?] $(Get-HelperText Imp_Exists "Package '$pkgName' already exists." @($pkgName))" -ForegroundColor Gray
            $choice = Read-Host "    $(Get-HelperText Imp_OverwritePrompt $overwritePrompt)"
            if ($choice -eq 'A' -or $choice -eq 'a') { $overwriteAll = $true }
            elseif ($choice -ne 'Y' -and $choice -ne 'y') { continue }
        }
        Remove-Item -Recurse -Force $targetPkgDir
    }
    
    # 8. Финализация импорта
    $null = New-Item -ItemType Directory -Path $targetPkgDir -Force
    if ($isApk) {
        # Для APK просто копируем исходный файл (как payload)
        Copy-Item "$ipkDir\$($ipk.Name)" -Destination "$targetPkgDir\data.apk"
    } else {
        if (Test-Path "$tempDir\unpack\data.tar.gz") {
            Copy-Item "$tempDir\unpack\data.tar.gz" -Destination "$targetPkgDir\data.tar.gz"
        } else {
            Write-Host "    [!] $(Get-HelperText Imp_NoData "Error: data.tar.gz not found!")" -ForegroundColor Red; continue
        }
    }

    # --- 9. ГЕНЕРАЦИЯ УМНОГО MAKEFILE ---

    # 9.1 Подготовка блока зависимостей
    $dependLine = ""
    if (-not [string]::IsNullOrEmpty($pkgDeps)) {
        $dependLine = "  DEPENDS:=" + $pkgDeps
    }

    # 9.2 Подготовка блоков postinst и prerm
    $postinstBlock = ""
    if (-not [string]::IsNullOrWhiteSpace($cleanPostinst)) {
        $postinstBlock = @"
define Package/`$(PKG_NAME)/postinst
#!/bin/sh
$cleanPostinst
endef
"@
    } else {
        $postinstBlock = @"
define Package/`$(PKG_NAME)/postinst
#!/bin/sh
:
endef
"@
    }

    $prermBlock = ""
    if (-not [string]::IsNullOrWhiteSpace($cleanPrerm)) {
        $prermBlock = @"
define Package/`$(PKG_NAME)/prerm
#!/bin/sh
$cleanPrerm
exit 0
endef
"@ 
    }

# 9.2.5 Подготовка блока Install (APK vs IPK)
    $installBlock = ""
    if ($isApk) {
        # Нативный метод для OpenWrt 25.x (проброс целого пакета)
        $installBlock = @"
define Package/`$(PKG_NAME)/install
`t`$(INSTALL_DIR) `$(1)/usr/lib/apk
`t`$(INSTALL_BIN) `$(PKG_BUILD_DIR)/data.apk `$(1)/usr/lib/apk/`$(PKG_NAME).apk
endef
"@
        # Очищаем скрипты враппера, система сама выполнит их из оригинального APK
        $postinstBlock = ""
        $prermBlock = ""
    } else {
        # Оставляем старый надежный метод распаковки для IPK
        $installBlock = @"
define Package/`$(PKG_NAME)/install
`tmkdir -p `$(1)
`tif [ -f `$(PKG_BUILD_DIR)/data.tar.gz ]; then \
`t`ttar -xf `$(PKG_BUILD_DIR)/data.tar.gz -C `$(1); \
`tfi
`t# Принудительная правка прав
`t[ -d `$(1)/etc/init.d ] && chmod +x `$(1)/etc/init.d/* || true
`t[ -d `$(1)/usr/bin ] && chmod +x `$(1)/usr/bin/* || true
`t[ -d `$(1)/usr/sbin ] && chmod +x `$(1)/usr/sbin/* || true
`t[ -d `$(1)/lib/upgrade/keep.d ] && chmod 644 `$(1)/lib/upgrade/keep.d/* || true
endef
"@
    }

    # 9.3 Сборка финального Makefile из нерасширяемого шаблона    
    # Сначала генерируем динамический комментарий
    $generatedDynamicComment = "# Generated by import_ipk.ps1 v$ScriptVersion on $(Get-Date -Format "yyyy-MM-dd HH:mm:ss")"
    $template = @'
include $(TOPDIR)/rules.mk

PKG_NAME:={{PKG_NAME}}
PKG_VERSION:={{PKG_VERSION}}
PKG_RELEASE:={{PKG_RELEASE}}

include $(INCLUDE_DIR)/package.mk

STRIP:=:
PATCHELF:=:

define Package/$(PKG_NAME)
  SECTION:=utils
  CATEGORY:=Custom-Packages
  TITLE:=Binary wrapper for {{PKG_NAME}}
{{DEPENDS_LINE}}
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
	[ -f ./data.tar.gz ] && cp ./data.tar.gz $(PKG_BUILD_DIR)/ || true
	[ -f ./data.apk ] && cp ./data.apk $(PKG_BUILD_DIR)/ || true
endef

define Build/Compile
	# Nothing to compile
endef

{{INSTALL_BLOCK}}

{{POSTINST_BLOCK}}

{{PRERM_BLOCK}}

$(eval $(call BuildPackage,$(PKG_NAME)))

'@

    # Последовательно заменяем плейсхолдеры
    $makefileContent = $template.Replace('{{PKG_NAME}}', $pkgName)
    $makefileContent = $makefileContent.Replace('{{PKG_VERSION}}', $pkgVersion)    
    $makefileContent = $makefileContent.Replace('{{PKG_RELEASE}}', $pkgRelease)
    $makefileContent = $makefileContent.Replace('{{DEPENDS_LINE}}', $dependLine)
    $makefileContent = $makefileContent.Replace('{{INSTALL_BLOCK}}', $installBlock)
    $makefileContent = $makefileContent.Replace('{{POSTINST_BLOCK}}', $postinstBlock)
    $makefileContent = $makefileContent.Replace('{{PRERM_BLOCK}}', $prermBlock)    
    $makefileContent = "$generatedDynamicComment`n`n" + $makefileContent

    # Сохраняем файл с принудительными Unix-окончаниями строк (LF)
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $finalContent = $makefileContent.Replace("`r`n", "`n")
    [System.IO.File]::WriteAllText("$targetPkgDir\Makefile", $finalContent, $utf8NoBom)    
    
    $importedCount++
    Write-Host "    [OK] $(Get-HelperText Imp_Success "Successfully imported.")`n" -ForegroundColor Green
}

# Очистка
if (Test-Path $tempDir) { Remove-Item -Recurse -Force $tempDir -ErrorAction SilentlyContinue }

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  $(Get-HelperText Imp_Done "DONE: $importedCount packages imported." @($importedCount))" -ForegroundColor Cyan
if ($ProfileID) { Write-Host "  $(Get-HelperText Imp_Location "Location: $outDir" @($outDir))" -ForegroundColor Gray }
Write-Host "==========================================================`n"
# checksum:MD5=ce452ff5f599dd7a0ae3d8a6e2670f43