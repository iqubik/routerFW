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

$tempBase = Join-Path $PWD.Path 'tmp'
$overwriteAll = $false
$importedCount = 0
# Ошибка входного IPK не мешает разобрать следующие архивы, но весь импорт
# обязан завершиться с ошибкой. Сбой публикации, наоборот, сразу останавливает цикл.
$inputErrors = 0

Write-Host "`n==========================================================" -ForegroundColor Cyan
Write-Host "  $(Get-HelperText Imp_Title @($ScriptVersion, $TargetArch))" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "[$(Get-HelperText Helper_Context)] " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Imp_Profile) " -NoNewline -ForegroundColor Gray
$ProfileDisplay = if ($ProfileID) { $ProfileID } else { (Get-HelperText Helper_Global) }
Write-Host "$ProfileDisplay" -ForegroundColor White

Write-Host " [$(Get-HelperText Helper_Target)]  " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Imp_Architecture) " -NoNewline -ForegroundColor Gray
if ($TargetArch) { 
    Write-Host "$TargetArch" -ForegroundColor Green 
} else { 
    Write-Host "$(Get-HelperText Imp_Undefined)" -ForegroundColor Red
}

Write-Host " [$(Get-HelperText Helper_Paths)]   " -NoNewline -ForegroundColor Cyan
Write-Host "$(Get-HelperText Imp_Source) " -NoNewline -ForegroundColor Gray
Write-Host "$ipkDir" -ForegroundColor Gray
Write-Host "           $(Get-HelperText Imp_Output) " -NoNewline -ForegroundColor Gray
Write-Host "$outDir" -ForegroundColor Gray
Write-Host "           $(Get-HelperText Imp_Temp) " -NoNewline -ForegroundColor Gray
Write-Host "$tempBase" -ForegroundColor Gray
Write-Host "==========================================================" -ForegroundColor Cyan

# --- ПРОВЕРКИ ОКРУЖЕНИЯ ---
$ipkRoot = Join-Path $PWD.Path $ipkDir
if (-not (Test-Path -LiteralPath $ipkRoot)) { Write-Host "[!] $(Get-HelperText Imp_NoFolder @($ipkDir))" -ForegroundColor Yellow; exit }
$ipkFiles = Get-ChildItem -LiteralPath $ipkRoot -File -ErrorAction Stop | Where-Object { $_.Extension -match '\.(ipk|apk)$' }
if ($ipkFiles.Count -eq 0) { Write-Host "[!] $(Get-HelperText Imp_NoFiles @($ipkDir))" -ForegroundColor Yellow; exit }
$outRoot = [IO.Directory]::CreateDirectory((Join-Path $PWD.Path $outDir)).FullName
[void][IO.Directory]::CreateDirectory($tempBase)

# Directory.Move не объединяет каталоги и не копирует между томами.
# До полной подготовки замены старый пакет остается на месте.
function Publish-ImportedPackage([string]$Stage, [string]$Target, [string]$Backup, [bool]$Replace) {
    $published = $false
    try {
        if ($Replace) { [IO.Directory]::Move($Target, $Backup) }
        [IO.Directory]::Move($Stage, $Target)
        $published = $true
    } finally {
        if (-not $published -and [IO.Directory]::Exists($Backup)) {
            # При конфликте на месте назначения сохраняем копию для восстановления.
            try { [IO.Directory]::Move($Backup, $Target) }
            catch { throw (Get-HelperText Imp_Recovery @($Backup)) }
        }
    }
}

foreach ($ipk in $ipkFiles) {
    Write-Host "[+] $(Get-HelperText Imp_Processing @($ipk.Name))" -ForegroundColor Cyan
    
    # Отдельная временная папка на пакет: два запуска не стирают файлы друг друга.
    $tempDir = Join-Path $tempBase ("routerfw-import." + [guid]::NewGuid().ToString("N"))
    $stage = Join-Path $tempDir "ready"
    $backup = Join-Path $tempDir "previous"
    $imported = $false
    try {
    # Явные пути нужны и для каталогов проекта со скобками, например [dev].
    [void][IO.Directory]::CreateDirectory($stage)
    [void][IO.Directory]::CreateDirectory("$tempDir\unpack")
    [void][IO.Directory]::CreateDirectory("$tempDir\control_data")
    
    $isApk = ($ipk.Extension -eq ".apk")
    $pkgName = ""; $pkgVersion = ""; $pkgDeps = ""; $pkgArch = ""; $postinst = ""; $prerm = ""; $depsList = @()

    if ($isApk) {
        # 2a. Распаковка APK v3 через выбранный контейнерный runtime.
        if (-not $ContainerRuntime) {
            $ContainerRuntime = Resolve-ContainerRuntime
            if (-not $ContainerRuntime) {
                Write-Host "[ERROR] $(Get-HelperText Imp_Runtime)" -ForegroundColor Red
                exit 1
            }
            $ContainerRuntimeName = Split-Path -Leaf $ContainerRuntime
            $IsPodmanRuntime = ($ContainerRuntimeName -match '^podman(\.exe)?$')
        }
        Write-Host "    [*] $(Get-HelperText Imp_AdbDump @($ContainerRuntime))" -ForegroundColor Cyan
        
        $apkFullPath = $ipk.FullName
        $apkParentDir = $ipk.DirectoryName
        $apkFileName = $ipk.Name
        
        try {
            $mountArg = if ($IsPodmanRuntime) { "${apkParentDir}:/data:ro,z" } else { "${apkParentDir}:/data:ro" }
            $adbdumpOutput = & $ContainerRuntime run --rm -v $mountArg alpine:latest apk adbdump "/data/$apkFileName"
            if ($LASTEXITCODE -ne 0) { throw "exit=$LASTEXITCODE" }
            $adbdumpOutputString = $adbdumpOutput -join "`n"

            # Если команда не вернула вывод, считаем это ошибкой
            if (-not $adbdumpOutputString) { throw (Get-HelperText Scan_NoMetadataOutput) }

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
            Write-Host "[+] $(Get-HelperText Imp_Metadata)" -ForegroundColor Green
# END            
        } catch {
            Write-Host "    [!] $(Get-HelperText Imp_DockerError @($_.Exception.Message.Split([Environment]::NewLine)[0]))" -ForegroundColor Red
            $pkgName = $null # Позволяем сработать фоллбеку (старому методу)
        }

    } else {
        # 2b. Распаковка IPK
        tar -xf $ipk.FullName -C "$tempDir\unpack" 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERR] $(Get-HelperText Imp_BadData @($ipk.Name))" -ForegroundColor Red
            $inputErrors++
            continue
        }
        
        if (-not (Test-Path -LiteralPath "$tempDir\unpack\data.tar.gz" -PathType Leaf)) {
            Write-Host "[ERR] $($ipk.Name): $(Get-HelperText Imp_NoData)" -ForegroundColor Red
            $inputErrors++
            continue
        }
        # Проверяем вложенный архив до замены уже работающего пакета.
        tar -tzf "$tempDir\unpack\data.tar.gz" >$null 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERR] $($ipk.Name): $(Get-HelperText Imp_BadData @($ipk.Name))" -ForegroundColor Red
            $inputErrors++
            continue
        }
        if (Test-Path -LiteralPath "$tempDir\unpack\control.tar.gz") {
            tar -xf "$tempDir\unpack\control.tar.gz" -C "$tempDir\control_data" 2>$null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[ERR] $(Get-HelperText Imp_NoControl @($ipk.Name))" -ForegroundColor Red
                $inputErrors++
                continue
            }
        }
        
        # 3. Парсинг файла control
        if (Test-Path -LiteralPath "$tempDir\control_data\control") {
            $controlContent = Get-Content -LiteralPath "$tempDir\control_data\control"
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
        if (Test-Path -LiteralPath "$tempDir\control_data\postinst") { $postinst = Get-Content -LiteralPath "$tempDir\control_data\postinst" -Raw }
        # Добавляем логику LuCI (postinst-pkg)
        if (Test-Path -LiteralPath "$tempDir\control_data\postinst-pkg") {
            $postinst += "`n" + (Get-Content -LiteralPath "$tempDir\control_data\postinst-pkg" -Raw)
        }
        # Захватываем скрипт удаления
        if (Test-Path -LiteralPath "$tempDir\control_data\prerm") { $prerm = Get-Content -LiteralPath "$tempDir\control_data\prerm" -Raw }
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
        Write-Host "    [!] $(Get-HelperText Imp_WindowsLimit)" -ForegroundColor Yellow
        Write-Host "    [*] $(Get-HelperText Imp_Fallback)" -ForegroundColor Cyan
        
        # Пытаемся вытащить имя и версию из названия файла (например fastfetch-2.59.0-r1.apk)
        if ($ipk.Name -match "^(.*?)-v?(\d.*)\.(apk|ipk)$") {
            $pkgName = $matches[1].Trim()
            $pkgVersion = $matches[2].Trim()
        } else {
            # Если формат нестандартный, просто берем имя файла без расширения
            $pkgName = $ipk.BaseName.Trim()
            $pkgVersion = "binary"
        }
        
        Write-Host "    [+] $(Get-HelperText Imp_Guessed @($pkgName, $pkgVersion))" -ForegroundColor Green
    }
    if (-not $pkgVersion) { $pkgVersion = "binary" }

    # --- 4.7 НОРМАЛИЗАЦИЯ ВЕРСИИ И РЕЛИЗА (Fix for APK r-suffixes) ---
    # Отделяем только числовую ревизию в конце: 1.0-beta2-r3 даёт версию 1.0-beta2 и релиз 3.
    $pkgRelease = "1"
    if ($pkgVersion -cmatch '^(.+)-r?([0-9]+)$') {
        $pkgVersion = $matches[1]
        $pkgRelease = $matches[2]
    }

    # --- 5. УМНАЯ ВАЛИДАЦИЯ АРХИТЕКТУРЫ ---
    if (-not $pkgArch) {
        $confirm = Read-Host "    $(Get-HelperText Imp_UnknownArchitecture)"
        if ($confirm -ne "y") { continue }
    } elseif ($pkgArch -eq "all" -or $pkgArch -eq "noarch") {
        Write-Host "    $(Get-HelperText Imp_Universal @($pkgArch)) - OK" -ForegroundColor Green
    } elseif ($TargetArch -ne "") {
        if ($pkgArch -eq $TargetArch) {
            Write-Host "    $(Get-HelperText Imp_Match @($pkgArch)) - OK" -ForegroundColor Green
        } else {
            Write-Host "    ----------------------------------------------------------" -ForegroundColor Red
            Write-Host "    $(Get-HelperText Imp_Mismatch)" -ForegroundColor Red
            Write-Host "    $(Get-HelperText Imp_Package @($pkgArch))" -ForegroundColor Yellow
            Write-Host "    $(Get-HelperText Imp_ProfileArch @($TargetArch))" -ForegroundColor White
            Write-Host "    ----------------------------------------------------------" -ForegroundColor Red
            Write-Host "    [SKIP] $(Get-HelperText Imp_Brick @($pkgName))" -ForegroundColor Gray
            continue
        }
    } else {
        Write-Host "    $(Get-HelperText Imp_Unchecked @($pkgArch))" -ForegroundColor Yellow
        $confirm = Read-Host "    $(Get-HelperText Imp_Continue)"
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
    if ($pkgName -cnotmatch '^[a-zA-Z0-9_+][a-zA-Z0-9._+-]*$') {
        throw (Get-HelperText Imp_WriteFailed @($pkgName))
    }
    $targetPkgDir = Join-Path $outRoot $pkgName
    $replaceExisting = Test-Path -LiteralPath $targetPkgDir
    if ($replaceExisting) {
        $existing = Get-Item -LiteralPath $targetPkgDir -Force -ErrorAction Stop
        if (-not $existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw (Get-HelperText Imp_WriteFailed @($pkgName))
        }
        if (-not $overwriteAll) {
            Write-Host "    [?] $(Get-HelperText Imp_Exists @($pkgName))" -ForegroundColor Gray
            Write-Host "    $(Get-HelperText Imp_ExplainOverwrite)"
            $choice = Read-Host "    $(Get-HelperText Imp_OverwritePrompt)"
            if ($choice -eq 'A' -or $choice -eq 'a') { $overwriteAll = $true }
            elseif ($choice -ne 'Y' -and $choice -ne 'y') { continue }
        }
    }

    # 8. Временная копия: для APK нужен весь архив, для IPK только data.tar.gz.
    $dataName = if ($isApk) { 'data.apk' } else { 'data.tar.gz' }
    $dataSource = if ($isApk) { $ipk.FullName } else { Join-Path $tempDir 'unpack/data.tar.gz' }
    $dataPath = Join-Path $stage $dataName
    Copy-Item -LiteralPath $dataSource -Destination $dataPath -ErrorAction Stop
    $copiedBytes = (Get-Item -LiteralPath $dataPath -ErrorAction Stop).Length
    if ($copiedBytes -le 0 -or $copiedBytes -ne (Get-Item -LiteralPath $dataSource -ErrorAction Stop).Length) {
        throw (Get-HelperText Imp_WriteFailed @($pkgName))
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
`ttar -xf `$(PKG_BUILD_DIR)/data.tar.gz -C `$(1)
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
	cp ./{{DATA_NAME}} $(PKG_BUILD_DIR)/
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
    $makefileContent = $makefileContent.Replace('{{DATA_NAME}}', $dataName)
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
    [System.IO.File]::WriteAllText((Join-Path $stage 'Makefile'), $finalContent, $utf8NoBom)
    Publish-ImportedPackage $stage $targetPkgDir $backup $replaceExisting
    $imported = $true
    } catch {
        Write-Host "[ERR] $(Get-HelperText Imp_WriteFailed @($ipk.Name)) $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    } finally {
        # При невозможности восстановить исходный каталог не удаляем резервную копию.
        if (($imported -or -not [IO.Directory]::Exists($backup)) -and [IO.Directory]::Exists($tempDir)) {
            Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction Stop
        }
    }
    
    $importedCount++
    Write-Host "    [OK] $(Get-HelperText Imp_Success)`n" -ForegroundColor Green
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  $(Get-HelperText Imp_Done @($importedCount))" -ForegroundColor Cyan
if ($ProfileID) { Write-Host "  $(Get-HelperText Imp_Location @($outDir))" -ForegroundColor Gray }
Write-Host "==========================================================`n"
if ($inputErrors -gt 0) { exit 1 }
exit 0
# checksum:MD5=12ca3f9343e3418b402135db362a2fc3