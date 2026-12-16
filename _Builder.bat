@echo off
rem file: _Builder.bat
rem CLI: --lang=RU, EN, FA, ZH или -l RU, EN, FA, ZH — язык. [ib|src] — режим. build[b], build-all[a|all], edit[e], menuconfig[k], import[i], wizard[w], clean[c], help[-h|--help]. Примеры: --lang=EN build 1, ib build 1.

set "VER_NUM=4.80"

setlocal enabledelayedexpansion
set "ROUTERFW_QUEUE_CHILD="
set "ROUTERFW_BATCH_BAT="
set "ROUTERFW_SINGLE_BUILD_LOG="
if /i "%~1"=="--child-build-window" goto CHILD_BUILD_WINDOW
if /i "%~1"=="--queued-build" goto QUEUED_BUILD
set "ROUTERFW_QUEUE_COMPOSE_OVERRIDE="
if exist "system\version.env" (
  for /f "usebackq tokens=1,* delims==" %%A in ("system\version.env") do (
    if /i "%%A"=="ROUTERFW_VERSION" set "VER_NUM=%%B"
  )
)
title RouterFW Builder v%VER_NUM%
:: Фиксируем размер окна: 120 символов в ширину, 40 в высоту (пропуск при ROUTERFW_NO_CLS — тестер)
if not defined ROUTERFW_NO_CLS mode con: cols=120 lines=40
:: Отключаем мигающий курсор (через PowerShell, так как в Batch нет нативного способа)
rem powershell -command "$ind = [System.Console]::CursorVisible; if($ind){[System.Console]::CursorVisible=$false}" 2>nul
chcp 65001 >nul
:: Кодовая страница UTF-8 нужна для корректного вывода строк из system/lang/*.env (тестер задаёт ROUTERFW_NO_CLS, но вывод должен быть читаемым)
:: Настройка ANSI цветов
for /F %%a in ('echo prompt $E ^| cmd') do set "ESC=%%a"

:: Reset (Сброс): Возврат к стандартному цвету терминала
set "C_RST=%ESC%[0m"

:: Gray (Серый): Для меток и заголовков
set "C_LBL=%ESC%[36m"

:: Cyan (Бирюзовый): Для меток, заголовков и ссылок
set "C_GRY=%ESC%[90m"

:: Bright Red (Ярко-красный): Для ошибок и предупреждений
set "C_ERR=%ESC%[91m"

:: Bright Green (Ярко-зеленый): Для статусов "ОК", путей и активных значений
set "C_VAL=%ESC%[92m"

:: Bright Yellow (Ярко-желтый): Для клавиш [A], [W] и важных акцентов
set "C_KEY=%ESC%[93m"

:: Alias (псевдоним C_VAL): Для успешных операций
set "C_OK=%C_VAL%"

:: === CLI: ключ языка в любой позиции; вырезаем его и собираем эффективный список аргументов ===
:: Только ключ языка (без других аргументов) = меню с принудительным языком. Иначе = CLI, ключ вырезается.
set "la1=%~1"
set "la2=%~2"
set "la3=%~3"
set "la4=%~4"
set "la5=%~5"
set "la6=%~6"
set "la7=%~7"
set "la8=%~8"
set "la9=%~9"
set "skip1=0" & set "skip2=0" & set "skip3=0" & set "skip4=0" & set "skip5=0" & set "skip6=0" & set "skip7=0" & set "skip8=0" & set "skip9=0"
set "la10="
for %%P in (1 2 3 4 5 6 7 8 9) do (
    set /a "lang_next=%%P+1"
    call :cli_lang_skip %%P !lang_next!
    set "lat=!la%%P!"
    if "!lat:~0,10!"=="--runtime=" (
        set "skip%%P=1"
        if /i "!lat:~10!"=="auto" set "RUNTIME_FORCE=auto" & set "RUNTIME_EXPLICIT=1"
        if /i "!lat:~10!"=="docker" set "RUNTIME_FORCE=docker" & set "RUNTIME_EXPLICIT=1"
        if /i "!lat:~10!"=="podman" set "RUNTIME_FORCE=podman" & set "RUNTIME_EXPLICIT=1"
        if /i not "!lat:~10!"=="auto" if /i not "!lat:~10!"=="docker" if /i not "!lat:~10!"=="podman" set "CLI_RUNTIME_ERROR=1"
    )
)
call :cli_runtime_skip 1 2
call :cli_runtime_skip 2 3
call :cli_runtime_skip 3 4
call :cli_runtime_skip 4 5
call :cli_runtime_skip 5 6
call :cli_runtime_skip 6 7
call :cli_runtime_skip 7 8
call :cli_runtime_skip 8 9
goto :cli_lang_done
:cli_lang_skip
if "!skip%1!"=="1" goto :eof
set "curr=!la%1!"
set "next=!la%2!"
set "cli_lang_value="
if /i "!curr:~0,7!"=="--lang=" (
    set "skip%1=1"
    set "cli_lang_value=!curr:~7!"
) else (
    if /i not "!curr!"=="--lang" if /i not "!curr!"=="-l" goto :eof
    set "skip%1=1"
    if not "!next!"=="" if %2 LEQ 9 set "skip%2=1"
    set "cli_lang_value=!next!"
)
for %%L in (RU EN FA ZH) do if /i "!cli_lang_value!"=="%%L" (
    set "FORCE_LANG=%%L"
    goto :eof
)
set "CLI_LANG_ERROR=1"
goto :eof
:cli_runtime_skip
set "curr=!la%1!"
set "next=!la%2!"
if /i "!curr!"=="--runtime" if /i "!next!"=="auto" set "RUNTIME_FORCE=auto" & set "RUNTIME_EXPLICIT=1" & set "skip%1=1" & set "skip%2=1"
if /i "!curr!"=="--runtime" if /i "!next!"=="docker" set "RUNTIME_FORCE=docker" & set "RUNTIME_EXPLICIT=1" & set "skip%1=1" & set "skip%2=1"
if /i "!curr!"=="--runtime" if /i "!next!"=="podman" set "RUNTIME_FORCE=podman" & set "RUNTIME_EXPLICIT=1" & set "skip%1=1" & set "skip%2=1"
if /i "!curr!"=="-r" if /i "!next!"=="auto" set "RUNTIME_FORCE=auto" & set "RUNTIME_EXPLICIT=1" & set "skip%1=1" & set "skip%2=1"
if /i "!curr!"=="-r" if /i "!next!"=="docker" set "RUNTIME_FORCE=docker" & set "RUNTIME_EXPLICIT=1" & set "skip%1=1" & set "skip%2=1"
if /i "!curr!"=="-r" if /i "!next!"=="podman" set "RUNTIME_FORCE=podman" & set "RUNTIME_EXPLICIT=1" & set "skip%1=1" & set "skip%2=1"
if /i "!curr!"=="--runtime" if "!next!"=="" set "skip%1=1" & set "CLI_RUNTIME_ERROR=1"
if /i "!curr!"=="--runtime" if not "!next!"=="" if /i not "!next!"=="auto" if /i not "!next!"=="docker" if /i not "!next!"=="podman" set "skip%1=1" & set "skip%2=1" & set "CLI_RUNTIME_ERROR=1"
if /i "!curr!"=="-r" if "!next!"=="" set "skip%1=1" & set "CLI_RUNTIME_ERROR=1"
if /i "!curr!"=="-r" if not "!next!"=="" if /i not "!next!"=="auto" if /i not "!next!"=="docker" if /i not "!next!"=="podman" set "skip%1=1" & set "skip%2=1" & set "CLI_RUNTIME_ERROR=1"
goto :eof
:cli_lang_done

:: === ЯЗЫКОВОЙ МОДУЛЬ ===
:: Language override: AUTO, RU, EN, FA or ZH
set "validated_lang=AUTO"
for %%L in (RU EN FA ZH) do if /i "!FORCE_LANG!"=="%%L" set "validated_lang=%%L"
set "FORCE_LANG=!validated_lang!"
if not defined RUNTIME_FORCE if defined ROUTERFW_RUNTIME set "RUNTIME_FORCE=%ROUTERFW_RUNTIME%" & set "RUNTIME_EXPLICIT=1"
if not defined RUNTIME_FORCE set "RUNTIME_FORCE=auto"
set "HAS_EFFECTIVE_ARGS=0"
for %%P in (1 2 3 4 5 6 7 8 9) do (
    if "!skip%%P!"=="0" if not "!la%%P!"=="" set "HAS_EFFECTIVE_ARGS=1"
)
set "SYS_LANG=!FORCE_LANG!"
set /a "ru_score=0"
rem Явный язык не зависит от реестра, кодовой страницы и PowerShell.
if /i not "!FORCE_LANG!"=="AUTO" goto SELECT_START_LANGUAGE
set "SYS_LANG=EN"
:: Collect language evidence first; render it after selecting the catalogue.
set "LANG_DETECT_UI=EN"
set "LANG_DETECT_INSTALL=EN"
set "LANG_DETECT_SYSTEM=EN"
set "LANG_DETECT_CP="
:: 1. Проверка реестра: UI Язык (3 балла)
reg query "HKCU\Control Panel\Desktop" /v PreferredUILanguages 2>nul | findstr /I "ru-RU" >nul
if not errorlevel 1 (
    set /a "ru_score+=3"
    set "LANG_DETECT_UI=RU [+3]"
)
:: 2. Проверка реестра: Язык дистрибутива (2 балла)
reg query "HKLM\SYSTEM\CurrentControlSet\Control\Nls\Language" /v InstallLanguage 2>nul | findstr /I "0419" >nul
if not errorlevel 1 (
    set /a "ru_score+=2"
    set "LANG_DETECT_INSTALL=RU [+2]"
)
:: 3. Обе локали Windows читаем одним процессом, не подменяя одну другой.
set "PS_CHECK="
set "UI_LOCALE="
for /f "usebackq tokens=1,* delims==" %%a in (`powershell -NoProfile -NonInteractive -Command "try { 'System=' + (Get-WinSystemLocale -ErrorAction Stop).Name } catch {}; try { 'UI=' + (Get-UICulture -ErrorAction Stop).Name } catch {}" 2^>nul`) do (
    if "%%a"=="System" set "PS_CHECK=%%b"
    if "%%a"=="UI" set "UI_LOCALE=%%b"
)
echo !PS_CHECK! | findstr /I "ru" >nul
if not errorlevel 1 (
    set /a "ru_score+=4"
    set "LANG_DETECT_SYSTEM=RU [+4]"
)
:: 4. Проверка кодировки консоли (1 балл)
chcp | findstr "866" >nul
if not errorlevel 1 (
    set /a "ru_score+=1"
    set "LANG_DETECT_CP=RU [+1]"
)
:: Логика суждения
if %ru_score% GEQ 5 set "SYS_LANG=RU"
rem FA и упрощённый ZH по-прежнему имеют приоритет над баллами RU.
if not defined UI_LOCALE set "UI_LOCALE=!PS_CHECK!"
if /i "!UI_LOCALE!"=="fa" set "SYS_LANG=FA"
if /i "!UI_LOCALE!"=="fa-IR" set "SYS_LANG=FA"
if /i "!UI_LOCALE!"=="zh-CN" set "SYS_LANG=ZH"
if /i "!UI_LOCALE!"=="zh-SG" set "SYS_LANG=ZH"
if /i "!UI_LOCALE!"=="zh-Hans" set "SYS_LANG=ZH"
if /i "!UI_LOCALE:~0,8!"=="zh-Hans-" set "SYS_LANG=ZH"

:SELECT_START_LANGUAGE
set "REQUESTED_LANG=!SYS_LANG!"
call :SELECT_LANGUAGE_DICTIONARY
if defined CLI_LANG_ERROR (
    echo !L_CLI_ERR_LANG!
    exit /b 1
)
if defined CLI_RUNTIME_ERROR (
    echo %C_ERR%[CLI] !L_CLI_ERR_RUNTIME!%C_RST%
    exit /b 1
)
:: Финальный вывод вердикта
if /i "%FORCE_LANG%"=="AUTO" if defined L_DETECT_TITLE (
    echo !C_LBL![INIT]!C_RST! !L_DETECT_TITLE!
    echo   !C_GRY!-!C_RST! !L_WIN_CHK_UI!: !LANG_DETECT_UI!
    echo   !C_GRY!-!C_RST! !L_WIN_CHK_INSTALL!: !LANG_DETECT_INSTALL!
    echo   !C_GRY!-!C_RST! !L_WIN_CHK_SYSTEM!: !LANG_DETECT_SYSTEM!
    if defined LANG_DETECT_CP echo   !C_GRY!-!C_RST! !L_WIN_CHK_CP!: !LANG_DETECT_CP!
)
if /i "%FORCE_LANG%"=="AUTO" (
    echo %C_LBL%[INIT]%C_RST% !L_VERDICT! %C_VAL%!L_LANG_NAME!%C_RST% (!L_DETECT_SCORE! %ru_score%/10^)
) else (
    echo %C_LBL%[INIT]%C_RST% !L_DETECT_FORCED! %C_VAL%!SYS_LANG!%C_RST%
)
echo.

:: === КОНФИГУРАЦИЯ ===
:: Режим по умолчанию: IMAGE
set "BUILD_MODE=IMAGE"
set "UPDATE_CACHE="
if "!HAS_EFFECTIVE_ARGS!"=="0" if not defined ROUTERFW_NO_UPDATE if exist "system\check_update.ps1" (
    set "UPDATE_CACHE=tmp\routerfw-update-bat-v2.txt"
    if not defined ROUTERFW_TEST_MODE (
        if not exist "tmp\" mkdir "tmp" >nul 2>nul
        rem /B оставляет процесс в этой консоли. Не скрываем её вместе с PowerShell.
        if exist "tmp\" start "" /b powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "system\check_update.ps1" -Current "!VER_NUM!" -Cache "!UPDATE_CACHE!" <nul >nul 2>nul
    )
)
echo !L_INIT_ENV!

set "ROUTERFW_RUNTIME=%RUNTIME_FORCE%"
call :DETECT_RUNTIME
if errorlevel 1 exit /b 1
set "ROUTERFW_CONTAINER_RUNTIME=%CONTAINER_EXE%"
if defined ROUTERFW_TEST_COMPOSE_BASE goto TEST_COMPOSE_HOOK
goto AFTER_TEST_COMPOSE_HOOK

:TEST_COMPOSE_HOOK
set "COMPOSE_BASE_FILE=%ROUTERFW_TEST_COMPOSE_BASE%"
call :RUN_COMPOSE %ROUTERFW_TEST_COMPOSE_ARGS%
set "TEST_COMPOSE_RC=!errorlevel!"
exit /b !TEST_COMPOSE_RC!

:AFTER_TEST_COMPOSE_HOOK

if defined ROUTERFW_TEST_MODE goto TEST_MODE_INIT

for /f "tokens=*" %%i in ('%CONTAINER_EXE% --version 2^>nul') do set "D_VER=%%i"
if "%D_VER%"=="" (
    echo !L_ERR_DOCKER!
    echo !L_ERR_DOCKER_MSG!
    pause & exit /b
)
echo   %C_GRY%-%C_RST% !L_INIT_DOCKER_VER!: %C_VAL%%D_VER%%C_RST%

if "%COMPOSE_IS_PLUGIN%"=="1" (
    for /f "tokens=*" %%i in ('%CONTAINER_EXE% compose version 2^>nul') do set "C_VER=%%i"
) else (
    for /f "tokens=*" %%i in ('%COMPOSE_EXE% --version 2^>nul') do set "C_VER=%%i"
)
echo   %C_GRY%-%C_RST% !L_INIT_COMPOSE_VER!: %C_VAL%%C_VER%%C_RST%
goto AFTER_ENGINE_INIT

:TEST_MODE_INIT
echo   %C_GRY%-%C_RST% !L_INIT_DOCKER_VER!: %C_KEY%%CONTAINER_EXE% ^(TEST MODE^)%C_RST%
if "%COMPOSE_IS_PLUGIN%"=="1" (
    echo   %C_GRY%-%C_RST% !L_INIT_COMPOSE_VER!: %C_KEY%%CONTAINER_EXE% compose ^(TEST MODE^)%C_RST%
) else (
    echo   %C_GRY%-%C_RST% !L_INIT_COMPOSE_VER!: %C_KEY%%COMPOSE_EXE% ^(TEST MODE^)%C_RST%
)

:AFTER_ENGINE_INIT

rem project root
echo   %C_GRY%-%C_RST% !L_INIT_ROOT!: %C_VAL%%CD%%C_RST%

echo !L_INIT_NET!
echo.
rem unpack: run only for first/bootstrap repair, not on every normal startup
set "NEED_UNPACKER=0"
if defined ROUTERFW_REPAIR set "NEED_UNPACKER=1"
if defined ROUTERFW_UNPACK set "NEED_UNPACKER=1"
if not exist "profiles\personal.flag" set "NEED_UNPACKER=1"
if not exist "system\version.env" set "NEED_UNPACKER=1"
if not exist "system\docker-compose.yaml" set "NEED_UNPACKER=1"
if not exist "system\lang\ru.env" set "NEED_UNPACKER=1"
if not defined ROUTERFW_TEST_MODE if "%NEED_UNPACKER%"=="1" if exist _unpacker.bat (
    echo !L_INIT_UNPACK!
    call _unpacker.bat
    call :SELECT_LANGUAGE_DICTIONARY
)
rem Do not invoke an older unpacker just because an optional locale is absent.
for %%L in (FA ZH) do if "!REQUESTED_LANG!"=="%%L" if not "!SYS_LANG!"=="%%L" (
    set "MISSING_LOCALE_TEXT=!L_MISSING_LOCALE:{LANG}=%%L!"
    echo [WARN] !MISSING_LOCALE_TEXT! 1>&2
)
rem remember project root
set "PROJECT_DIR=%CD%"
for %%I in (.) do set "DIR_NAME=%%~nxI"
rem init folders
call :CHECK_DIR "profiles"
call :CHECK_DIR "custom_files"
call :CHECK_DIR "custom_patches"
call :CHECK_DIR "firmware_output"
call :CHECK_DIR "firmware_output\imagebuilder"
call :CHECK_DIR "firmware_output\sourcebuilder"
call :CHECK_DIR "custom_packages"
call :CHECK_DIR "src_packages"

rem architecture patch scan: start PowerShell only if a profile lacks SRC_ARCH.
set "NEED_ARCH_SCAN=0"
for %%P in ("profiles\*.conf") do (
    findstr /B /C:"SRC_ARCH=" "%%~fP" >nul 2>&1
    if errorlevel 1 set "NEED_ARCH_SCAN=1"
)
if "%NEED_ARCH_SCAN%"=="1" (
echo !L_INIT_SCAN!
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$profiles = Get-ChildItem 'profiles/*.conf';" ^
    "foreach ($p in $profiles) {" ^
    "    $content = [IO.File]::ReadAllText($p.FullName);" ^
    "    if ($content -cnotmatch '(?m)^[ \t]*(?:export[ \t]+)?SRC_ARCH=') {" ^
    "        $target = ''; $sub = '';" ^
    "        if ($content -cmatch '(?m)^[ \t]*(?:export[ \t]+)?SRC_TARGET=[\x22'']?([a-zA-Z0-9_.+-]+)') { $target = $matches[1] }" ^
    "        if ($content -cmatch '(?m)^[ \t]*(?:export[ \t]+)?SRC_SUBTARGET=[\x22'']?([a-zA-Z0-9_.+-]+)') { $sub = $matches[1] }" ^
    "        if ($content -cmatch '(?m)^[ \t]*(?:export[ \t]+)?IMAGEBUILDER_URL=.*/targets/([^/]+)/([^/]+)/') { if (-not $target) { $target = $matches[1] }; if (-not $sub) { $sub = $matches[2] } }" ^
    "        if ($target -eq '') { continue }" ^
    "        $arch = switch -Wildcard ($target) {" ^
    "            'ramips'   { 'mipsel_24kc' }" ^
    "            'ath79'    { 'mips_24kc' }" ^
    "            'ar71xx'   { 'mips_24kc' }" ^
    "            'lantiq'   { 'mips_24kc' }" ^
    "            'realtek'  { 'mips_24kc' }" ^
    "            'x86'      { if ($sub -eq '64') { 'x86_64' } else { 'i386_pentium4' } }" ^
    "            'mediatek' { " ^
    "                if ($sub -match 'mt798|mt7622|filogic') { 'aarch64_cortex-a53' } " ^
    "                elseif ($sub -eq 'mt7623') { 'arm_cortex-a7_neon-vfpv4' } " ^
    "                else { 'mipsel_24kc' } " ^
    "            }" ^
    "            'mvebu'    { " ^
    "                if ($sub -eq 'cortexa72') { 'aarch64_cortex-a72' } " ^
    "                else { 'arm_cortex-a9_vfpv3-d16' } " ^
    "            }" ^
    "            'ipq40xx'  { 'arm_cortex-a7_neon-vfpv4' }" ^
    "            'ipq806x'  { 'arm_cortex-a15_neon-vfpv4' }" ^
    "            'rockchip' { 'aarch64_generic' }" ^
    "            'bcm27xx'  { " ^
    "                if ($sub -eq 'bcm2711') { 'aarch64_cortex-a72' } " ^
    "                elseif ($sub -eq 'bcm2710') { 'aarch64_cortex-a53' } " ^
    "                else { 'arm_arm1176jzf-s_vfp' } " ^
    "            }" ^
    "            'sunxi'    { 'arm_cortex-a7_neon-vfpv4' }" ^
    "            'layerscape' { if ($sub -eq '64b') { 'aarch64_generic' } else { 'arm_cortex-a7_neon-vfpv4' } }" ^
    "            '*64*'     { 'aarch64_generic' }" ^
    "            default    { '' }" ^
    "        };" ^
    "        if ($arch -ne '') {" ^
    "            $content = $content.TrimEnd() + [char]13 + [char]10 + 'SRC_ARCH=\"' + $arch + '\"' + [char]13 + [char]10;" ^
    "            [System.IO.File]::WriteAllText($p.FullName, $content);" ^
    "            Write-Host ('  [PATCHED] ' + $p.Name + ' -> ' + $arch) -ForegroundColor Green" ^
    "        } else {" ^
    "            Write-Host ('  [WARN] No arch for ' + $p.Name + ' (' + $target + '/' + $sub + ')') -ForegroundColor Yellow" ^
    "        }" ^
    "    }" ^
    "}"
echo.
)

:: === CLI: эффективный список аргументов (без ключа языка); префикс режима (ib/src), команда ===
set "p1=" & set "p2=" & set "p3=" & set "p4=" & set "p5="
set "idx=0"
for %%P in (1 2 3 4 5 6 7 8 9) do (
    if "!skip%%P!"=="0" (
        set /a idx+=1
        set "p!idx!=!la%%P!"
    )
)
if not "!p1!"=="" (
    set "mode_shift=0"
    if /i "!p1!"=="ib"     set "BUILD_MODE=IMAGE"  & set "mode_shift=1"
    if /i "!p1!"=="image"  set "BUILD_MODE=IMAGE"  & set "mode_shift=1"
    if /i "!p1!"=="src"    set "BUILD_MODE=SOURCE" & set "mode_shift=1"
    if /i "!p1!"=="source" set "BUILD_MODE=SOURCE" & set "mode_shift=1"
    if !mode_shift!==1 (
        set "c1=!p2!"
        set "c2=!p3!"
        set "c3=!p4!"
    ) else (
        set "c1=!p1!"
        set "c2=!p2!"
        set "c3=!p3!"
    )
    if /i "!c1!"=="build"     set "CLI_CMD=BUILD"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="b"         set "CLI_CMD=BUILD"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="build-all" set "CLI_CMD=BUILD_ALL" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="build_all" set "CLI_CMD=BUILD_ALL" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="all"       set "CLI_CMD=BUILD_ALL" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="a"         set "CLI_CMD=BUILD_ALL" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="edit"       set "CLI_CMD=EDIT"      & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="e"         set "CLI_CMD=EDIT"      & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="menuconfig" set "CLI_CMD=MENUCONFIG" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="k"         set "CLI_CMD=MENUCONFIG" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="import"     set "CLI_CMD=IMPORT"    & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="i"         set "CLI_CMD=IMPORT"    & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="wizard"     set "CLI_CMD=WIZARD"    & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="w"         set "CLI_CMD=WIZARD"    & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="clean"      set "CLI_CMD=CLEAN"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="c"         set "CLI_CMD=CLEAN"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="state"      set "CLI_CMD=STATE"    & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="s"         set "CLI_CMD=STATE"    & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="check-all"  set "CLI_CMD=CHECKSUM_ALL" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="check-clear" set "CLI_CMD=CHECKSUM_CLEAR" & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="check"      set "CLI_CMD=CHECKSUM"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="help"       set "CLI_CMD=HELP"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="-h"         set "CLI_CMD=HELP"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if /i "!c1!"=="--help"     set "CLI_CMD=HELP"     & set "CLI_ARG1=!c2!" & set "CLI_ARG2=!c3!"
    if not defined CLI_CMD set "CLI_CMD=BUILD" & set "CLI_ARG1=!c1!" & set "CLI_ARG2=!c2!"
)

goto MENU

:APPEND_UPDATE_STATUS
set "update_label=!C_GRY!!L_UPDATE_CHECK!!C_RST!"
if exist "!UPDATE_CACHE!" (
    set "update_label=!C_GRY!!L_UPDATE_UNKNOWN!!C_RST!"
    for /f "tokens=1,2,3" %%U in ('findstr /r /x /c:"[vV0-9][0-9.]* current" /c:"[vV0-9][0-9.]* new [0-9][0-9.]*" /c:"[vV0-9][0-9.]* ahead [0-9][0-9.]*" "!UPDATE_CACHE!" 2^>nul') do if "%%U"=="!VER_NUM!" (
        if "%%V"=="current" set "update_label=!C_GRY!!L_UPDATE_CURRENT!!C_RST!"
        if "%%V"=="new" set "update_label=!C_OK!!L_UPDATE_AVAILABLE! %%W!C_RST!"
        if "%%V"=="ahead" set "update_label=!C_KEY!!L_UPDATE_AHEAD!!C_RST! !C_GRY!|!C_RST! !L_UPDATE_LATEST! %%W"
    )
)
set "frame_tail=!frame_tail!  !update_label!"
exit /b 0

:MENU
call :CLEAR_MENU_SCREEN
:: Очистка массива профилей
for /F "tokens=1 delims==" %%a in ('set profile[ 2^>nul') do set "%%a="
set "count=0"

:: 1. ЛОГИКА РЕЖИМА И ЯЗЫКА
if "%BUILD_MODE%"=="IMAGE" (
    if not defined ROUTERFW_NO_CLS color 0B
    set "MODE_TITLE=!L_MODE_IMG!"
    set "OPPOSITE_MODE=SOURCE"
    set "TARGET_VAR=IMAGEBUILDER_URL"
) else (
    if not defined ROUTERFW_NO_CLS color 0D
    set "MODE_TITLE=!L_MODE_SRC!"
    set "OPPOSITE_MODE= IMAGE"
    set "TARGET_VAR=SRC_BRANCH"
)

:: 2. ОТРИСОВКА ЗАГОЛОВКА (в CLI не выводим)
if not defined CLI_CMD (
    set "frame_title=OpenWrt FW Windows Builder !VER_NUM!"
    set "frame_tail=    !C_LBL!https://github.com/iqubik/routerFW!C_RST!"
    if defined UPDATE_CACHE call :APPEND_UPDATE_STATUS
    set "frame_info="
    call :PRINT_MENU_FRAME
    echo    !C_LBL!!L_PROFILES!:!C_RST!
    call :PRINT_PROFILE_COLUMNS
)

:: Очистка массива профилей
for /F "tokens=1 delims==" %%a in ('set profile[ 2^>nul') do set "%%a="
set "count=0"

:: === PROFILE MIGRATION (Idempotent) ===
:: Переименовывает PKGS -> IMAGE_PKGS и EXTRA_IMAGE_NAME -> IMAGE_EXTRA_NAME
:: во всех профилях. Запускается при каждом сканировании, безопасно (без изменений если уже мигрировано).

:: 3. ЦИКЛ СКАНИРОВАНИЯ (С поддержкой словаря)
rem Миграция старых ключей и чтение списка в одном PowerShell. Нумерация как в Bash с LC_ALL=C.
for /f "usebackq tokens=1,2 delims=|" %%f in (`powershell -NoProfile -Command "Get-ChildItem 'profiles\*.conf' | ForEach-Object { $f=$_.FullName; $c=[IO.File]::ReadAllText($f); $changed=$false; if(($c -match '(?m)^PKGS=' -or $c -match '(?m)^#\s*PKGS=') -and $c -notmatch '(?m)^#?\s*IMAGE_PKGS='){ $c=$c -replace '(?m)^PKGS=','IMAGE_PKGS='; $c=$c -replace '(?m)^(#\s*)PKGS=','${1}IMAGE_PKGS='; $c=$c -replace '\$PKGS\b','$$IMAGE_PKGS'; $changed=$true }; if(($c -match '(?m)^EXTRA_IMAGE_NAME=' -or $c -match '(?m)^#\s*EXTRA_IMAGE_NAME=') -and $c -notmatch '(?m)^#?\s*IMAGE_EXTRA_NAME='){ $c=$c -replace '(?m)^EXTRA_IMAGE_NAME=','IMAGE_EXTRA_NAME='; $c=$c -replace '(?m)^(#\s*)EXTRA_IMAGE_NAME=','${1}IMAGE_EXTRA_NAME='; $changed=$true }; if($changed){ [IO.File]::WriteAllText($f,$c,[Text.UTF8Encoding]::new($false)) } }; $files = [string[]]@([IO.Directory]::GetFiles('profiles', '*.conf') | ForEach-Object { [IO.Path]::GetFileName($_) }); [Array]::Sort($files, [StringComparer]::Ordinal); foreach($name in $files){$arch=''; foreach($line in [IO.File]::ReadAllLines(('profiles\'+$name))){if($line -cmatch '^\s*(?:export\s+)?SRC_ARCH=\s*[\x22\x27]?([^\s\x22\x27#]*)'){$arch=$matches[1]}}; $name+[char]124+$arch}"`) do (
    set "p_id=%%~nf"
    set "SAFE_TOKEN=!p_id!"
    call :IS_SAFE_PROFILE_TOKEN
    if errorlevel 1 (
        echo !C_ERR![WARN] !L_UNSAFE_PROFILE! !p_id!!C_RST!
        set "SAFE_TOKEN="
    ) else (
        set /a count+=1
        set "profile[!count!]=%%~nxf"
        set "profile[!count!].arch=%%g"
        if not exist "custom_files\!p_id!" mkdir "custom_files\!p_id!" >nul
        if not exist "custom_patches\!p_id!" mkdir "custom_patches\!p_id!" >nul
        if not exist "custom_packages\!p_id!" mkdir "custom_packages\!p_id!" >nul
        if not exist "src_packages\!p_id!" mkdir "src_packages\!p_id!" >nul
        if not exist "firmware_output\imagebuilder\!p_id!" mkdir "firmware_output\imagebuilder\!p_id!" >nul
        if not exist "firmware_output\sourcebuilder\!p_id!" mkdir "firmware_output\sourcebuilder\!p_id!" >nul
        call :CREATE_PERMS_SCRIPT "!p_id!"
        if not defined CLI_CMD call :PRINT_PROFILE_ROW %%~nxf %%~nf !count!
        set "SAFE_TOKEN="
    )
)

if defined CLI_CMD goto CLI_DISPATCH

:: 4. ПОДВАЛ
set "b_all=!L_BTN_ALL!                  " & set "b_all=!b_all:~0,18!"
set "b_clean=!L_BTN_CLEAN!              " & set "b_clean=!b_clean:~0,18!"
set "b_wiz=!L_BTN_WIZ!                  " & set "b_wiz=!b_wiz:~0,22!"

call :PRINT_PROFILE_LEGEND
echo    !C_LBL![!C_KEY!A!C_LBL!] !b_all! !C_LBL![!C_KEY!M!C_LBL!] !L_BTN_SWITCH! !C_VAL!!OPPOSITE_MODE!!C_RST!       !C_LBL![!C_KEY!E!C_LBL!] !L_BTN_EDIT!!C_RST!
echo    !C_LBL![!C_KEY!C!C_LBL!] !b_clean! !C_LBL![!C_KEY!W!C_LBL!] !b_wiz! !C_LBL![!C_KEY!0!C_LBL!] !L_BTN_EXIT!!C_RST!

if "%BUILD_MODE%"=="SOURCE" (
    echo    !C_LBL![!C_KEY!K!C_LBL!] !L_BTN_MENUCONFIG!      !C_LBL![!C_KEY!I!C_LBL!] !L_BTN_IPK!!C_RST!
)
if not "%BUILD_MODE%"=="SOURCE" (
    echo    !C_LBL![!C_KEY!S!C_LBL!] !L_APK_MENU!                                                       !C_RST!
)
echo.
set "choice="
set /p choice=!C_LBL!!L_CHOICE!!C_VAL! ⚡ !C_RST!
:: === ПРОВЕРКА ВВОДА (FIX CRASH) ===
if not defined choice goto MENU

:: Если нажали 0 (Выход)
if /i "!choice!"=="0" (
    echo.
    set "exit_confirm=Y"
    :: Используем локализованный вопрос и красный цвет ошибки для привлечения внимания
    set /p "exit_confirm=!C_ERR!!L_EXIT_CONFIRM!!C_RST!"
    if /i "!exit_confirm!"=="Y" (
        echo.
        :: Используем локализованное прощание и зеленый цвет успеха
        echo !C_VAL!!L_EXIT_BYE!!C_RST!
        timeout /t 3 >nul 2>&1
        exit /b 0
    )
    goto MENU
)
if /i "!choice!"=="R" goto MENU
if /i "!choice!"=="M" goto SWITCH_MODE
if /i "!choice!"=="W" goto WIZARD
if /i "!choice!"=="E" goto EDIT_PROFILE
if "%BUILD_MODE%"=="SOURCE" (
    if /i "!choice!"=="K" goto MENUCONFIG_SELECTION
    if /i "!choice!"=="I" goto IMPORT_IPK
)
if /i "!choice!"=="C" goto CLEAN_MENU
if /i "!choice!"=="A" goto BUILD_ALL
if /i "!choice!"=="F" (
    call :CLEAR_MENU_SCREEN
    call :CLI_CHECKSUM_ALL
    pause
    goto MENU
)
if /i "!choice!"=="P" (
    if exist "_packer.bat" (
        start "" "%ComSpec%" /d /c .\_packer.bat --menu-window
    )
    goto MENU
)
rem Скрытое действие для рабочего дерева; в пакетах TestGate может отсутствовать.
if /i "!choice!"=="T" (
    if not exist "%~dp0scripts\testgate.bat" goto INVALID
    if exist "%~dp0scripts\testgate.bat\" goto INVALID
    call :CLEAR_MENU_SCREEN
    call "%~dp0scripts\testgate.bat" --lang !SYS_LANG! <nul
    set "testgate_continue="
    set /p "testgate_continue=!C_LBL!!L_PRESS_ENTER! !C_RST!"
    goto MENU
)
rem Скрытое действие для рабочего дерева; в поставке проверяльщика нет.
if /i "!choice!"=="Z" (
    if not exist "%~dp0scripts\firmware-check.bat" goto INVALID
    if exist "%~dp0scripts\firmware-check.bat\" goto INVALID
    call :CLEAR_MENU_SCREEN
    call "%~dp0scripts\firmware-check.bat" --lang !SYS_LANG!
    goto MENU
)
if /i "!choice!"=="S" (
    if "%BUILD_MODE%"=="SOURCE" goto INVALID
    goto APK_SCANNER_SELECTION
)
set "profile_input=!choice!"
call :MATCH_PROFILE_INDEX
if errorlevel 1 goto INVALID

:: === ОДИНОЧНАЯ СБОРКА ===
call :CLEAR_MENU_SCREEN
set "SELECTED_CONF=!profile[%profile_index%]!"
call :BUILD_ROUTINE "%SELECTED_CONF%"
set "BUILD_STATUS=!errorlevel!"
if defined ROUTERFW_TEST_BUILD_STATUS (
    if "!BUILD_STATUS!"=="0" (
        echo !L_FINISHED!
    ) else (
        echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! !BUILD_STATUS!
    )
) else (
    if "!BUILD_STATUS!"=="0" (
        echo !L_RUNNING!
    ) else (
        echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! !BUILD_STATUS!
    )
)
pause
goto MENU

:EDIT_PROFILE
call :SHOW_PROFILE_PICKER EDIT
set "e_choice="
set /p "e_choice=   !C_LBL!!L_PROFILE_NUMBER!: !C_RST!"
if not defined e_choice if defined CLI_CMD exit /b 1
if "%e_choice%"=="0" (
    if defined ROUTERFW_CLI_EDIT_PICKER exit /b 0
    goto MENU
)
set "profile_input=!e_choice!"
call :MATCH_PROFILE_INDEX
if errorlevel 1 (
    if defined ROUTERFW_CLI_EDIT_PICKER exit /b 1
    goto INVALID
)
set "SEL_CONF=!profile[%profile_index%]!"
set "SEL_ID=!profile[%profile_index%]:~0,-5!"

:EDIT_OPEN
if not defined CLI_CMD (
    call :CLEAR_MENU_SCREEN
    set "frame_title=!L_EDIT_TITLE!"
    set "frame_tail="
    set "frame_info="
    call :PRINT_MENU_FRAME
)
:: --- БЛОК ОТЛАДКИ / СОСТОЯНИЯ (DEBUG INFO) ---
echo.
echo %C_VAL%[!L_ANALYSIS!: !SEL_ID!]%C_RST%
echo !L_SEPARATOR!
:: Проверка наличия папок для отладки
set "S_FILES=%C_ERR%!L_MISSING!%C_RST%"
set "S_PACKS=%C_ERR%!L_MISSING!%C_RST%"
set "S_SRCS=%C_ERR%!L_MISSING!%C_RST%"
set "S_OUT_S=%C_ERR%!L_EMPTY!%C_RST%"
set "S_OUT_I=%C_ERR%!L_EMPTY!%C_RST%"
if exist "custom_files\!SEL_ID!" set "S_FILES=%C_VAL%!L_READY! !L_ST_SUFFIX_FILES!%C_RST%"
if exist "custom_packages\!SEL_ID!" set "S_PACKS=%C_VAL%!L_READY! !L_ST_SUFFIX_IPK!%C_RST%"
if exist "src_packages\!SEL_ID!" set "S_SRCS=%C_VAL%!L_READY! !L_ST_SUFFIX_SRC!%C_RST%"
if exist "firmware_output\sourcebuilder\!SEL_ID!" set "S_OUT_S=%C_VAL%!L_FOUND! !L_ST_SUFFIX_OUT_S!%C_RST%"
if exist "firmware_output\imagebuilder\!SEL_ID!" set "S_OUT_I=%C_VAL%!L_FOUND! !L_ST_SUFFIX_OUT_I!%C_RST%"
echo  - !L_ST_CONF!:  %C_VAL%profiles\!SEL_CONF!%C_RST%
echo  - !L_ST_OVER!: !S_FILES!
echo  - !L_ST_IPK!:  !S_PACKS!
echo  - !L_ST_SRC!: !S_SRCS!
echo  - !L_ST_OUTS!:  !S_OUT_S!
echo  - !L_ST_OUTI!:   !S_OUT_I!
echo !L_SEPARATOR!
echo.
set "open_f=N"
set "enter_c=N"
echo %C_VAL%[!L_ACTION!]%C_RST% !L_OPEN_FILE! %C_VAL%!SEL_CONF!%C_RST% !L_IN_EDITOR!
set /p "open_f=!C_LBL!!L_OPEN_EXPL!!C_RST! "
set /p "enter_c=!C_LBL!!L_EDIT_SHELL_PROMPT!!C_RST! "


:: 1. Открываем файл конфигурации (всегда)
start notepad "profiles\!SEL_CONF!"

:: 2. Открываем папки ресурсов (если Y)
if /i "!open_f!"=="Y" (
    echo !L_START_EXPL!
    if exist "custom_files\!SEL_ID!" start explorer "custom_files\!SEL_ID!"
    if exist "custom_packages\!SEL_ID!" start explorer "custom_packages\!SEL_ID!"
    if exist "src_packages\!SEL_ID!" start explorer "src_packages\!SEL_ID!"
    if exist "firmware_output\sourcebuilder\!SEL_ID!" start explorer "firmware_output\sourcebuilder\!SEL_ID!"
    if exist "firmware_output\imagebuilder\!SEL_ID!" start explorer "firmware_output\imagebuilder\!SEL_ID!"
)

:: 3. Вход в контейнер (перепрыгиваем логику, если ответ N)
if /i not "!enter_c!"=="Y" goto EDIT_DONE

set "TARGET_VAL="
set "IS_LEGACY="
for /f "usebackq tokens=2 delims==" %%a in (`type "profiles\!SEL_CONF!" ^| findstr /R /C:"^ *!TARGET_VAR! *="`) do (
    set "VAL=%%a"
    set "VAL=!VAL:"=!"
    for /f "tokens=* delims= " %%b in ("!VAL!") do set "TARGET_VAL=%%b"
)

:: Безопасная проверка версии без конвейеров
if not "!TARGET_VAL:/19.=!" == "!TARGET_VAL!" set "IS_LEGACY=1"
if not "!TARGET_VAL:/18.=!" == "!TARGET_VAL!" set "IS_LEGACY=1"
if not "!TARGET_VAL:/17.=!" == "!TARGET_VAL!" set "IS_LEGACY=1"
if not "!TARGET_VAL:19.07=!" == "!TARGET_VAL!" set "IS_LEGACY=1"
if not "!TARGET_VAL:18.06=!" == "!TARGET_VAL!" set "IS_LEGACY=1"

:: Задаем обязательные переменные окружения, чтобы docker-compose смог смонтировать папки
set "SELECTED_CONF=!SEL_CONF!"
set "HOST_FILES_DIR=./custom_files/!SEL_ID!"

if "!BUILD_MODE!"=="SOURCE" (
    set "PROJ_NAME=srcbuild_!SEL_ID!"
    set "COMPOSE_ARG=system/docker-compose-src.yaml"
    if DEFINED IS_LEGACY (set "SERVICE_NAME=builder-src-oldwrt") else (set "SERVICE_NAME=builder-src-openwrt")
    set "HOST_OUTPUT_DIR=./firmware_output/sourcebuilder/!SEL_ID!"
    set "HOST_PKGS_DIR=./src_packages/!SEL_ID!"
    set "HOST_PATCHES_DIR=./custom_patches/!SEL_ID!"
) else (
    set "PROJ_NAME=build_!SEL_ID!"
    set "COMPOSE_ARG=system/docker-compose.yaml"
    if DEFINED IS_LEGACY (set "SERVICE_NAME=builder-oldwrt") else (set "SERVICE_NAME=builder-openwrt")
    set "HOST_OUTPUT_DIR=./firmware_output/imagebuilder/!SEL_ID!"
    set "HOST_PKGS_DIR=./custom_packages/!SEL_ID!"
)

echo.
echo !L_ENTER_CONTAINER! !C_VAL!!PROJ_NAME!!C_RST! [!C_LBL!!SERVICE_NAME!!C_RST!]
echo   !L_K_SHELL_H2!

:: Разделяем логику входа. Для SOURCE полностью имитируем окружение из src_builder.sh
if "!BUILD_MODE!"=="SOURCE" (
    set "COMPOSE_BASE_FILE=!COMPOSE_ARG!"
    call :RUN_COMPOSE -p !PROJ_NAME! run --rm -it !SERVICE_NAME! /bin/bash -c "if [ -d /home/build/openwrt/.git ] && [ x$(stat -c %%%%U /ccache 2>/dev/null) = xbuild ]; then echo '[INIT] Permissions OK'; else echo '[INIT] Fixing permissions...'; chown -R build:build /home/build/openwrt /ccache 2>/dev/null || true; fi && sudo -E -u build bash -c 'export HOME=/home/build; git config --global --add safe.directory \"*\"; cd /home/build/openwrt 2>/dev/null || cd /home/build; exec bash'"
) else (
    set "COMPOSE_BASE_FILE=!COMPOSE_ARG!"
    call :RUN_COMPOSE -p !PROJ_NAME! run --rm -it !SERVICE_NAME! /bin/bash
)

:EDIT_DONE
echo !L_FINISHED!
>nul 2>&1 <nul timeout /t 2 /nobreak
if defined CLI_CMD exit /b 0
goto MENU

:BUILD_ALL
call :CLEAR_MENU_SCREEN
if "%BUILD_MODE%"=="SOURCE" (
    echo.
    echo !L_WARN_MASS!
    if defined CLI_CMD exit /b 1
    pause
    goto MENU
)
if "!count!"=="0" (
    echo [ERROR] !L_PROFILES!: !L_EMPTY! 1>&2
    if defined CLI_CMD exit /b 1
    pause
    goto MENU
)
if defined CLI_CMD (
    echo.
    echo === !L_MASS_START! [%BUILD_MODE%] ===
)
if defined ROUTERFW_TEST_BUILD_STATUS (
    echo [TEST] Forcing build-all status: %ROUTERFW_TEST_BUILD_STATUS%
    if defined CLI_CMD exit /b %ROUTERFW_TEST_BUILD_STATUS%
    goto MENU
)
if not defined CLI_CMD (
    setlocal
    set "frame_title=!L_BUILD_QUEUE_TITLE!"
    set "frame_tail="
    set "frame_info="
    call :PRINT_MENU_FRAME
    set "ROUTERFW_QUEUE_COUNT=!count!"
    powershell -NoProfile -ExecutionPolicy Bypass -File "system\build_queue.ps1" -InteractiveMenu
    set "QUEUE_STATUS=!errorlevel!"
    rem 125 означает возврат пользователя до создания журналов и запуска воркеров.
    if not "!QUEUE_STATUS!"=="125" (
        if not "!QUEUE_STATUS!"=="0" (
            if defined NO_COLOR (
                echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! !QUEUE_STATUS!
            ) else (
                echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! !C_ERR!!QUEUE_STATUS!!C_RST!
            )
        )
        pause
    )
    endlocal
    goto MENU
)
set "ROUTERFW_BATCH_BAT=1"
set "OVERALL_STATUS=0"
set "SUCCESS_LIST="
set "FAILED_LIST="
for /L %%i in (1,1,%count%) do (
    set "CURRENT_CONF=!profile[%%i]!"
    call :BUILD_ROUTINE "!CURRENT_CONF!" <nul
    set "BUILD_STATUS=!errorlevel!"
    set "CURRENT_ID=!CURRENT_CONF:~0,-5!"
    if "!BUILD_STATUS!"=="0" (
        set "SUCCESS_LIST=!SUCCESS_LIST! !CURRENT_ID!"
    ) else (
        set "OVERALL_STATUS=1"
        set "FAILED_LIST=!FAILED_LIST! !CURRENT_ID!"
    )
    >nul 2>&1 <nul timeout /t 1 /nobreak
)
if defined SUCCESS_LIST echo [OK] Success:!SUCCESS_LIST!
if defined FAILED_LIST echo [FAIL] Failed:!FAILED_LIST!
if "%OVERALL_STATUS%"=="0" (
    echo !L_ALL_BUILDS_DONE!
) else (
    echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! 1
)
if defined CLI_CMD exit /b %OVERALL_STATUS%
pause
goto MENU

:SWITCH_MODE
if "%BUILD_MODE%"=="IMAGE" (
    set "BUILD_MODE=SOURCE"
) else (
    set "BUILD_MODE=IMAGE"
)
goto MENU

:: APK SCANNER SECTION
:APK_SCANNER_SELECTION
call :PACKAGE_SUMMARY_LABELS
call :SHOW_PROFILE_PICKER APK
set "s_choice="
set /p "s_choice=   !C_LBL!!L_APK_PROFILE_ID!: !C_RST!"
if "!s_choice!"=="0" goto MENU
if /i "!s_choice!"=="A" if !count! GTR 0 goto APK_SCAN_ALL
set "profile_input=!s_choice!"
call :MATCH_PROFILE_INDEX
if errorlevel 1 goto APK_SCANNER_SELECTION

set "SEL_CONF=!profile[%profile_index%]!"
set "SEL_ID=!SEL_CONF:~0,-5!"

:: Извлекаем SRC_ARCH из профиля
set "TMP_ARCH=unknown"
call :READ_PROFILE_ARCH "!SEL_CONF!" TMP_ARCH
call :CLEAR_MENU_SCREEN

echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:ROUTERFW_CONTAINER_RUNTIME='%CONTAINER_EXE%'; $env:ROUTERFW_APK_MENU_WAITS='1'; & 'system/apk_scanner.ps1' -ProfileID '!SEL_ID!' -TargetArch '!TMP_ARCH!' -Lang '!SYS_LANG!'"
if !ERRORLEVEL! NEQ 0 (
    echo.
    echo [!] !L_APK_WARN!
)
echo.
pause
goto MENU

:APK_SCAN_ALL
call :RUN_PACKAGE_PROFILES SCAN
call :PACKAGE_RESULTS_PAUSE
goto MENU

:RUN_PACKAGE_PROFILES
rem Массовая проверка не переименовывает APK и не читает ввод в дочерних скриптах.
setlocal EnableDelayedExpansion
call :PACKAGE_SUMMARY_LABELS
call :CLEAR_MENU_SCREEN
set "frame_title=!L_APK_SCAN_ALL!"
set "package_helper=system\apk_scanner.ps1"
if "%~1"=="IMPORT" (
    set "frame_title=!L_IMPORT_ALL!"
    set "package_helper=system\import_ipk.ps1"
)
set "frame_tail="
set "frame_info="
call :PRINT_MENU_FRAME
if not exist "!package_helper!" (
    echo !L_R_ERR! !package_helper! 1>&2
    endlocal
    exit /b 1
)
set "ROUTERFW_CONTAINER_RUNTIME=!CONTAINER_EXE!"
set "report_dir=tmp\package-summary-!RANDOM!-!RANDOM!-!RANDOM!"
mkdir "!report_dir!" 2>nul
if errorlevel 1 (
    echo !L_R_ERR!: tmp 1>&2
    endlocal
    exit /b 1
)
set /a scan_issues=0,total_found=0,total_done=0,total_skipped=0,total_issues=0,total_pending=0,empty=0,missing=0
set "problem_profiles="
set "done_label=!L_PKG_CHECKED!"
set "issues_label=!L_PKG_WARNINGS!"
if "%~1"=="IMPORT" (
    set "done_label=!L_PKG_IMPORTED!"
    set "issues_label=!L_PKG_ERRORS!"
)
for /L %%i in (1,1,!count!) do (
    set "ROUTERFW_PACKAGE_STATS=!CD!\!report_dir!\%%i.txt"
    set "scan_conf=!profile[%%i]!"
    set "scan_id=!scan_conf:~0,-5!"
    set "scan_arch="
    call :READ_PROFILE_ARCH "!scan_conf!" scan_arch
    if "%~1"=="IMPORT" (
        rem Импорт выполняется по одному профилю, с обычными подтверждениями.
        if defined scan_arch (
            powershell -NoProfile -ExecutionPolicy Bypass -File "!package_helper!" -ProfileID "!scan_id!" -TargetArch "!scan_arch!"
        ) else (
            powershell -NoProfile -ExecutionPolicy Bypass -File "!package_helper!" -ProfileID "!scan_id!"
        )
    ) else (
        if not defined scan_arch set "scan_arch=unknown"
        powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "!package_helper!" -ProfileID "!scan_id!" -TargetArch "!scan_arch!" -Lang "!SYS_LANG!" -CheckOnly <nul
    )
    set "child_rc=!errorlevel!"
    if not "!child_rc!"=="0" (
        set /a scan_issues+=1 >nul
        set "problem_profiles=!problem_profiles! !scan_id!"
    )
    rem Читаем числа, а не локализованные строки инструментов. Пустой отчёт не равен пустому профилю.
    set "has_report="
    if exist "!ROUTERFW_PACKAGE_STATS!" (
        rem Отчёт содержит ровно одну строку; повтор нельзя складывать как новый пакет.
        set /a report_rows=0
        for /f "usebackq delims=" %%R in ("!ROUTERFW_PACKAGE_STATS!") do set /a report_rows+=1
        if !report_rows! EQU 1 for /f "tokens=1-4" %%a in ('findstr /r /x /c:"[0-9][0-9]* [0-9][0-9]* [0-9][0-9]* [0-9][0-9]*" "!ROUTERFW_PACKAGE_STATS!"') do (
            set /a "pending=%%a-%%b-%%c" >nul
            if "%~1"=="IMPORT" set /a "pending-=%%d" >nul
            if !pending! GEQ 0 (
                set "has_report=1"
                set /a "total_found+=%%a,total_done+=%%b,total_skipped+=%%c,total_issues+=%%d,total_pending+=pending" >nul
                if "%%a"=="0" if "!child_rc!"=="0" set /a empty+=1 >nul
            )
        )
        del /q "!ROUTERFW_PACKAGE_STATS!" >nul 2>&1
    )
    if not defined has_report set /a missing+=1 >nul
)
set "scan_color=!C_GRY!"
set "missing_color=!C_GRY!"
set "issues_color=!C_GRY!"
set "pending_color=!C_GRY!"
if !scan_issues! GTR 0 set "scan_color=!C_KEY!"
if !missing! GTR 0 set "missing_color=!C_KEY!"
if !total_issues! GTR 0 set "issues_color=!C_KEY!"
if !total_pending! GTR 0 set "pending_color=!C_KEY!"
rem Сводка сканера продолжает журнал проверки, а не заменяет его на экране.
if "%~1"=="IMPORT" if not defined ROUTERFW_NO_CLS if defined ESC <nul set /p "=!ESC![H!ESC![2J"
echo.
set "frame_info=!frame_title!"
set "frame_title=!L_PKG_SUMMARY!"
call :PRINT_MENU_FRAME
echo.
echo    !C_LBL!!L_PKG_PROFILES!!C_RST!
echo      !L_APK_SCAN_ISSUES!: !scan_color!!scan_issues!/!count!!C_RST!
if defined problem_profiles echo        !C_KEY!!problem_profiles:~1!!C_RST!
echo      !L_PKG_EMPTY!: !C_GRY!!empty!!C_RST!    !L_PKG_MISSING!: !missing_color!!missing!!C_RST!
echo.
echo    !C_LBL!!L_PKG_PACKAGES!!C_RST!
echo      !L_PKG_FOUND!: !total_found!    !done_label!: !C_OK!!total_done!!C_RST!
if "%~1"=="IMPORT" echo      !L_PKG_SKIPPED!: !C_GRY!!total_skipped!!C_RST!
echo      !issues_label!: !issues_color!!total_issues!!C_RST!    !L_PKG_PENDING!: !pending_color!!total_pending!!C_RST!
echo.
set "details_heading="
for /L %%i in (1,1,!count!) do (
    set "detail_file=!report_dir!\%%i.txt.details"
    if exist "!detail_file!" (
        if not defined details_heading (
            echo    !C_LBL!!L_PKG_DETAILS!!C_RST!
            set "details_heading=1"
        )
        set "detail_profile=!profile[%%i]:~0,-5!"
        echo      !C_VAL!!detail_profile!!C_RST!
        rem TYPE печатает UTF-8 имена архивов как данные, без разбора их как команд.
        type "!detail_file!"
        echo.
        del /q "!detail_file!" >nul 2>&1
    )
)
rd "!report_dir!" 2>nul
endlocal
exit /b 0

:PACKAGE_SUMMARY_LABELS
rem Старый языковой файл из ранее распакованного релиза не должен оставлять одни цифры.
if /i "!SYS_LANG!"=="RU" (
    if not defined L_APK_SCAN_ALL set "L_APK_SCAN_ALL=Сканировать все профили (без изменений)"
    if not defined L_IMPORT_ALL set "L_IMPORT_ALL=Импортировать пакеты для всех профилей"
    if not defined L_APK_SCAN_ISSUES set "L_APK_SCAN_ISSUES=Профилей с предупреждениями или ошибками"
    if not defined L_PKG_SUMMARY set "L_PKG_SUMMARY=Итоги работы с пакетами"
    if not defined L_PKG_EMPTY set "L_PKG_EMPTY=Профилей без пакетов"
    if not defined L_PKG_MISSING set "L_PKG_MISSING=Профилей без отчёта"
    if not defined L_PKG_FOUND set "L_PKG_FOUND=Найдено пакетов"
    if not defined L_PKG_CHECKED set "L_PKG_CHECKED=Проверено"
    if not defined L_PKG_IMPORTED set "L_PKG_IMPORTED=Импортировано"
    if not defined L_PKG_SKIPPED set "L_PKG_SKIPPED=Пропущено"
    if not defined L_PKG_PENDING set "L_PKG_PENDING=Не обработано"
    if not defined L_PKG_WARNINGS set "L_PKG_WARNINGS=Предупреждений"
    if not defined L_PKG_ERRORS set "L_PKG_ERRORS=Ошибок пакетов"
    if not defined L_PKG_PROFILES set "L_PKG_PROFILES=Профили"
    if not defined L_PKG_PACKAGES set "L_PKG_PACKAGES=Пакеты"
    if not defined L_PKG_DETAILS set "L_PKG_DETAILS=По профилям"
) else (
    if not defined L_APK_SCAN_ALL set "L_APK_SCAN_ALL=Scan all profiles (read-only)"
    if not defined L_IMPORT_ALL set "L_IMPORT_ALL=Import packages for all profiles"
    if not defined L_APK_SCAN_ISSUES set "L_APK_SCAN_ISSUES=Profiles with warnings or errors"
    if not defined L_PKG_SUMMARY set "L_PKG_SUMMARY=Package operation summary"
    if not defined L_PKG_EMPTY set "L_PKG_EMPTY=Profiles without packages"
    if not defined L_PKG_MISSING set "L_PKG_MISSING=Profiles without a report"
    if not defined L_PKG_FOUND set "L_PKG_FOUND=Packages found"
    if not defined L_PKG_CHECKED set "L_PKG_CHECKED=Checked"
    if not defined L_PKG_IMPORTED set "L_PKG_IMPORTED=Imported"
    if not defined L_PKG_SKIPPED set "L_PKG_SKIPPED=Skipped"
    if not defined L_PKG_PENDING set "L_PKG_PENDING=Not processed"
    if not defined L_PKG_WARNINGS set "L_PKG_WARNINGS=Warnings"
    if not defined L_PKG_ERRORS set "L_PKG_ERRORS=Package errors"
    if not defined L_PKG_PROFILES set "L_PKG_PROFILES=Profiles"
    if not defined L_PKG_PACKAGES set "L_PKG_PACKAGES=Packages"
    if not defined L_PKG_DETAILS set "L_PKG_DETAILS=By profile"
)
exit /b 0

:PACKAGE_RESULTS_PAUSE
set "_package_continue="
set /p "_package_continue=   !C_LBL!!L_PRESS_ENTER! !C_RST!"
exit /b 0

:: IMPORT IPK SECTION
:IMPORT_IPK
call :PACKAGE_SUMMARY_LABELS
call :SHOW_PROFILE_PICKER IMPORT
set "i_choice="
set /p "i_choice=   !C_LBL!!L_PROFILE_NUMBER!: !C_RST!"

if "!i_choice!"=="0" goto MENU
if /i "!i_choice!"=="A" if !count! GTR 0 (
    call :RUN_PACKAGE_PROFILES IMPORT
    call :PACKAGE_RESULTS_PAUSE
    goto MENU
)
set "profile_input=!i_choice!"
call :MATCH_PROFILE_INDEX
if errorlevel 1 goto INVALID

set "SEL_CONF=!profile[%profile_index%]!"
set "SEL_ID=!profile[%profile_index%]:~0,-5!"

:: Извлекаем SRC_ARCH для строгой валидации
set "P_ARCH="
call :READ_PROFILE_ARCH "!SEL_CONF!" P_ARCH
call :CLEAR_MENU_SCREEN

echo.
if exist "system/import_ipk.ps1" (
    powershell -ExecutionPolicy Bypass -Command "$env:ROUTERFW_CONTAINER_RUNTIME='%CONTAINER_EXE%'; & 'system/import_ipk.ps1' -ProfileID '!SEL_ID!' -TargetArch '!P_ARCH!'"
    pause
) else (
    echo %C_KEY%!L_ERR_PS1_IPK!
    pause
)
goto MENU

:: =========================================================
::  NEW CLEANUP WIZARD (GRANULAR CONTROL)
:: =========================================================
:CLEAN_MENU
call :CLEAR_MENU_SCREEN
set "frame_title=!L_CLEAN_TITLE!"
set "frame_tail="
set "frame_info="
call :PRINT_MENU_FRAME
echo    !C_LBL!!L_CLEAN_TYPE!:!C_RST!
echo.

if "%BUILD_MODE%"=="SOURCE" goto VIEW_SRC_MENU

:VIEW_IMG_MENU
echo    !C_LBL![!C_KEY!1!C_LBL!] !L_CLEAN_IMG_SDK!!C_RST!
echo    !C_LBL![!C_KEY!2!C_LBL!] !L_CLEAN_IMG_IPK!!C_RST!
echo    !C_LBL![!C_KEY!3!C_LBL!] !L_CLEAN_FULL!!C_RST!
goto VIEW_COMMON

:VIEW_SRC_MENU
echo    !C_LBL![!C_KEY!1!C_LBL!] !L_CLEAN_SRC_SOFT!!C_RST!
echo    !C_LBL![!C_KEY!2!C_LBL!] !L_CLEAN_SRC_HARD!!C_RST!
echo    !C_LBL![!C_KEY!3!C_LBL!] !L_CLEAN_SRC_DL!!C_RST!
echo    !C_LBL![!C_KEY!4!C_LBL!] !L_CLEAN_SRC_CC!!C_RST!
echo    !C_LBL![!C_KEY!5!C_LBL!] !L_CLEAN_SRC_TMP!!C_RST!
echo    !C_LBL![!C_KEY!6!C_LBL!] !L_CLEAN_FULL!!C_RST!

:VIEW_COMMON
echo.
rem Пункт 9 оставляем информационным: глобальная очистка по-прежнему запрещена.
echo    !C_GRY![9] !L_GLOBAL_PRUNE_SAFE!!C_RST!
echo    !C_LBL![!C_KEY!0!C_LBL!] !L_BACK!!C_RST!
echo.
set "clean_choice="
set /p "clean_choice=   !C_LBL!!L_CHOICE!:!C_VAL! ⚡ !C_RST!"

if not defined clean_choice (
    if defined CLI_CMD exit /b 0
    goto CLEAN_MENU
)
if "!clean_choice!"=="0" (
    if defined CLI_CMD exit /b 0
    goto MENU
)
if "!clean_choice!"=="9" (
    echo.
    echo [WARN] !L_GLOBAL_PRUNE_SAFE!
    pause
    goto CLEAN_MENU
)

:: --- НАСТРОЙКА ПАРАМЕТРОВ ОЧИСТКИ ---
set "CLEAN_TYPE="
set "CLEAN_DESC="

if "%BUILD_MODE%"=="IMAGE" (
    if "!clean_choice!"=="1" (set "CLEAN_TYPE=IMG_SDK" & set "CLEAN_DESC=!L_CLEAN_IMG_SDK!")
    if "!clean_choice!"=="2" (set "CLEAN_TYPE=IMG_IPK" & set "CLEAN_DESC=!L_CLEAN_IMG_IPK!")
    if "!clean_choice!"=="3" (set "CLEAN_TYPE=IMG_ALL" & set "CLEAN_DESC=!L_CLEAN_FULL!")
)

if "%BUILD_MODE%"=="SOURCE" (
    if "!clean_choice!"=="1" (set "CLEAN_TYPE=SRC_SOFT" & set "CLEAN_DESC=!L_CLEAN_SRC_SOFT!")
    if "!clean_choice!"=="2" (set "CLEAN_TYPE=SRC_WORK" & set "CLEAN_DESC=!L_CLEAN_SRC_HARD!")
    if "!clean_choice!"=="3" (set "CLEAN_TYPE=SRC_DL" & set "CLEAN_DESC=!L_CLEAN_SRC_DL!")
    if "!clean_choice!"=="4" (set "CLEAN_TYPE=SRC_CCACHE" & set "CLEAN_DESC=!L_CLEAN_SRC_CC!")
    if "!clean_choice!"=="5" (set "CLEAN_TYPE=SRC_TMP" & set "CLEAN_DESC=!L_CLEAN_SRC_TMP!")
    if "!clean_choice!"=="6" (set "CLEAN_TYPE=SRC_ALL" & set "CLEAN_DESC=!L_CLEAN_FULL!")
)

if "%CLEAN_TYPE%"=="" goto INVALID
goto SELECT_PROFILE_FOR_CLEAN

:: =========================================================
::  ВЫБОР ПРОФИЛЯ ДЛЯ ОЧИСТКИ
:: =========================================================
:SELECT_PROFILE_FOR_CLEAN
set "CLEAN_TARGET_ALL="
call :SHOW_PROFILE_PICKER CLEAN
set "p_choice="
set /p "p_choice=   !C_LBL!!L_PROFILE_NUMBER!: !C_RST!"
if not defined p_choice goto CLEAN_MENU
if /i "!p_choice!"=="0" goto CLEAN_MENU
if /i "!p_choice!"=="A" (
    if "!CLEAN_TYPE!"=="SRC_SOFT" goto CLEAN_SINGLE_PROFILE_ONLY
    if "!CLEAN_TYPE!"=="SRC_TMP" goto CLEAN_SINGLE_PROFILE_ONLY
    set "TARGET_PROFILE_ID=ALL"
    set "TARGET_PROFILE_NAME=!L_CLEAN_ALL_PROF!"
    set "CLEAN_TARGET_ALL=1"
    goto CONFIRM_CLEAN
)

rem Match only an index actually printed above. Never evaluate input as arithmetic.
set "SELECTED_CONF="
for /L %%i in (1,1,%count%) do if "%%i"=="!p_choice!" set "SELECTED_CONF=!profile[%%i]!"
if not defined SELECTED_CONF goto SELECT_PROFILE_FOR_CLEAN
call :VALIDATE_SELECTED_CONF
if errorlevel 1 goto CLEAN_MENU
set "TARGET_PROFILE_NAME=!SELECTED_CONF!"
set "TARGET_PROFILE_ID=!selected_id!"
goto CONFIRM_CLEAN

:CLEAN_SINGLE_PROFILE_ONLY
echo !L_CLEAN_SOFT_ALL_ERR!
echo !L_CLEAN_SOFT_ALL_HINT!
if defined CLI_CLEAN_YES exit /b 1
pause
goto SELECT_PROFILE_FOR_CLEAN

:CONFIRM_CLEAN
if not defined TARGET_PROFILE_ID goto CLEAN_OUTPUT_ERROR
if /i "!TARGET_PROFILE_ID!"=="ALL" if not "!CLEAN_TARGET_ALL!"=="1" goto CLEAN_OUTPUT_ERROR
if not defined CLI_CMD (
    call :CLEAR_MENU_SCREEN
    set "frame_title=!L_CLEAN_HEADER!"
    set "frame_tail="
    set "frame_info="
    call :PRINT_MENU_FRAME
)
echo.
if "!CLEAN_TARGET_ALL!"=="1" if not defined ROUTERFW_NO_CLS color 0C
echo !L_CLEAN_CONFIRM_SEL!: !CLEAN_DESC!
echo !L_P_TARGET!:    !TARGET_PROFILE_NAME!
set "CLEAN_RESET_MODE="
if "!CLEAN_TYPE!"=="IMG_ALL" (
    set "CLEAN_RESET_MODE=imagebuilder"
    echo !L_CLEAN_VOLUMES!: imagebuilder-cache, ipk-cache
)
if "!CLEAN_TYPE!"=="SRC_ALL" (
    set "CLEAN_RESET_MODE=sourcebuilder"
    echo !L_CLEAN_VOLUMES!: src-workdir, src-dl-cache, src-ccache
)
if defined CLEAN_RESET_MODE (
    set "CLEAN_OUTPUT_TARGET=!TARGET_PROFILE_ID!"
    if "!CLEAN_TARGET_ALL!"=="1" set "CLEAN_OUTPUT_TARGET=*"
    echo !L_CLEAN_OUTPUT!: firmware_output/!CLEAN_RESET_MODE!/!CLEAN_OUTPUT_TARGET!
    if "!CLEAN_RESET_MODE!"=="sourcebuilder" echo !L_CLEAN_OUTPUT_SOURCE_NOTE!
) else if not defined CLI_CLEAN_YES (
    echo !L_CLEAN_OUTPUT_KEPT!: firmware_output
)
if not defined CLI_CLEAN_YES echo !L_CLEAN_PRESERVED!
echo.
if "!CLEAN_TARGET_ALL!"=="1" echo !C_ERR!!L_CLEAN_CONFIRM_WARN!!C_RST!
echo.
if defined CLI_CLEAN_YES (
    set "confirm=YES"
) else (
    set "confirm="
    set /p confirm="!L_CONFIRM_YES!: "
)

:: Если нажали Enter или ввели не YES - отмена
if /i not "!confirm!"=="YES" (
    echo !L_CLEAN_CANCELLED!
    pause
    goto CLEAN_MENU
)
if defined CLEAN_RESET_MODE (
    call :FULL_RESET_OUTPUT -CheckOnly
    if errorlevel 1 goto CLEAN_OUTPUT_ERROR
)
if not defined ROUTERFW_NO_CLS color 0E
echo.
echo !L_CLEAN_RUN!

:: === МАРШРУТИЗАЦИЯ ВЫПОЛНЕНИЯ ===
if "%CLEAN_TYPE%"=="SRC_SOFT" goto EXEC_SRC_SOFT
if "%CLEAN_TYPE%"=="SRC_WORK" goto EXEC_SRC_WORK
if "%CLEAN_TYPE%"=="SRC_DL"   goto EXEC_SRC_DL
if "%CLEAN_TYPE%"=="SRC_CCACHE" goto EXEC_SRC_CCACHE
if "%CLEAN_TYPE%"=="SRC_TMP"    goto EXEC_SRC_TMP
if "%CLEAN_TYPE%"=="SRC_ALL"  goto EXEC_SRC_ALL
if "%CLEAN_TYPE%"=="IMG_SDK"  goto EXEC_IMG_SDK
if "%CLEAN_TYPE%"=="IMG_IPK"  goto EXEC_IMG_IPK
if "%CLEAN_TYPE%"=="IMG_ALL"  goto EXEC_IMG_ALL
goto CLEAN_MENU

:: =========================================================
::  ИСПОЛНИТЕЛЬНЫЕ БЛОКИ (EXECUTION) - REFACTORED
:: =========================================================

:FULL_RESET_OUTPUT
powershell -NoProfile -ExecutionPolicy Bypass -File "system\cleanup_output.ps1" %~1
exit /b %errorlevel%

:CLEAN_OUTPUT_ERROR
echo !L_CLEAN_OUTPUT_FAILED! 1>&2
if defined CLI_CLEAN_YES exit /b 1
pause
goto CLEAN_MENU

rem Runtime cleanup only trusts exact Compose project labels and exact volume names.
:CLEAN_RUNTIME_ERROR
echo !L_CLEAN_RUNTIME_FAILED! 1>&2
if defined CLI_CLEAN_YES exit /b 1
pause
goto CLEAN_MENU

:CLEAN_RUNTIME_TARGETS
if not "!CLEAN_TARGET_ALL!"=="1" (
    set "CLEAN_PROFILE=!TARGET_PROFILE_ID!"
    call :CLEAN_RUNTIME_PROJECT
    exit /b !errorlevel!
)
rem Do not enumerate similarly named projects from other worktrees or modes.
for /L %%i in (1,1,!count!) do (
    set "CLEAN_PROFILE=!profile[%%i]!"
    if defined CLEAN_PROFILE (
        set "CLEAN_PROFILE=!CLEAN_PROFILE:~0,-5!"
        if /i not "!CLEAN_PROFILE!"=="ALL" (
            call :CLEAN_RUNTIME_PROJECT
            if errorlevel 1 exit /b 1
        )
    )
)
exit /b 0

:CLEAN_RUNTIME_PROJECT
set "SAFE_TOKEN=!CLEAN_PROFILE!"
call :IS_SAFE_PROFILE_TOKEN
if errorlevel 1 exit /b 1
set "CLEAN_COMPOSE_PROJECT="
if "!BUILD_MODE!"=="SOURCE" set "CLEAN_COMPOSE_PROJECT=srcbuild_!CLEAN_PROFILE!"
if "!BUILD_MODE!"=="IMAGE" set "CLEAN_COMPOSE_PROJECT=build_!CLEAN_PROFILE!"
if not defined CLEAN_COMPOSE_PROJECT exit /b 1
powershell -NoProfile -Command ^
    "$ErrorActionPreference='Stop'; function Runtime([string[]]$a) { $result=@(& $env:CONTAINER_EXE @a); if ($LASTEXITCODE -ne 0) { throw ('CLEAN_RUNTIME_COMMAND_FAILED: '+($a -join ' ')) }; $result }; try { " ^
    "$project=$env:CLEAN_COMPOSE_PROJECT; $labels=@('com.docker.compose.project'); if ([IO.Path]::GetFileNameWithoutExtension($env:CONTAINER_EXE) -eq 'podman') { $labels += 'io.podman.compose.project' }; " ^
    "$ids=@(); $owned=@(); $all=@(Runtime @('volume','ls','-q')); foreach ($key in $labels) { $filter='label='+$key+'='+$project; $ids+=@(Runtime @('ps','-aq','--filter',$filter)); $owned+=@(Runtime @('volume','ls','-q','--filter',$filter)) }; " ^
    "$expected=@($env:CLEAN_VOLUME_TAGS.Split(' ') | ForEach-Object { $project+'_'+$_ }); $volumes=@(); foreach ($v in $expected) { if ($all -ccontains $v) { if ($owned -cnotcontains $v) { throw ('CLEAN_VOLUME_OWNERSHIP_UNKNOWN: '+$env:L_CLEAN_UNOWNED_VOLUME+' '+$v) }; $volumes+=$v } }; " ^
    "$ids=@($ids | Sort-Object -Unique); foreach ($id in $ids) { if ($id -cnotmatch '^[a-f0-9]{12,64}$') { throw 'CLEAN_INVALID_CONTAINER_ID' } }; " ^
    "if ($ids.Count) { [Console]::WriteLine('  '+$env:L_LOCK_REL+' '+$env:CLEAN_PROFILE) }; foreach ($id in $ids) { Runtime @('rm','-f',$id) | Out-Null; [Console]::WriteLine('  '+$id) }; " ^
    "if ($volumes.Count) { [Console]::WriteLine('  '+$env:L_VOL_SEARCH_PROF+' '+$env:CLEAN_PROFILE) }; foreach ($v in $volumes) { Runtime @('volume','rm',$v) | Out-Null; [Console]::WriteLine('  '+$env:L_VOL_DEL+' '+$v) }; " ^
    "if (-not ($ids.Count -or $volumes.Count)) { [Console]::WriteLine('  '+$env:CLEAN_PROFILE+': '+$env:L_R_NOTHING) }; exit 0 " ^
    "} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }"
exit /b %errorlevel%

:EXEC_SRC_SOFT
if "%TARGET_PROFILE_ID%"=="ALL" goto CLEAN_SINGLE_PROFILE_ONLY
echo !L_CLEAN_START_CONTAINER!
set "SELECTED_CONF=%TARGET_PROFILE_NAME%"
set "HOST_FILES_DIR=./custom_files/%TARGET_PROFILE_ID%"
set "HOST_PKGS_DIR=./src_packages/%TARGET_PROFILE_ID%"
set "HOST_PATCHES_DIR=./custom_patches/%TARGET_PROFILE_ID%"
set "HOST_OUTPUT_DIR=./firmware_output/sourcebuilder/%TARGET_PROFILE_ID%"
set "PROJ_NAME=srcbuild_%TARGET_PROFILE_ID%"
set "COMPOSE_BASE_FILE=system/docker-compose-src.yaml"
call :RUN_COMPOSE -p %PROJ_NAME% run --rm -e "ROUTERFW_CLEAN_MISSING=!L_CLEAN_MAKEFILE_MISSING!" builder-src-openwrt /bin/bash -c "cd /home/build/openwrt && if [ -f Makefile ]; then make clean; else echo \"$ROUTERFW_CLEAN_MISSING\" >&2; exit 1; fi"
if errorlevel 1 goto CLEAN_RUNTIME_ERROR
goto CLEAN_RUNTIME_DONE

:EXEC_SRC_WORK
set "CLEAN_VOLUME_TAGS=src-workdir"
set "CLEAN_RUNTIME_DONE_TEXT=!L_CLEAN_DONE_WORK!"
goto CLEAN_VOLUMES_ONLY

:EXEC_SRC_DL
set "CLEAN_VOLUME_TAGS=src-dl-cache"
set "CLEAN_RUNTIME_DONE_TEXT=!L_CLEAN_DONE_DL!"
goto CLEAN_VOLUMES_ONLY

:EXEC_SRC_CCACHE
set "CLEAN_VOLUME_TAGS=src-ccache"
set "CLEAN_RUNTIME_DONE_TEXT=!L_CLEAN_DONE_CC!"
goto CLEAN_VOLUMES_ONLY

:EXEC_SRC_TMP
if "%TARGET_PROFILE_ID%"=="ALL" goto CLEAN_SINGLE_PROFILE_ONLY
echo !L_CLEAN_START_CONTAINER!
set "SELECTED_CONF=%TARGET_PROFILE_NAME%"
set "HOST_FILES_DIR=./custom_files/%TARGET_PROFILE_ID%"
set "HOST_PKGS_DIR=./src_packages/%TARGET_PROFILE_ID%"
set "HOST_PATCHES_DIR=./custom_patches/%TARGET_PROFILE_ID%"
set "HOST_OUTPUT_DIR=./firmware_output/sourcebuilder/%TARGET_PROFILE_ID%"
set "PROJ_NAME=srcbuild_%TARGET_PROFILE_ID%"
set "COMPOSE_BASE_FILE=system/docker-compose-src.yaml"
call :RUN_COMPOSE -p %PROJ_NAME% run --rm builder-src-openwrt /bin/bash -c "cd /home/build/openwrt && rm -rf tmp/"
if errorlevel 1 goto CLEAN_RUNTIME_ERROR
goto CLEAN_RUNTIME_DONE

:EXEC_SRC_ALL
echo !L_CLEAN_FULL_RESET! SourceBuilder !C_VAL!!TARGET_PROFILE_NAME!!C_RST!
set "CLEAN_VOLUME_TAGS=src-workdir src-dl-cache src-ccache"
goto CLEAN_FULL_RESET

:EXEC_IMG_SDK
set "CLEAN_VOLUME_TAGS=imagebuilder-cache"
set "CLEAN_RUNTIME_DONE_TEXT=!L_CLEAN_DONE_SDK!"
goto CLEAN_VOLUMES_ONLY

:EXEC_IMG_IPK
set "CLEAN_VOLUME_TAGS=ipk-cache"
set "CLEAN_RUNTIME_DONE_TEXT=!L_CLEAN_DONE_IPK!"
goto CLEAN_VOLUMES_ONLY

:EXEC_IMG_ALL
echo !L_CLEAN_FULL_RESET! ImageBuilder !C_VAL!!TARGET_PROFILE_NAME!!C_RST!
set "CLEAN_VOLUME_TAGS=imagebuilder-cache ipk-cache"
goto CLEAN_FULL_RESET

:CLEAN_VOLUMES_ONLY
call :CLEAN_RUNTIME_TARGETS
if errorlevel 1 goto CLEAN_RUNTIME_ERROR
echo !CLEAN_RUNTIME_DONE_TEXT!
goto CLEAN_RUNTIME_DONE

:CLEAN_FULL_RESET
call :CLEAN_RUNTIME_TARGETS
if errorlevel 1 goto CLEAN_RUNTIME_ERROR
call :FULL_RESET_OUTPUT
if errorlevel 1 goto CLEAN_OUTPUT_ERROR
rem После сброса остаёмся в меню очистки. Обновляем M/OI/OS только в затронутых
rem строках снимка, не меняя состав списка и номера профилей.
if not defined CLI_CMD if not defined CLI_CLEAN_YES (
    for /L %%i in (1,1,!count!) do for %%P in ("!profile[%%i]!") do (
        if "!CLEAN_TARGET_ALL!"=="1" (
            call :PRINT_PROFILE_ROW "%%~nxP" "%%~nP" %%i >nul
        ) else if /i "%%~nP"=="!TARGET_PROFILE_ID!" (
            call :PRINT_PROFILE_ROW "%%~nxP" "%%~nP" %%i >nul
        )
    )
)
echo !L_CLEAN_FULL_DONE!

:CLEAN_RUNTIME_DONE
if defined CLI_CLEAN_YES exit /b 0
pause
goto CLEAN_MENU

:WIZARD
call :CLEAR_MENU_SCREEN
set "MENU_SEP============================================================"
echo %C_KEY%!MENU_SEP!%C_RST%
echo  !L_WIZ_START!
echo %C_KEY%!MENU_SEP!%C_RST%
echo.
set "HELPER_STATUS=1"
if exist "system/create_profile.ps1" (
    powershell -ExecutionPolicy Bypass -File "system/create_profile.ps1"
    set "HELPER_STATUS=!errorlevel!"
    if "!HELPER_STATUS!"=="0" (
        echo !L_FINISHED!
    ) else (
        echo !L_EXIT_CODE_LABEL! !HELPER_STATUS!
    )
) else (
    echo !L_ERR_WIZ!
)
if defined CLI_CMD exit /b !HELPER_STATUS!
pause
goto MENU

:INVALID
echo !L_ERR_INPUT!
if defined CLI_CMD exit /b 1
rem Ошибка и меню читают ввод построчно, чтобы Enter не оставлял байты в stdin.
set "invalid_continue="
set /p "invalid_continue=!C_LBL!!L_PRESS_ENTER! !C_RST!"
goto MENU

:: =========================================================
::  CLI DISPATCH (command-line mode)
:: =========================================================
:CLI_DISPATCH
if "%CLI_CMD%"=="HELP" goto CLI_HELP
if "%CLI_CMD%"=="STATE" goto CLI_STATE
if "%CLI_CMD%"=="WIZARD" goto WIZARD
if "%CLI_CMD%"=="BUILD_ALL" if "%BUILD_MODE%"=="SOURCE" goto CLI_BUILD_ALL_DENIED
if "%CLI_CMD%"=="BUILD_ALL" goto BUILD_ALL
if "%CLI_CMD%"=="BUILD" goto CLI_BUILD
if "%CLI_CMD%"=="EDIT" goto CLI_EDIT
if "%CLI_CMD%"=="MENUCONFIG" goto CLI_MENUCONFIG
if "%CLI_CMD%"=="IMPORT" goto CLI_IMPORT
if "%CLI_CMD%"=="CLEAN" goto CLI_CLEAN
if "%CLI_CMD%"=="CHECKSUM_ALL" goto CLI_CHECKSUM_ALL
if "%CLI_CMD%"=="CHECKSUM" goto CLI_CHECKSUM
if "%CLI_CMD%"=="CHECKSUM_CLEAR" goto CLI_CHECKSUM_CLEAR
echo !L_CLI_ERR_UNKNOWN_CMD!!CLI_CMD!!C_RST!
exit /b 1

:CLI_BUILD_ALL_DENIED
:: CLI must reject SOURCE mass builds with nonzero status, not return to menu.
echo !L_WARN_MASS!
exit /b 1

:CLI_HELP
echo.
echo !C_LBL!!L_CLI_HELP_VER!!VER_NUM! !L_CLI_HELP_HEAD!!C_RST!
echo.
echo !C_GRY!!L_CLI_LANG_KEY!!C_RST!
echo !C_GRY!!L_CLI_RUNTIME_KEY!!C_RST!
echo !C_GRY!!L_CLI_MODE_PREFIX!!C_RST!
echo.
echo   build, b                      ^<id^>                 !L_CLI_DESC_BUILD!
echo   build-all, a, all, build_all                         !L_CLI_DESC_BUILD_ALL!
echo   edit, e                       [id]                   !L_CLI_DESC_EDIT!
echo   menuconfig, k                 ^<id^>                 !L_CLI_DESC_MENUCONFIG!
echo   import, i                     ^<id^>                 !L_CLI_DESC_IMPORT!
echo   wizard, w                                            !L_CLI_DESC_WIZARD!
echo   clean, c                      [1-6/1-3] [id/All]     !L_CLI_DESC_CLEAN!
echo   state, s                                             !L_CLI_DESC_STATE!
echo   check-all                                            !L_CLI_DESC_CHKSUM_ALL!
echo   check-clear                   [id/All]               !L_CLI_DESC_CHKSUM_CLEAR!
echo   check                         ^<id^>                 !L_CLI_DESC_CHKSUM!
echo   help, -h, --help                                     !L_CLI_DESC_HELP!
echo.
echo !C_GRY!!L_CLI_HELP_FOOT!!C_RST!
echo !C_GRY!!L_CLI_USAGE_HEAD!!C_RST!
echo !L_CLI_USAGE_1!
echo !L_CLI_USAGE_2!
echo !L_CLI_USAGE_3!
echo !L_CLI_USAGE_4!
echo !L_CLI_USAGE_5!
echo !L_CLI_IB_SRC_HEAD!
echo   !L_CLI_IB_SRC_1!
echo   !L_CLI_IB_SRC_2!
echo   !L_CLI_IB_SRC_3!
echo   !L_CLI_IB_SRC_4!
echo.
exit /b 0

:CLI_STATE
echo.
echo !C_LBL!!L_ANALYSIS!!C_RST!
echo.
:: One embedded PowerShell scan replaces repeated recursive CMD scans.
set "state_idx=0"
for /f "usebackq tokens=1-3 delims=|" %%A in (`powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$lines=[IO.File]::ReadAllLines('_Builder.bat'); $body=[Collections.Generic.List[string]]::new(); $copy=$false; foreach($line in $lines){if($line -eq '::PSPROFILESTATE:BEGIN'){$copy=$true;continue};if($line -eq '::PSPROFILESTATE:END'){break};if($copy){$body.Add($line.Substring(17))}};if(-not $body.Count){exit 2};& ([ScriptBlock]::Create(($body -join [Environment]::NewLine))) -Root '.'"`) do (
    set /a state_idx+=1 >nul
    set "p_id=%%A"
    set "this_arch=%%B"
    set "state_flags=%%C"
    for %%I in (!state_idx!) do set "expected_id=!profile[%%I]:~0,-5!"
    if /i not "!p_id!"=="!expected_id!" (
        echo [STATE] Profile enumeration mismatch: !p_id! / !expected_id! 1>&2
        exit /b 1
    )
    if not "!state_flags:~7,1!"=="1" if not "!state_flags:~7,1!"=="0" (
        echo [STATE] Invalid state record for !p_id! 1>&2
        exit /b 1
    )
    set "st_f=!C_GRY!·!C_RST!" & if "!state_flags:~0,1!"=="1" set "st_f=!C_GRY!F!C_RST!"
    set "st_p=!C_GRY!·!C_RST!" & if "!state_flags:~1,1!"=="1" set "st_p=!C_KEY!P!C_RST!"
    set "st_s=!C_GRY!·!C_RST!" & if "!state_flags:~2,1!"=="1" set "st_s=!C_VAL!S!C_RST!"
    set "st_m=!C_GRY!·!C_RST!" & if "!state_flags:~3,1!"=="1" set "st_m=!C_ERR!M!C_RST!"
    set "st_h=!C_GRY!·!C_RST!" & if "!state_flags:~4,1!"=="1" set "st_h=!C_LBL!H!C_RST!"
    set "st_pt=!C_GRY!·!C_RST!" & if "!state_flags:~5,1!"=="1" set "st_pt=!C_GRY!X!C_RST!"
    set "st_oi=!C_GRY!··!C_RST!" & if "!state_flags:~6,1!"=="1" set "st_oi=!C_VAL!OI!C_RST!"
    set "st_os=!C_GRY!··!C_RST!" & if "!state_flags:~7,1!"=="1" set "st_os=!C_VAL!OS!C_RST!"
    set "id_pad=!state_idx!" & if !state_idx! LSS 10 set "id_pad= !state_idx!"
    set "tmp_name=!p_id!                                             " & set "n_name=!tmp_name:~0,45!"
    set "tmp_arch=!this_arch!                    " & set "n_arch=!tmp_arch:~0,20!"
    echo    !C_GRY![!C_KEY!!id_pad!!C_GRY!]!C_RST! !n_name! !C_LBL!!n_arch!!C_RST! !C_GRY![!st_f!!st_p!!st_s!!st_m!!st_h!!st_pt! !C_RST!^|!C_GRY! !st_oi! !st_os!]!C_RST!
)
if not "!state_idx!"=="%count%" (
    echo [STATE] Incomplete profile state scan: !state_idx!/%count% 1>&2
    exit /b 1
)
echo    !C_GRY!────────────────────────────────────────────────────────────────────────────────────────────────────────────!C_RST!
echo    !L_LEGEND_IND!
echo    !C_GRY!!L_LEGEND_TEXT!!C_RST!
echo.
exit /b 0

:: --- Checksum (MD5) — формат как в unpacker ---
:ADD_CHECKSUM_TO_FILE
set "CHK_FILE=%~1"
if not exist "!CHK_FILE!" exit /b 1
set "WAS_CHANGED=0"

:: Файлы для временных операций
set "CHK_STAGED=%TEMP%\builder_chk_new_%RANDOM%.tmp"
set "CHK_OLD_VAL=%TEMP%\builder_chk_old_%RANDOM%.tmp"

set "CHK_PATH=!CHK_FILE:\=\\!"

:: PowerShell делает всю грязную работу:
:: 1. Читает файл.
:: 2. Ищет старый хэш (RegEx) и сохраняет его в CHK_OLD_VAL.
:: 3. Чистит контент от строки с хэшем и сохраняет в CHK_STAGED.
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$path='!CHK_PATH!'; $staged='!CHK_STAGED:\=\\!'; $oldValFile='!CHK_OLD_VAL:\=\\!'; $isPs1=[bool]($path -match '\.ps1$'); $enc=[System.Text.UTF8Encoding]::new($isPs1); $content=[IO.File]::ReadAllText($path,$enc).TrimEnd([char]13,[char]10); $eol=if($isPs1 -or $content -match \"`r`n\"){\"`r`n\"}else{\"`n\"}; $lines=@($content -split \"`r?`n\"); $oldHash=''; while($lines.Count -gt 0){$last=($lines[-1] -replace \"`r$\",''); if([string]::IsNullOrWhiteSpace($last)){if($lines.Count -gt 1){$lines=@($lines[0..($lines.Count-2)])}else{$lines=@()}}elseif($last -match '\A\s*(?:::|#)?\s*checksum:MD5=([0-9a-fA-F]{32})\s*\z'){$oldHash=$matches[1]; if($lines.Count -gt 1){$lines=@($lines[0..($lines.Count-2)])}else{$lines=@()}; if($lines.Count -gt 0 -and [string]::IsNullOrWhiteSpace(($lines[-1] -replace \"`r$\",''))){if($lines.Count -gt 1){$lines=@($lines[0..($lines.Count-2)])}else{$lines=@()}}}else{break}}; if($oldHash){[IO.File]::WriteAllText($oldValFile, $oldHash.ToLower().Trim())}; $cleaned=($lines -join $eol)+$eol; [IO.File]::WriteAllText($staged,$cleaned,$enc)" >nul 2>&1

if errorlevel 1 goto CHECKSUM_STAGE_FAILED
if not exist "!CHK_STAGED!" goto CHECKSUM_STAGE_FAILED

:: 1. Читаем СТАРЫЙ хэш (если PowerShell его нашел)
set "OLD_HASH="
if exist "!CHK_OLD_VAL!" (
    set /p OLD_HASH=<"!CHK_OLD_VAL!"
    del /q "!CHK_OLD_VAL!" 2>nul
)

:: Локальный .NET MD5 не зависит от языка certutil или набора модулей PS.
set "CHK_HASH="
for /f "usebackq delims=" %%H in (`powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $md5=[Security.Cryptography.MD5]::Create(); $src=[IO.File]::OpenRead($env:CHK_STAGED); try { [BitConverter]::ToString($md5.ComputeHash($src)).Replace('-','').ToLowerInvariant() } finally { $src.Dispose(); $md5.Dispose() }"`) do set "CHK_HASH=%%H"
if "!CHK_HASH:~31,1!"=="" goto CHECKSUM_STAGE_FAILED
if not "!CHK_HASH:~32!"=="" goto CHECKSUM_STAGE_FAILED
for /f "delims=0123456789abcdef" %%H in ("!CHK_HASH!") do goto CHECKSUM_STAGE_FAILED

:: 3. СРАВНЕНИЕ
set "STATUS_MSG="
if defined OLD_HASH (
    if not "!OLD_HASH!"=="!CHK_HASH!" (
        set "STATUS_MSG= !C_VAL!!L_CHKSUM_CHANGED_MARK!!C_RST!"
        set "WAS_CHANGED=1"
    )
) else (
    :: Если хэша раньше не было, считаем это изменением (или новым добавлением)
    set "STATUS_MSG= !C_KEY!!L_CHKSUM_NEW_MARK!!C_RST!"
    set "WAS_CHANGED=1"
)

:: 4. Запись в файл
set "CHK_PREFIX=#"
for %%F in ("!CHK_FILE!") do set "CHK_EXT=%%~xF"
if /i "!CHK_EXT!"==".bat" set "CHK_PREFIX=::"
if /i "!CHK_EXT!"==".cmd" set "CHK_PREFIX=::"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$staged='!CHK_STAGED:\=\\!'; $enc=[System.Text.UTF8Encoding]::new($false); $hash='!CHK_HASH!'; $prefix='!CHK_PREFIX!'; $line=$prefix+\" checksum:MD5=\"+$hash; [IO.File]::AppendAllText($staged,$line,$enc)" >nul 2>&1

if errorlevel 1 goto CHECKSUM_STAGE_FAILED
copy /y "!CHK_STAGED!" "!CHK_FILE!" >nul
if errorlevel 1 (
    del /q "!CHK_STAGED!" 2>nul
    exit /b 1
)
del /q "!CHK_STAGED!" 2>nul

echo   %C_GRY%-%C_RST% !L_CHKSUM_FILE! %C_VAL%!CHK_FILE!%C_RST% %C_GRY%MD5=%C_KEY%!CHK_HASH!%C_RST%!STATUS_MSG!
exit /b 0

:CLEAR_CHECKSUM_FROM_FILE
set "CHK_FILE=%~1"
if not exist "!CHK_FILE!" exit /b 1
set "CHK_STAGED=%TEMP%\builder_chksum_clear_%RANDOM%.tmp"
set "CHK_PATH=!CHK_FILE:\=\\!"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$path='!CHK_PATH!'; $staged='!CHK_STAGED:\=\\!'; $isPs1=[bool]($path -match '\.ps1$'); $enc=[System.Text.UTF8Encoding]::new($isPs1); $content=[IO.File]::ReadAllText($path,$enc).TrimEnd([char]13,[char]10); $eol=if($isPs1 -or $content -match \"`r`n\"){\"`r`n\"}else{\"`n\"}; $lines=@($content -split \"`r?`n\"); while($lines.Count -gt 0){$last=($lines[-1] -replace \"`r$\",''); if([string]::IsNullOrWhiteSpace($last)){if($lines.Count -gt 1){$lines=@($lines[0..($lines.Count-2)])}else{$lines=@()}}elseif($last -match '\A\s*(?:::|#)?\s*checksum:MD5=[0-9a-fA-F]{32}\s*\z'){if($lines.Count -gt 1){$lines=@($lines[0..($lines.Count-2)])}else{$lines=@()}; if($lines.Count -gt 0 -and [string]::IsNullOrWhiteSpace(($lines[-1] -replace \"`r$\",''))){if($lines.Count -gt 1){$lines=@($lines[0..($lines.Count-2)])}else{$lines=@()}}}else{break}}; $cleaned=($lines -join $eol)+$eol; [IO.File]::WriteAllText($staged,$cleaned,$enc)" >nul 2>&1
if errorlevel 1 goto CHECKSUM_STAGE_FAILED
if not exist "!CHK_STAGED!" goto CHECKSUM_STAGE_FAILED
copy /y "!CHK_STAGED!" "!CHK_FILE!" >nul
if errorlevel 1 (
    del /q "!CHK_STAGED!" 2>nul
    exit /b 1
)
del /q "!CHK_STAGED!" 2>nul
echo   %C_GRY%-%C_RST% !L_CHKSUM_FILE! %C_VAL%!CHK_FILE!%C_RST% %C_GRY%MD5=%C_ERR%!L_CHKSUM_CLEARED!%C_RST%
exit /b 0

:CHECKSUM_STAGE_FAILED
if exist "!CHK_STAGED!" del /q "!CHK_STAGED!" 2>nul
exit /b 1

:CLI_CHECKSUM_ALL
if not exist "_unpacker.bat" (
    echo !C_ERR!!L_CHKSUM_ERR_NO_UNPACKER!!C_RST!
    exit /b 1
)
set "CHK_N=0"
set "CHK_C=0"
echo %C_LBL%[CHECKSUM]%C_RST% !L_CHKSUM_ALL_START!
for /f "tokens=*" %%F in ('findstr "BEGIN_B64_" _unpacker.bat 2^>nul') do (
    set "line=%%F"
    set "line=!line:*BEGIN_B64_ =!"
    for /f "tokens=* delims= " %%a in ("!line!") do set "line=%%a"
    rem Лицензия проверяется распаковщиком, но не должна меняться командой check-all.
    if /i not "!line!"=="LICENSE" if /i not "!line!"=="LICENSE.en" if exist "!line!" (
        call :ADD_CHECKSUM_TO_FILE "!line!"
        if errorlevel 1 exit /b 1
        set /a CHK_N+=1
        if "!WAS_CHANGED!"=="1" set /a CHK_C+=1
    )
)
echo !C_OK!!L_CHKSUM_DONE! !CHK_N! !C_LBL!!L_CHKSUM_CHANGED! !CHK_C!!C_RST!
exit /b 0

:CLI_CHECKSUM
if "!CLI_ARG1!"=="" echo !L_CLI_ERR_PROFILE_REQUIRED! & exit /b 1
set "cli_trim=!CLI_ARG1: =!"
if "!cli_trim!"=="" echo !L_CLI_ERR_PROFILE_REQUIRED! & exit /b 1
call :CLI_RESOLVE_PROFILE
if not defined SELECTED_CONF exit /b 1
set "CHK_TARGET=profiles\!SELECTED_CONF!"
if not exist "!CHK_TARGET!" (
    echo !C_ERR!!L_CHKSUM_ERR_FILE! !CHK_TARGET!!C_RST!
    exit /b 1
)
call :ADD_CHECKSUM_TO_FILE "!CHK_TARGET!"
if errorlevel 1 exit /b 1
echo !C_OK!!L_CHKSUM_PROFILE_OK!!C_RST! !C_VAL!!CHK_TARGET!!C_RST! !C_GRY!MD5=!CHK_HASH!!C_RST!
exit /b 0

:CLI_CHECKSUM_CLEAR
:: Если аргумент "all" или пустой — очищаем всё
if /i "!CLI_ARG1!"=="all" goto CLI_CHECKSUM_CLEAR_ALL
if "!CLI_ARG1!"=="" goto CLI_CHECKSUM_CLEAR_ALL

:: Если же указан конкретный ID, очищаем только его
set "cli_trim=!CLI_ARG1: =!"
call :CLI_RESOLVE_PROFILE
if not defined SELECTED_CONF exit /b 1
set "CHK_TARGET=profiles\!SELECTED_CONF!"
if not exist "!CHK_TARGET!" (
    echo !C_ERR!!L_CHKSUM_ERR_FILE! !CHK_TARGET!!C_RST!
    exit /b 1
)
call :CLEAR_CHECKSUM_FROM_FILE "!CHK_TARGET!"
if errorlevel 1 exit /b 1
echo !C_OK!!L_CHKSUM_CLEARED!!C_RST! !C_VAL!!CHK_TARGET!!C_RST!
exit /b 0

:CLI_CHECKSUM_CLEAR_ALL
if not exist "_unpacker.bat" (
    echo !C_ERR!!L_CHKSUM_ERR_NO_UNPACKER!!C_RST!
    exit /b 1
)
set "CHK_N=0"
echo %C_LBL%[CHECKSUM CLEAR]%C_RST% !L_CHKSUM_CLEAR_START!
:: Очищаем сам распаковщик
call :CLEAR_CHECKSUM_FROM_FILE "_unpacker.bat"
if errorlevel 1 exit /b 1
set /a CHK_N+=1

:: Очищаем все файлы, зарегистрированные в проекте
for /f "tokens=*" %%F in ('findstr "BEGIN_B64_" _unpacker.bat 2^>nul') do (
    set "line=%%F"
    set "line=!line:*BEGIN_B64_ =!"
    for /f "tokens=* delims= " %%a in ("!line!") do set "line=%%a"
    if /i not "!line!"=="LICENSE" if /i not "!line!"=="LICENSE.en" if exist "!line!" (
        call :CLEAR_CHECKSUM_FROM_FILE "!line!"
        if errorlevel 1 exit /b 1
        set /a CHK_N+=1
    )
)
echo !C_OK!!L_CHKSUM_CLEAR_DONE! !CHK_N!!C_RST!
exit /b 0

:DETECT_RUNTIME
set "ROUTERFW_PODMAN_WIN_BUILD_FILE="
set "CONTAINER_EXE="
set "COMPOSE_EXE="
set "COMPOSE_IS_PLUGIN=0"
set "RUNTIME_ERROR_MESSAGE_1="
set "RUNTIME_ERROR_MESSAGE_2="
set "RUNTIME_ERROR_MESSAGE_3="
if defined ROUTERFW_TEST_MODE (
    if /i "%ROUTERFW_RUNTIME%"=="podman" (
        set "CONTAINER_EXE=podman"
        if /i "%ROUTERFW_TEST_COMPOSE_PROVIDER%"=="plugin" (
            set "COMPOSE_IS_PLUGIN=1"
            set "COMPOSE_EXE="
        ) else (
            set "COMPOSE_IS_PLUGIN=0"
            set "COMPOSE_EXE=podman-compose"
        )
        exit /b 0
    )
    if /i not "%ROUTERFW_RUNTIME%"=="docker" if /i not "%ROUTERFW_RUNTIME%"=="auto" if /i not "%ROUTERFW_RUNTIME%"=="podman" (
        echo %C_ERR%[CLI] !L_CLI_ERR_RUNTIME!%C_RST%
        exit /b 1
    )
    set "CONTAINER_EXE=docker"
    if /i "%ROUTERFW_TEST_COMPOSE_PROVIDER%"=="standalone" (
        set "COMPOSE_IS_PLUGIN=0"
        set "COMPOSE_EXE=docker-compose"
    ) else (
        set "COMPOSE_IS_PLUGIN=1"
    )
    exit /b 0
)
if /i "%ROUTERFW_RUNTIME%"=="docker" (
    call :TRY_RUNTIME_DOCKER
    set "runtime_rc=!errorlevel!"
    if not "!runtime_rc!"=="0" call :PRINT_RUNTIME_ERRORS
    exit /b !runtime_rc!
)
if /i "%ROUTERFW_RUNTIME%"=="podman" (
    call :TRY_RUNTIME_PODMAN
    set "runtime_rc=!errorlevel!"
    if not "!runtime_rc!"=="0" call :PRINT_RUNTIME_ERRORS
    exit /b !runtime_rc!
)
if /i not "%ROUTERFW_RUNTIME%"=="auto" (
    echo %C_ERR%[CLI] !L_CLI_ERR_RUNTIME!%C_RST%
    exit /b 1
)
call :TRY_RUNTIME_DOCKER
set "AUTO_DOCKER_RC=!errorlevel!"
if "!AUTO_DOCKER_RC!"=="0" (
    set "AUTO_DOCKER_CONTAINER=!CONTAINER_EXE!"
    set "AUTO_DOCKER_COMPOSE=!COMPOSE_EXE!"
    set "AUTO_DOCKER_PLUGIN=!COMPOSE_IS_PLUGIN!"
) else (
    rem Запоминаем причину, пока проверка Podman не перезаписала её.
    for %%N in (1 2 3) do set "AUTO_DOCKER_ERROR_%%N=!RUNTIME_ERROR_MESSAGE_%%N!"
)
where podman >nul 2>&1
if errorlevel 1 (
    set "AUTO_PODMAN_RC=1"
    set "RUNTIME_ERROR_MESSAGE_1=!L_ERR_PODMAN!"
    set "RUNTIME_ERROR_MESSAGE_2=!L_ERR_PODMAN_MSG!"
    set "RUNTIME_ERROR_MESSAGE_3="
) else (
    call :TRY_RUNTIME_PODMAN
    set "AUTO_PODMAN_RC=!errorlevel!"
    if "!AUTO_PODMAN_RC!"=="0" (
        set "AUTO_PODMAN_CONTAINER=!CONTAINER_EXE!"
        set "AUTO_PODMAN_COMPOSE=!COMPOSE_EXE!"
        set "AUTO_PODMAN_PLUGIN=!COMPOSE_IS_PLUGIN!"
    )
)
if "!AUTO_DOCKER_RC!"=="0" if "!AUTO_PODMAN_RC!"=="0" if not defined RUNTIME_EXPLICIT if "!HAS_EFFECTIVE_ARGS!"=="0" if not defined ROUTERFW_TEST_COMPOSE_BASE (
    call :PROMPT_RUNTIME_CHOICE
    if /i "!RUNTIME_MENU_CHOICE!"=="podman" goto RESTORE_AUTO_PODMAN
)
if "!AUTO_DOCKER_RC!"=="0" goto RESTORE_AUTO_DOCKER
if "!AUTO_PODMAN_RC!"=="0" goto RESTORE_AUTO_PODMAN
echo !L_ERR_RUNTIME_AUTO!
echo   Docker:
for %%N in (1 2 3) do if defined AUTO_DOCKER_ERROR_%%N echo !AUTO_DOCKER_ERROR_%%N!
echo   Podman:
call :PRINT_RUNTIME_ERRORS
exit /b 1

:RESTORE_AUTO_DOCKER
set "CONTAINER_EXE=%AUTO_DOCKER_CONTAINER%"
set "COMPOSE_EXE=%AUTO_DOCKER_COMPOSE%"
set "COMPOSE_IS_PLUGIN=%AUTO_DOCKER_PLUGIN%"
exit /b 0

:RESTORE_AUTO_PODMAN
set "CONTAINER_EXE=%AUTO_PODMAN_CONTAINER%"
set "COMPOSE_EXE=%AUTO_PODMAN_COMPOSE%"
set "COMPOSE_IS_PLUGIN=%AUTO_PODMAN_PLUGIN%"
exit /b 0

:PRINT_RUNTIME_ERRORS
if defined RUNTIME_ERROR_MESSAGE_1 echo %RUNTIME_ERROR_MESSAGE_1%
if defined RUNTIME_ERROR_MESSAGE_2 echo %RUNTIME_ERROR_MESSAGE_2%
if defined RUNTIME_ERROR_MESSAGE_3 echo %RUNTIME_ERROR_MESSAGE_3%
exit /b 0

:PROMPT_RUNTIME_CHOICE
set "RUNTIME_MENU_CHOICE="
echo.
echo !L_RUNTIME_SELECT_TITLE!
echo   !C_KEY![D]!C_RST! !L_RUNTIME_SELECT_DOCKER!
echo   !C_KEY![p]!C_RST! !L_RUNTIME_SELECT_PODMAN!
:PROMPT_RUNTIME_CHOICE_LOOP
set "RUNTIME_MENU_CHOICE="
set /p "RUNTIME_MENU_CHOICE=!L_RUNTIME_SELECT_PROMPT! "
if "!RUNTIME_MENU_CHOICE!"=="" set "RUNTIME_MENU_CHOICE=docker"
if /i "!RUNTIME_MENU_CHOICE!"=="D" (
    set "RUNTIME_MENU_CHOICE=docker"
    exit /b 0
)
if /i "!RUNTIME_MENU_CHOICE!"=="DOCKER" (
    set "RUNTIME_MENU_CHOICE=docker"
    exit /b 0
)
if /i "!RUNTIME_MENU_CHOICE!"=="P" (
    set "RUNTIME_MENU_CHOICE=podman"
    exit /b 0
)
if /i "!RUNTIME_MENU_CHOICE!"=="PODMAN" (
    set "RUNTIME_MENU_CHOICE=podman"
    exit /b 0
)
echo !L_RUNTIME_SELECT_INVALID!
goto PROMPT_RUNTIME_CHOICE_LOOP

:TRY_RUNTIME_DOCKER
set "RUNTIME_ERROR_MESSAGE_1="
set "RUNTIME_ERROR_MESSAGE_2="
set "RUNTIME_ERROR_MESSAGE_3="
docker info >nul 2>&1
if errorlevel 1 (
    set "RUNTIME_ERROR_MESSAGE_1=!L_ERR_DOCKER!"
    set "RUNTIME_ERROR_MESSAGE_2=!L_ERR_DOCKER_MSG!"
    exit /b 1
)
set "CONTAINER_EXE=docker"
docker compose version >nul 2>&1
if not errorlevel 1 (
    set "COMPOSE_IS_PLUGIN=1"
    set "COMPOSE_EXE="
    exit /b 0
)
docker-compose --version >nul 2>&1
if errorlevel 1 (
    set "RUNTIME_ERROR_MESSAGE_1=!L_ERR_COMPOSE_PROVIDER_MISSING!"
    set "RUNTIME_ERROR_MESSAGE_2=!L_ERR_COMPOSE_PROVIDER_MSG!"
    set "RUNTIME_ERROR_MESSAGE_3=!L_ERR_DOCKER_MSG!"
    exit /b 1
)
set "COMPOSE_IS_PLUGIN=0"
set "COMPOSE_EXE=docker-compose"
exit /b 0

:TRY_RUNTIME_PODMAN
set "RUNTIME_ERROR_MESSAGE_1="
set "RUNTIME_ERROR_MESSAGE_2="
set "RUNTIME_ERROR_MESSAGE_3="
podman info >nul 2>&1
if errorlevel 1 (
    set "RUNTIME_ERROR_MESSAGE_1=!L_ERR_PODMAN!"
    set "RUNTIME_ERROR_MESSAGE_2=!L_ERR_PODMAN_MSG!"
    podman machine list 2>nul | findstr /I /C:"Currently stopped" /C:"Stopped" >nul
    if not errorlevel 1 (
        set "RUNTIME_ERROR_MESSAGE_1=!L_ERR_PODMAN_MACHINE_STOPPED!"
        set "RUNTIME_ERROR_MESSAGE_2=!L_ERR_PODMAN_MACHINE_MSG!"
    )
    exit /b 1
)
set "CONTAINER_EXE=podman"
podman-compose --version >nul 2>&1
if not errorlevel 1 (
    set "COMPOSE_IS_PLUGIN=0"
    set "COMPOSE_EXE=podman-compose"
    rem podman-compose 1.6.0 принимает диск C: за схему URL и теряет -f.
    podman-compose --version 2>nul | findstr /l /x /c:"podman-compose version 1.6.0" >nul
    if not errorlevel 1 set "ROUTERFW_PODMAN_WIN_BUILD_FILE=1"
    exit /b 0
)
podman compose version >nul 2>&1
if not errorlevel 1 (
    set "COMPOSE_IS_PLUGIN=1"
    set "COMPOSE_EXE="
    exit /b 0
)
if errorlevel 1 (
    set "RUNTIME_ERROR_MESSAGE_1=!L_ERR_COMPOSE_PROVIDER_MISSING!"
    set "RUNTIME_ERROR_MESSAGE_2=!L_ERR_COMPOSE_PROVIDER_MSG!"
    set "RUNTIME_ERROR_MESSAGE_3=!L_ERR_PODMAN_MSG!"
    exit /b 1
)

:RUN_COMPOSE_SINGLE
setlocal
set "ROUTERFW_SINGLE_BUILD_LOG=1"
call :RUN_COMPOSE %*
set "rc=!errorlevel!"
endlocal & exit /b %rc%

:RUN_COMPOSE
setlocal EnableDelayedExpansion
set "base_file=%COMPOSE_BASE_FILE%"
if not defined base_file (
    endlocal & exit /b 1
)
set "override_file="
if /i "%base_file%"=="system/docker-compose.yaml" set "override_file=system/podman-compose.yaml"
if /i "%base_file%"=="system/docker-compose-src.yaml" set "override_file=system/podman-compose-src.yaml"
if /i "%CONTAINER_EXE%"=="podman" (
    rem Старый podman-compose читает имя из окружения до разбора -p.
    if not defined COMPOSE_PROJECT_NAME set "COMPOSE_PROJECT_NAME=routerfw"
    if /i "%~1"=="-p" set "COMPOSE_PROJECT_NAME=%~2"
    set "ROUTERFW_BIND_RW_SUFFIX=:z"
    set "ROUTERFW_BIND_RO_SUFFIX=:ro,z"
    set "ROUTERFW_BIND_PROFILES_SUFFIX=:ro,z"
)
if defined ROUTERFW_TEST_COMPOSE_LOG goto RUN_COMPOSE_CAPTURE
if defined ROUTERFW_SINGLE_BUILD_LOG goto RUN_COMPOSE_LOGGED
if defined ROUTERFW_QUEUE_CHILD if defined ROUTERFW_QUEUE_COMPOSE_OVERRIDE goto RUN_COMPOSE_PREPARED_QUEUE
if "%COMPOSE_IS_PLUGIN%"=="1" goto RUN_COMPOSE_PLUGIN_ROUTE
goto RUN_COMPOSE_STANDALONE_ROUTE

:RUN_COMPOSE_PREPARED_QUEUE
rem Образ уже собран в родительской очереди. Исполняем тот же Compose с последним override.
set "prepared_podman_file="
if /i "!CONTAINER_EXE!"=="podman" if defined override_file set prepared_podman_file=-f "!override_file!"
if "!COMPOSE_IS_PLUGIN!"=="1" (
    !CONTAINER_EXE! compose -f "!base_file!" !prepared_podman_file! -f "!ROUTERFW_QUEUE_COMPOSE_OVERRIDE!" %*
) else (
    !COMPOSE_EXE! -f "!base_file!" !prepared_podman_file! -f "!ROUTERFW_QUEUE_COMPOSE_OVERRIDE!" %*
)
set "rc=!errorlevel!"
endlocal & exit /b %rc%

:RUN_COMPOSE_LOGGED
set "ROUTERFW_SINGLE_COMPOSE_BASE=!base_file!"
set "ROUTERFW_SINGLE_COMPOSE_OVERRIDE="
if /i "!CONTAINER_EXE!"=="podman" set "ROUTERFW_SINGLE_COMPOSE_OVERRIDE=!override_file!"
powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "system\build_queue.ps1" -SingleBuild
set "rc=!errorlevel!"
endlocal & exit /b %rc%

:RUN_COMPOSE_CAPTURE
if "%COMPOSE_IS_PLUGIN%"=="1" goto RUN_COMPOSE_CAPTURE_PLUGIN
goto RUN_COMPOSE_CAPTURE_STANDALONE

:RUN_COMPOSE_CAPTURE_PLUGIN
if /i not "%CONTAINER_EXE%"=="podman" goto RUN_COMPOSE_CAPTURE_PLUGIN_DEFAULT
if not defined override_file goto RUN_COMPOSE_CAPTURE_PLUGIN_DEFAULT
>>"%ROUTERFW_TEST_COMPOSE_LOG%" echo %CONTAINER_EXE% compose -f %base_file% -f %override_file% %*
endlocal & exit /b 0

:RUN_COMPOSE_CAPTURE_PLUGIN_DEFAULT
>>"%ROUTERFW_TEST_COMPOSE_LOG%" echo %CONTAINER_EXE% compose -f %base_file% %*
endlocal & exit /b 0

:RUN_COMPOSE_CAPTURE_STANDALONE
if /i not "%CONTAINER_EXE%"=="podman" goto RUN_COMPOSE_CAPTURE_STANDALONE_DEFAULT
if not defined override_file goto RUN_COMPOSE_CAPTURE_STANDALONE_DEFAULT
>>"%ROUTERFW_TEST_COMPOSE_LOG%" echo %COMPOSE_EXE% -f %base_file% -f %override_file% %*
endlocal & exit /b 0

:RUN_COMPOSE_CAPTURE_STANDALONE_DEFAULT
>>"%ROUTERFW_TEST_COMPOSE_LOG%" echo %COMPOSE_EXE% -f %base_file% %*
endlocal & exit /b 0

:RUN_COMPOSE_PLUGIN_ROUTE
if /i not "%CONTAINER_EXE%"=="podman" goto RUN_COMPOSE_PLUGIN_DEFAULT
if not defined override_file goto RUN_COMPOSE_PLUGIN_DEFAULT
goto RUN_COMPOSE_PLUGIN_PODMAN

:RUN_COMPOSE_PLUGIN_PODMAN
%CONTAINER_EXE% compose -f "%base_file%" -f "%override_file%" %*
set "rc=!errorlevel!"
endlocal & exit /b %rc%

:RUN_COMPOSE_PLUGIN_DEFAULT
%CONTAINER_EXE% compose -f "%base_file%" %*
set "rc=!errorlevel!"
endlocal & exit /b %rc%

:RUN_COMPOSE_STANDALONE_ROUTE
if /i not "%CONTAINER_EXE%"=="podman" goto RUN_COMPOSE_STANDALONE_DEFAULT
if not defined override_file goto RUN_COMPOSE_STANDALONE_DEFAULT
goto RUN_COMPOSE_STANDALONE_PODMAN

:RUN_COMPOSE_STANDALONE_PODMAN
set "podman_build_arg="
if defined ROUTERFW_PODMAN_WIN_BUILD_FILE (
    rem Фиксированный путь относительно корня контекста; не меняем YAML и Docker.
    if "!base_file!/!SERVICE_NAME!"=="system/docker-compose.yaml/builder-openwrt" set podman_build_arg="--podman-build-args=-f system/dockerfile"
    if "!base_file!/!SERVICE_NAME!"=="system/docker-compose.yaml/builder-oldwrt" set podman_build_arg="--podman-build-args=-f system/dockerfile.legacy"
    if "!base_file!/!SERVICE_NAME!"=="system/docker-compose-src.yaml/builder-src-openwrt" set podman_build_arg="--podman-build-args=-f system/src.dockerfile"
    if "!base_file!/!SERVICE_NAME!"=="system/docker-compose-src.yaml/builder-src-oldwrt" set podman_build_arg="--podman-build-args=-f system/src.dockerfile.legacy"
)
%COMPOSE_EXE% !podman_build_arg! -f "%base_file%" -f "%override_file%" %*
set "rc=!errorlevel!"
endlocal & exit /b %rc%

:RUN_COMPOSE_STANDALONE_DEFAULT
%COMPOSE_EXE% -f "%base_file%" %*
set "rc=!errorlevel!"
endlocal & exit /b %rc%

:SET_COMPOSE_FILE_ARGS
set "COMPOSE_FILE_ARGS=-f %~1"
if /i "%CONTAINER_EXE%"=="podman" (
    if /i "%~1"=="system/docker-compose.yaml" set "COMPOSE_FILE_ARGS=%COMPOSE_FILE_ARGS% -f system/podman-compose.yaml"
    if /i "%~1"=="system/docker-compose-src.yaml" set "COMPOSE_FILE_ARGS=%COMPOSE_FILE_ARGS% -f system/podman-compose-src.yaml"
)
exit /b 0

:IS_SAFE_PROFILE_TOKEN
if not defined SAFE_TOKEN exit /b 1
echo(!SAFE_TOKEN!| findstr /R /X "[A-Za-z0-9._-][A-Za-z0-9._-]*" >nul || exit /b 1
echo(!SAFE_TOKEN!| findstr /C:".." >nul && exit /b 1
echo(!SAFE_TOKEN!| findstr /C:"/" >nul && exit /b 1
echo(!SAFE_TOKEN!| findstr /C:"\\" >nul && exit /b 1
exit /b 0

:VALIDATE_SELECTED_CONF
if not defined SELECTED_CONF exit /b 1
set "selected_id=!SELECTED_CONF:~0,-5!"
set "SAFE_TOKEN=!selected_id!"
call :IS_SAFE_PROFILE_TOKEN
if errorlevel 1 (
    echo !L_CLI_ERR_PROFILE! !selected_id!!C_RST!
    set "SELECTED_CONF="
    set "SAFE_TOKEN="
    exit /b 1
)
set "SAFE_TOKEN="
exit /b 0

:MATCH_PROFILE_INDEX
rem Сравнение с номерами, а не арифметика set /a: 010 означает 10.
set "profile_index="
if not defined profile_input exit /b 1
if not "!profile_input:~6!"=="" exit /b 1
for /L %%z in (1,1,5) do if "!profile_input:~0,1!"=="0" if not "!profile_input:~1!"=="" set "profile_input=!profile_input:~1!"
for /L %%i in (1,1,%count%) do if "%%i"=="!profile_input!" set "profile_index=%%i"
if not defined profile_index exit /b 1
exit /b 0
:CLI_RESOLVE_PROFILE
set "SELECTED_CONF="
if "!CLI_ARG1!"=="" (
    echo !L_CLI_ERR_PROFILE_REQUIRED!
    exit /b 1
)
for /f "tokens=* delims= " %%A in ("!CLI_ARG1!") do set "cli_trim=%%A"
for /l %%# in (1,1,64) do if defined cli_trim if "!cli_trim:~-1!"==" " set "cli_trim=!cli_trim:~0,-1!"
if "!cli_trim!"=="" (
    echo !L_CLI_ERR_PROFILE_REQUIRED!
    exit /b 1
)
set "profile_input=!cli_trim!"
call :MATCH_PROFILE_INDEX
if not errorlevel 1 set "SELECTED_CONF=!profile[%profile_index%]!"
if defined SELECTED_CONF (
    call :VALIDATE_SELECTED_CONF
    if errorlevel 1 exit /b 1
)
if not defined SELECTED_CONF (
    set "SAFE_TOKEN=!cli_trim!"
    call :IS_SAFE_PROFILE_TOKEN
    if errorlevel 1 (
        set "SAFE_TOKEN="
        echo !L_CLI_ERR_PROFILE! !CLI_ARG1!!C_RST!
        exit /b 1
    )
    set "SAFE_TOKEN="
)
if not defined SELECTED_CONF for /L %%i in (1,1,%count%) do (
    set "pbase=!profile[%%i]!"
    set "pbase=!pbase:~0,-5!"
    if /i "!pbase!"=="!cli_trim!" (
        set "SELECTED_CONF=!profile[%%i]!"
        call :VALIDATE_SELECTED_CONF
        if errorlevel 1 exit /b 1
    )
)
if not defined SELECTED_CONF (
    echo !L_CLI_ERR_PROFILE! !CLI_ARG1!!C_RST!
    exit /b 1
)
exit /b 0

:CLI_BUILD
if "!CLI_ARG1!"=="" echo !L_CLI_ERR_BUILD_NO_ID! & exit /b 1
for /f "tokens=* delims= " %%A in ("!CLI_ARG1!") do set "cli_trim=%%A"
if "!cli_trim!"=="" echo !L_CLI_ERR_BUILD_NO_ID! & exit /b 1
call :CLI_RESOLVE_PROFILE
if not defined SELECTED_CONF exit /b 1
call :BUILD_ROUTINE "!SELECTED_CONF!"
set "BUILD_STATUS=!errorlevel!"
if "!BUILD_STATUS!"=="0" (
    echo !L_FINISHED!
) else (
    echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! !BUILD_STATUS!
)
exit /b !BUILD_STATUS!

:CLI_EDIT
:: Без ID — общий интерактивный селектор из EDIT_PROFILE (как в Bash).
if not defined CLI_ARG1 (
    set "ROUTERFW_CLI_EDIT_PICKER=1"
    goto EDIT_PROFILE
)
for /f "tokens=* delims= " %%A in ("!CLI_ARG1!") do set "cli_trim=%%A"
for /l %%# in (1,1,64) do if defined cli_trim if "!cli_trim:~-1!"==" " set "cli_trim=!cli_trim:~0,-1!"
if "!cli_trim!"=="" echo !L_CLI_ERR_PROFILE_REQUIRED! & exit /b 1
call :CLI_RESOLVE_PROFILE
if not defined SELECTED_CONF exit /b 1
set "e_choice=1"
for /L %%i in (1,1,%count%) do if "!profile[%%i]!"=="!SELECTED_CONF!" set "e_choice=%%i"
set "SEL_CONF=!SELECTED_CONF!"
set "SEL_ID=!SELECTED_CONF:~0,-5!"
goto EDIT_OPEN

:CLI_MENUCONFIG
if not "%BUILD_MODE%"=="SOURCE" (
    echo !L_CLI_ERR_SOURCE_ONLY!
    exit /b 1
)
call :CLI_RESOLVE_PROFILE
if not defined SELECTED_CONF exit /b 1
call :EXEC_MENUCONFIG "!SELECTED_CONF!"
exit /b %errorlevel%

:CLI_IMPORT
if not "%BUILD_MODE%"=="SOURCE" (
    echo !L_CLI_ERR_SOURCE_ONLY!
    exit /b 1
)
call :CLI_RESOLVE_PROFILE
if not defined SELECTED_CONF exit /b 1
set "SEL_CONF=!SELECTED_CONF!"
set "SEL_ID=!SELECTED_CONF:~0,-5!"
set "P_ARCH="
call :READ_PROFILE_ARCH "!SEL_CONF!" P_ARCH
if not exist "system/import_ipk.ps1" (
    echo !C_KEY!!L_ERR_PS1_IPK!
    exit /b 1
)
set "ROUTERFW_CONTAINER_RUNTIME=!CONTAINER_EXE!"
powershell -ExecutionPolicy Bypass -File "system/import_ipk.ps1" -ProfileID "!SEL_ID!" -TargetArch "!P_ARCH!"
exit /b !errorlevel!


:CLI_CLEAN
set "CLEAN_TARGET_ALL="
set "CLEAN_TYPE="
set "CLEAN_DESC="
if not defined CLI_ARG1 goto CLEAN_MENU
set "clean_choice=!CLI_ARG1!"
if "!clean_choice!"=="9" (
    echo [CLI] !L_GLOBAL_PRUNE_CLI!
    exit /b 1
)
if not defined CLI_ARG2 goto CLEAN_MENU
set "p_choice=!CLI_ARG2!"
if /i "!p_choice!"=="A" (
    set "TARGET_PROFILE_ID=ALL"
    set "TARGET_PROFILE_NAME=!L_CLEAN_ALL_PROF!"
    set "CLEAN_TARGET_ALL=1"
) else (
    set "CLI_ARG1_SAVE=!CLI_ARG1!"
    set "CLI_ARG1=!CLI_ARG2!"
    call :CLI_RESOLVE_PROFILE
    if errorlevel 1 exit /b 1
    set "CLI_ARG1=!CLI_ARG1_SAVE!"
    if not defined SELECTED_CONF exit /b 1
    set "TARGET_PROFILE_NAME=!SELECTED_CONF!"
    set "TARGET_PROFILE_ID=!TARGET_PROFILE_NAME:~0,-5!"
)
if "%BUILD_MODE%"=="IMAGE" (
    if "!clean_choice!"=="1" (set "CLEAN_TYPE=IMG_SDK" & set "CLEAN_DESC=!L_CLEAN_IMG_SDK!")
    if "!clean_choice!"=="2" (set "CLEAN_TYPE=IMG_IPK" & set "CLEAN_DESC=!L_CLEAN_IMG_IPK!")
    if "!clean_choice!"=="3" (set "CLEAN_TYPE=IMG_ALL" & set "CLEAN_DESC=!L_CLEAN_FULL!")
)
if "%BUILD_MODE%"=="SOURCE" (
    if "!clean_choice!"=="1" (set "CLEAN_TYPE=SRC_SOFT" & set "CLEAN_DESC=!L_CLEAN_SRC_SOFT!")
    if "!clean_choice!"=="2" (set "CLEAN_TYPE=SRC_WORK" & set "CLEAN_DESC=!L_CLEAN_SRC_HARD!")
    if "!clean_choice!"=="3" (set "CLEAN_TYPE=SRC_DL" & set "CLEAN_DESC=!L_CLEAN_SRC_DL!")
    if "!clean_choice!"=="4" (set "CLEAN_TYPE=SRC_CCACHE" & set "CLEAN_DESC=!L_CLEAN_SRC_CC!")
    if "!clean_choice!"=="5" (set "CLEAN_TYPE=SRC_TMP" & set "CLEAN_DESC=!L_CLEAN_SRC_TMP!")
    if "!clean_choice!"=="6" (set "CLEAN_TYPE=SRC_ALL" & set "CLEAN_DESC=!L_CLEAN_FULL!")
)
if not defined CLEAN_TYPE (
    echo !L_CLI_ERR_INVALID_CLEAN_TYPE!!clean_choice!!L_CLI_ERR_CLEAN_TYPE_HINT!!C_RST!
    exit /b 1
)
set "CLI_CLEAN_YES=1"
goto CONFIRM_CLEAN

:: =========================================================
::  MENUCONFIG SECTION
:: =========================================================
:MENUCONFIG_SELECTION
if not "%BUILD_MODE%"=="SOURCE" goto MENU
call :SHOW_PROFILE_PICKER MENUCONFIG
set "k_choice="
set /p "k_choice=   !C_LBL!!L_PROFILE_NUMBER!: !C_RST!"

if "!k_choice!"=="0" goto MENU
set "profile_input=!k_choice!"
call :MATCH_PROFILE_INDEX
if errorlevel 1 goto MENUCONFIG_SELECTION

call :EXEC_MENUCONFIG "!profile[%profile_index%]!"
goto MENU

:EXEC_MENUCONFIG
call :CLEAR_MENU_SCREEN
set "CONF_FILE=%~1"
set "PROFILE_ID=%~n1"
set "TARGET_VAL="
set "IS_LEGACY="
set "SELECTED_CONF=%CONF_FILE%"

echo.
echo !L_K_SETUP! %PROFILE_ID%...

:: 1. Определение версии
call :READ_PROFILE_VALUE "%CONF_FILE%" "%TARGET_VAR%" TARGET_VAL
echo "!TARGET_VAL!" | findstr /C:"/19." >nul && set IS_LEGACY=1
echo "!TARGET_VAL!" | findstr /C:"/18." >nul && set IS_LEGACY=1
echo "!TARGET_VAL!" | findstr /C:"/17." >nul && set IS_LEGACY=1
echo "!TARGET_VAL!" | findstr /C:"19.07" >nul && set IS_LEGACY=1

:: 2. Настройка переменных
set "REL_OUT_PATH=./firmware_output/sourcebuilder/%PROFILE_ID%"
set "PROJ_NAME=srcbuild_%PROFILE_ID%"
set "HOST_FILES_DIR=./custom_files/%PROFILE_ID%"
set "HOST_PKGS_DIR=./src_packages/%PROFILE_ID%"
set "HOST_PATCHES_DIR=./custom_patches/%PROFILE_ID%"
set "HOST_OUTPUT_DIR=%REL_OUT_PATH%"
set "WIN_OUT_PATH=%REL_OUT_PATH:./=%"
set "WIN_OUT_PATH=%WIN_OUT_PATH:/=\%"

:: Создаем папку, если нет
if not exist "%WIN_OUT_PATH%" mkdir "%WIN_OUT_PATH%"

:: === ПРОВЕРКА НА ПЕРЕЗАПИСЬ ===
if exist "%WIN_OUT_PATH%\manual_config" (
    echo.
    rem Не меняем текстовый контракт CLI; меню использует общую рамку.
    set "overwrite=N"
    if defined CLI_CMD (
        echo !L_K_WARN_EX! !WIN_OUT_PATH!\manual_config
        echo.
        echo    !L_K_WARN_L1!
        echo    !L_K_WARN_L2!
        echo.
        set /p "overwrite=!L_K_CONT!: "
    ) else (
        set "frame_title=!L_K_TITLE!"
        set "frame_tail="
        set "frame_info=!C_LBL!!H_PROF!:!C_RST! !C_VAL!!PROFILE_ID!!C_RST!"
        call :PRINT_MENU_FRAME
        echo.
        echo    !C_KEY!!L_K_WARN_EX!!C_RST! !C_VAL!!WIN_OUT_PATH!\manual_config!C_RST!
        echo    !L_K_WARN_L1!
        echo    !L_K_WARN_L2!
        echo.
        set /p "overwrite=   !C_LBL!!L_K_CONT!:!C_RST! "
    )
    if /i not "!overwrite!"=="Y" (
        echo !L_K_CANCELLED!
        if not defined CLI_CMD pause
        exit /b 1
    )
)

if DEFINED IS_LEGACY (
    set "SERVICE_NAME=builder-src-oldwrt"
) else (
    set "SERVICE_NAME=builder-src-openwrt"
)

:: === ГЕНЕРАЦИЯ СКРИПТА ===
set "RUNNER_SCRIPT=%WIN_OUT_PATH%\_menuconfig_runner.sh"

echo #^!/bin/bash > "%RUNNER_SCRIPT%"
echo set -e >> "%RUNNER_SCRIPT%"
echo export HOME=/home/build >> "%RUNNER_SCRIPT%"
echo cd /home/build/openwrt >> "%RUNNER_SCRIPT%"
echo # BEGIN MENUCONFIG WORKDIR >> "%RUNNER_SCRIPT%"
echo source /routerfw-lang/helper.sh >> "%RUNNER_SCRIPT%"
echo hui_init "$SYS_LANG" build >> "%RUNNER_SCRIPT%"
echo exec 9^<. >> "%RUNNER_SCRIPT%"
echo flock -n 9 ^|^| { echo "[SOURCE ERROR] $(hui Sb_InUse)" ^>^&2; exit 1; } >> "%RUNNER_SCRIPT%"
echo [ -f Makefile ] ^|^| { >> "%RUNNER_SCRIPT%"
echo     other=$(find . -mindepth 1 -maxdepth 1 -not -name dl -print -quit) ^|^| exit 1 >> "%RUNNER_SCRIPT%"
echo     if [ -n "$other" ]; then >> "%RUNNER_SCRIPT%"
echo         echo "[SOURCE SAFETY] $(hui Sb_OriginHint)" ^>^&2 >> "%RUNNER_SCRIPT%"
echo         exit 1 >> "%RUNNER_SCRIPT%"
echo     fi >> "%RUNNER_SCRIPT%"
echo } >> "%RUNNER_SCRIPT%"
echo # END MENUCONFIG WORKDIR >> "%RUNNER_SCRIPT%"
echo # Save the existing worktree configuration. Menuconfig never commits it directly. >> "%RUNNER_SCRIPT%"
echo ORIGINAL_CONFIG_TMP=$(mktemp /tmp/routerfw-menuconfig-config.XXXXXX) >> "%RUNNER_SCRIPT%"
echo HAD_ORIGINAL_CONFIG=0 >> "%RUNNER_SCRIPT%"
echo if [ -f .config ]; then cp -p .config "$ORIGINAL_CONFIG_TMP"; HAD_ORIGINAL_CONFIG=1; fi >> "%RUNNER_SCRIPT%"
echo restore_menuconfig_config() { >> "%RUNNER_SCRIPT%"
echo     if [ "$HAD_ORIGINAL_CONFIG" -eq 1 ]; then cp -p "$ORIGINAL_CONFIG_TMP" .config; else rm -f .config; fi >> "%RUNNER_SCRIPT%"
echo     rm -f "$ORIGINAL_CONFIG_TMP" >> "%RUNNER_SCRIPT%"
echo } >> "%RUNNER_SCRIPT%"
echo trap restore_menuconfig_config EXIT >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo # --- DEBUG INFO --- >> "%RUNNER_SCRIPT%"
echo echo "[DEBUG] User: $(whoami)" >> "%RUNNER_SCRIPT%"
echo echo "[DEBUG] Dir: $(pwd)" >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"

echo # --- 1. Load Environment --- >> "%RUNNER_SCRIPT%"
echo printf '[INIT] %%s %%s\n' '!L_MC_READ_PROFILE!' "$CONF_FILE" >> "%RUNNER_SCRIPT%"
echo sed 's/\r$//' "/profiles/$CONF_FILE" ^| sed '1s/^\xEF\xBB\xBF//' ^> /tmp/env.sh >> "%RUNNER_SCRIPT%"
echo source /tmp/env.sh >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"

echo # --- 2. Check Git State --- >> "%RUNNER_SCRIPT%"
echo if [ -f "Makefile" ]; then >> "%RUNNER_SCRIPT%"
echo     echo '[GIT] Makefile' >> "%RUNNER_SCRIPT%"
echo else >> "%RUNNER_SCRIPT%"
echo     printf '[GIT] %%s\n' '!L_MC_INIT_GIT!' >> "%RUNNER_SCRIPT%"
echo     echo "[GIT] SRC_REPO=$SRC_REPO" >> "%RUNNER_SCRIPT%"
echo     echo "[GIT] SRC_BRANCH=$SRC_BRANCH" >> "%RUNNER_SCRIPT%"
echo     git config --global --add safe.directory /home/build/openwrt >> "%RUNNER_SCRIPT%"
echo     git init >> "%RUNNER_SCRIPT%"
echo     git remote add origin "$SRC_REPO" >> "%RUNNER_SCRIPT%"
echo     git fetch origin "$SRC_BRANCH" >> "%RUNNER_SCRIPT%"
echo     git checkout -f "FETCH_HEAD" >> "%RUNNER_SCRIPT%"
echo     git reset --hard "FETCH_HEAD" >> "%RUNNER_SCRIPT%"
echo     ./scripts/feeds update -a >> "%RUNNER_SCRIPT%"
echo     ./scripts/feeds install -a >> "%RUNNER_SCRIPT%"
echo fi >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"

echo # --- 2.5 Inject Custom Packages --- >> "%RUNNER_SCRIPT%"
echo if [ -d "/input_packages" ] ^&^& [ -n "$(ls -A /input_packages 2>/dev/null)" ]; then >> "%RUNNER_SCRIPT%"
echo     printf '[PKG] %%s\n' '!L_MC_CUSTOM_PACKAGES!' >> "%RUNNER_SCRIPT%"
echo     mkdir -p package/custom-imports >> "%RUNNER_SCRIPT%"
echo     cp -rf /input_packages/* package/custom-imports/ >> "%RUNNER_SCRIPT%"
echo     # Глубокая очистка индексов >> "%RUNNER_SCRIPT%"
echo     rm -rf tmp/.packageinfo >> "%RUNNER_SCRIPT%"
echo     rm -rf tmp/.targetinfo >> "%RUNNER_SCRIPT%"
echo     # Команда для переиндексации >> "%RUNNER_SCRIPT%"
echo     ./scripts/feeds install -a >> "%RUNNER_SCRIPT%"
echo fi >> "%RUNNER_SCRIPT%"

echo # --- 3. Prepare Configuration --- >> "%RUNNER_SCRIPT%"
echo printf '[CONFIG] %%s\n' '!L_MC_PREPARE!' >> "%RUNNER_SCRIPT%"
echo rm -f .config >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo # STRATEGY: Load manual_config IF exists, ELSE generate from profile >> "%RUNNER_SCRIPT%"
echo if [ -f "/output/manual_config" ]; then >> "%RUNNER_SCRIPT%"
echo     printf '[CONFIG] %%s\n' '!L_MC_RESTORE!' >> "%RUNNER_SCRIPT%"
echo     cp /output/manual_config .config >> "%RUNNER_SCRIPT%"
echo     # Force update symbols in case feeds changed >> "%RUNNER_SCRIPT%"
echo else >> "%RUNNER_SCRIPT%"
echo     printf '[CONFIG] %%s\n' '!L_MC_FROM_PROFILE!' >> "%RUNNER_SCRIPT%"
echo     echo "CONFIG_TARGET_$SRC_TARGET=y" ^> .config >> "%RUNNER_SCRIPT%"
echo     echo "CONFIG_TARGET_${SRC_TARGET}_${SRC_SUBTARGET}=y" ^>^> .config >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo     # FIX: Check if DEVICE is already set in SRC_EXTRA_CONFIG to avoid conflict >> "%RUNNER_SCRIPT%"
echo     if printf '%%b\n' "$SRC_EXTRA_CONFIG" ^| sed 's/\r$//' ^| grep -Eq '^^CONFIG_TARGET_[^^=[:space:]]+_DEVICE_[^^=[:space:]]+=y$'; then >> "%RUNNER_SCRIPT%"
echo         printf '[CONFIG] %%s\n' '!L_MC_EXPLICIT_DEVICE!' >> "%RUNNER_SCRIPT%"
echo     else >> "%RUNNER_SCRIPT%"
echo         # Use TARGET_PROFILE as-is: OpenWrt Kconfig device IDs use hyphens >> "%RUNNER_SCRIPT%"
echo         echo "CONFIG_TARGET_${SRC_TARGET}_${SRC_SUBTARGET}_DEVICE_$TARGET_PROFILE=y" ^>^> .config >> "%RUNNER_SCRIPT%"
echo     fi >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo     for pkg in $SRC_PACKAGES; do >> "%RUNNER_SCRIPT%"
echo         if [[ "$pkg" == -* ]]; then >> "%RUNNER_SCRIPT%"
echo             clean_pkg="${pkg#-}" >> "%RUNNER_SCRIPT%"
echo             echo "# CONFIG_PACKAGE_$clean_pkg is not set" ^>^> .config >> "%RUNNER_SCRIPT%"
echo         else >> "%RUNNER_SCRIPT%"
echo             echo "CONFIG_PACKAGE_$pkg=y" ^>^> .config >> "%RUNNER_SCRIPT%"
echo         fi >> "%RUNNER_SCRIPT%"
echo     done >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo     if [ -n "$ROOTFS_SIZE" ]; then echo "CONFIG_TARGET_ROOTFS_PARTSIZE=$ROOTFS_SIZE" ^>^> .config; fi >> "%RUNNER_SCRIPT%"
echo     if [ -n "$KERNEL_SIZE" ]; then echo "CONFIG_TARGET_KERNEL_PARTSIZE=$KERNEL_SIZE" ^>^> .config; fi >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo     if [ -n "$SRC_EXTRA_CONFIG" ]; then >> "%RUNNER_SCRIPT%"
echo         printf "%%b\n" "$SRC_EXTRA_CONFIG" ^| sed 's/\r$//' ^>^> .config >> "%RUNNER_SCRIPT%"
echo     fi >> "%RUNNER_SCRIPT%"
echo fi >> "%RUNNER_SCRIPT%"
echo # Cache policy matches the Source Builder and Linux Menuconfig. >> "%RUNNER_SCRIPT%"
echo sed -i -e '/^^CONFIG_DEVEL=/d' -e '/^^# CONFIG_DEVEL is not set$/d' -e '/^^CONFIG_CCACHE=/d' -e '/^^# CONFIG_CCACHE is not set$/d' -e '/^^CONFIG_CCACHE_DIR=/d' -e '/^^# CONFIG_CCACHE_DIR is not set$/d' .config >> "%RUNNER_SCRIPT%"
echo # BEGIN MENUCONFIG CCACHE >> "%RUNNER_SCRIPT%"
echo # На старых ветках путь к CCache задают оба make-файла, а не Kconfig. >> "%RUNNER_SCRIPT%"
echo # Исключение допустимо лишь при двух известных привязках и отсутствии символа. >> "%RUNNER_SCRIPT%"
echo MC_CCACHE_LEGACY=0 >> "%RUNNER_SCRIPT%"
echo if [ -f config/Config-devel.in ] ^&^& >> "%RUNNER_SCRIPT%"
echo     awk '$1 == "config" ^&^& $2 == "CCACHE_DIR" { exit 1 }' config/Config-devel.in ^&^& >> "%RUNNER_SCRIPT%"
echo     grep -Fq ': export CCACHE_DIR:=$(STAGING_DIR)/ccache)' include/package.mk ^&^& >> "%RUNNER_SCRIPT%"
echo     grep -Fq ': export CCACHE_DIR:=$(STAGING_DIR_HOST)/ccache)' include/host-build.mk; then >> "%RUNNER_SCRIPT%"
echo     MC_CCACHE_LEGACY=1 >> "%RUNNER_SCRIPT%"
echo fi >> "%RUNNER_SCRIPT%"
echo printf '%%s\n' 'CONFIG_DEVEL=y' 'CONFIG_CCACHE=y' ^>^> .config >> "%RUNNER_SCRIPT%"
echo if [ "$MC_CCACHE_LEGACY" = 0 ]; then printf '%%s\n' 'CONFIG_CCACHE_DIR="/ccache"' ^>^> .config; fi >> "%RUNNER_SCRIPT%"
echo make defconfig >> "%RUNNER_SCRIPT%"
echo if grep -qx 'CONFIG_DEVEL=y' .config ^&^& grep -qx 'CONFIG_CCACHE=y' .config ^&^& >> "%RUNNER_SCRIPT%"
echo     { [ "$MC_CCACHE_LEGACY" = 1 ] ^|^| grep -qx 'CONFIG_CCACHE_DIR="/ccache"' .config; }; then >> "%RUNNER_SCRIPT%"
echo     : >> "%RUNNER_SCRIPT%"
echo else >> "%RUNNER_SCRIPT%"
echo     printf '[CONFIG ERROR] %%s\n' '!L_MC_CCACHE_FAILED!' ^>^&2 >> "%RUNNER_SCRIPT%"
echo     exit 1 >> "%RUNNER_SCRIPT%"
echo fi >> "%RUNNER_SCRIPT%"
echo # END MENUCONFIG CCACHE >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo # --- 4. Menuconfig --- >> "%RUNNER_SCRIPT%"
echo printf '[START] %%s\n' '!L_MC_LAUNCH!' >> "%RUNNER_SCRIPT%"
echo make menuconfig >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo # --- 5. Save --- >> "%RUNNER_SCRIPT%"
echo echo "!L_K_SAVE!" >> "%RUNNER_SCRIPT%"
echo # Сначала чистим зависимости >> "%RUNNER_SCRIPT%"
echo make defconfig ^> /dev/null >> "%RUNNER_SCRIPT%"
echo # Генерируем дифф во временный файл >> "%RUNNER_SCRIPT%"
echo ./scripts/diffconfig.sh ^> /tmp/compact_config >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"

echo # Проверка и сохранение >> "%RUNNER_SCRIPT%"
echo if [ -s /tmp/compact_config ]; then >> "%RUNNER_SCRIPT%"
echo     cp /tmp/compact_config /output/manual_config >> "%RUNNER_SCRIPT%"
echo     L_COUNT=$(cat /output/manual_config ^| wc -l) >> "%RUNNER_SCRIPT%"
echo     echo -e "\033[92m[SUCCESS]\033[0m !L_K_SAVED!: \033[93m$L_COUNT\033[0m !L_K_STR!." >> "%RUNNER_SCRIPT%"
echo else >> "%RUNNER_SCRIPT%"
echo     echo -e "\033[91m[WARNING]\033[0m !L_K_EMPTY_DIFF!" >> "%RUNNER_SCRIPT%"
echo     cp .config /output/manual_config >> "%RUNNER_SCRIPT%"
echo fi >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"

echo # Права доступа >> "%RUNNER_SCRIPT%"
rem echo chmod 666 /output/manual_config >> "%RUNNER_SCRIPT%"
echo touch /output/manual_config >> "%RUNNER_SCRIPT%"
echo. >> "%RUNNER_SCRIPT%"
echo # --- 6. Interactive Shell Option --- >> "%RUNNER_SCRIPT%"
echo printf "\n\033[92m[SUCCESS]\033[0m !L_K_FINAL! \n" >> "%RUNNER_SCRIPT%"
echo read -p "!L_K_STAY! " stay >> "%RUNNER_SCRIPT%"
echo if [[ "$stay" =~ ^^[Yy]$ ]]; then >> "%RUNNER_SCRIPT%"
echo     echo -e "\n\033[92m!L_K_SHELL_H1!: $(pwd)\033[0m" >> "%RUNNER_SCRIPT%"
echo     echo -e "----------------------------------------------------------" >> "%RUNNER_SCRIPT%"
echo     echo -e "!L_K_SHELL_H2!" >> "%RUNNER_SCRIPT%"
echo     echo -e "!L_K_SHELL_H3!" >> "%RUNNER_SCRIPT%"
echo     echo -e "----------------------------------------------------------\n" >> "%RUNNER_SCRIPT%"
echo     /bin/bash >> "%RUNNER_SCRIPT%"
echo fi >> "%RUNNER_SCRIPT%"
echo !L_K_LAUNCH!
echo.
:: FIX: Smart Chown (оптимизация запуска) + Security Opt
set "HOST_PKGS_DIR=./src_packages/%PROFILE_ID%" && set "COMPOSE_BASE_FILE=system/docker-compose-src.yaml" && call :RUN_COMPOSE -p %PROJ_NAME% run --build --rm -it %SERVICE_NAME% /bin/bash -c "if [ -d /home/build/openwrt/.git ] && [ x$(stat -c %%%%U /ccache 2>/dev/null) = xbuild ]; then echo '[INIT] Permissions OK'; else echo '[INIT] Fixing permissions (Slow)...'; chown -R build:build /home/build/openwrt /ccache; fi && chown build:build /output && tr -d '\r' < /output/_menuconfig_runner.sh > /tmp/r.sh && chmod +x /tmp/r.sh && sudo -E -u build bash /tmp/r.sh"
set "MENUCONFIG_RUN_STATUS=!errorlevel!"
if not "!MENUCONFIG_RUN_STATUS!"=="0" (
    if exist "%RUNNER_SCRIPT%" del "%RUNNER_SCRIPT%"
    echo !L_K_RUN_FAILED! !MENUCONFIG_RUN_STATUS!
    if not defined CLI_CMD pause
    exit /b !MENUCONFIG_RUN_STATUS!
)
:: --- БЛОК ПОСТ-ОБРАБОТКИ КОНФИГУРАЦИИ ---
if exist "%WIN_OUT_PATH%\manual_config" (
    echo.
    if defined CLI_CMD echo !C_KEY!!L_SEPARATOR!!C_RST!

    :: Получаем метку времени
    for /f "usebackq" %%a in (`powershell -NoProfile -Command "Get-Date -Format 'yyyyMMdd_HHmmss'"`) do set "ts=%%a"

    :: Показываем отдельно профиль и папку архива, чтобы выбор был однозначен.
    set "m_apply=N"
    if defined CLI_CMD (
        echo !L_K_SYNC_TGT! %C_VAL%profiles\%CONF_FILE%%C_RST%
        echo !L_K_ARCHIVE_BOTH! !WIN_OUT_PATH!
        set /p "m_apply=!L_K_MOVE_ASK! "
    ) else (
        rem После контейнера очищаем видимую область, сохраняя историю терминала.
        if not defined ROUTERFW_NO_CLS if defined ESC <nul set /p "=!ESC![H!ESC![2J"
        set "frame_title=!L_K_TITLE!"
        set "frame_tail="
        set "frame_info=!C_LBL!!H_PROF!:!C_RST! !C_VAL!profiles\!CONF_FILE!!C_RST!"
        call :PRINT_MENU_FRAME
        echo.
        echo    !L_K_ARCHIVE_BOTH! !C_VAL!!WIN_OUT_PATH!!C_RST!
        echo.
        set /p "m_apply=   !C_LBL!!L_K_MOVE_ASK!!C_RST! "
    )

    set "archive_name=discarded_config_!ts!.bak"
    if /i "!m_apply!"=="Y" (
        echo !L_K_SYNC!
        set "archive_name=applied_config_!ts!.bak"
    )
    powershell -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $tag='::PSMENU:'; $body=[IO.File]::ReadAllLines('_Builder.bat') | Where-Object { $_.StartsWith($tag) } | ForEach-Object { $_.Substring($tag.Length) }; if (-not $body) { exit 1 }; & ([ScriptBlock]::Create(($body -join [Environment]::NewLine)))"
    if errorlevel 1 (
        echo !L_R_ERR! SRC_EXTRA_CONFIG: profiles\!CONF_FILE! / !WIN_OUT_PATH!\manual_config 1>&2
        if exist "%RUNNER_SCRIPT%" del "%RUNNER_SCRIPT%"
        if not defined CLI_CMD pause
        exit /b 1
    )
    if /i "!m_apply!"=="Y" echo !L_K_MOVE_OK!
    echo !L_K_ARCHIVED! !WIN_OUT_PATH!\!archive_name!
    echo %C_KEY%!L_SEPARATOR!%C_RST%
)
if exist "%RUNNER_SCRIPT%" del "%RUNNER_SCRIPT%"
echo.
echo !L_FINISHED!
if not defined CLI_CMD pause
exit /b 0

::PSMENU:$ErrorActionPreference = 'Stop'
::PSMENU:$path = [IO.Path]::GetFullPath((Join-Path 'profiles' $env:CONF_FILE))
::PSMENU:$manual = [IO.Path]::GetFullPath((Join-Path $env:WIN_OUT_PATH 'manual_config'))
::PSMENU:$backup = Join-Path $env:WIN_OUT_PATH $env:archive_name
::PSMENU:if (Test-Path -LiteralPath $backup) { throw $backup }
::PSMENU:if ($env:m_apply -eq 'Y') {
::PSMENU:    # Только одно активное присваивание. Не исполняем профиль и не интерпретируем символы замены regex.
::PSMENU:    $utf8 = [Text.UTF8Encoding]::new($false,$true)
::PSMENU:    foreach ($file in @($path,$manual)) {
::PSMENU:        if ([IO.File]::GetAttributes($file) -band [IO.FileAttributes]::ReparsePoint) { throw $file }
::PSMENU:    }
::PSMENU:    $old = [IO.File]::ReadAllText($path,$utf8)
::PSMENU:    $value = [IO.File]::ReadAllText($manual,$utf8).Replace([string][char]13,'').TrimEnd([char]10)
::PSMENU:    if (-not $old -or -not $value.Trim() -or $value.Contains([char]0) -or $old.Contains([char]0)) { throw $manual }
::PSMENU:    $q = [string][char]39
::PSMENU:    $block = 'SRC_EXTRA_CONFIG=' + $q + $value.Replace($q,($q + '\' + $q + $q)) + $q
::PSMENU:    $keys = [regex]::Matches($old,'(?m)^[^#\r\n]*\bSRC_EXTRA_CONFIG[ \t]*=')
::PSMENU:    if ($keys.Count) {
::PSMENU:        $match = [regex]::Match($old,'(?m)^([ \t]*(?:export[ \t]+)?)SRC_EXTRA_CONFIG=(?:\x27(?:[^\x27]|\x27\\\x27\x27)*\x27|\x22(?:[^\x22\\]|\\[\s\S])*\x22|[a-zA-Z0-9_.:+-]*)(?=[ \t]*(?:#[^\r\n]*)?\r?$)')
::PSMENU:        if ($keys.Count -ne 1 -or -not $match.Success) { throw 'SRC_EXTRA_CONFIG' }
::PSMENU:        $new = $old.Substring(0,$match.Index) + $match.Groups[1].Value + $block + $old.Substring($match.Index + $match.Length)
::PSMENU:    } else {
::PSMENU:        $new = $old + [char]10 + $block + [char]10
::PSMENU:    }
::PSMENU:    $tmp = $path + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
::PSMENU:    try {
::PSMENU:        [IO.File]::WriteAllText($tmp,$new,$utf8)
::PSMENU:        [IO.File]::Replace($tmp,$path,[System.Management.Automation.Language.NullString]::Value)
::PSMENU:    } finally {
::PSMENU:        if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) }
::PSMENU:    }
::PSMENU:}
::PSMENU:[IO.File]::Move($manual,$backup)
:: =========================================================
::  CORE BUILDER LOGIC
:: =========================================================
:BUILD_ROUTINE
set "CONF_FILE=%~1"
set "PROFILE_ID=%~n1"
set "TARGET_VAL="
set "IS_LEGACY="

echo.
echo !L_SEPARATOR!
echo !L_P_PROC! !H_PROF!: %CONF_FILE%
echo !L_P_MODE!  %BUILD_MODE%

:: 1. ИЗВЛЕЧЕНИЕ ПЕРЕМЕННОЙ
call :READ_PROFILE_VALUE "%CONF_FILE%" "%TARGET_VAR%" TARGET_VAL
if "%TARGET_VAL%"=="" (
    echo !L_P_SKIP! %TARGET_VAR% !L_ERR_VAR_NF!
    echo !L_ERR_SKIP!
    exit /b 1
)

:: 2. ПРОВЕРКА ВЕРСИИ (Legacy)
echo "!TARGET_VAL!" | findstr /C:"/19." >nul && set IS_LEGACY=1
echo "!TARGET_VAL!" | findstr /C:"/18." >nul && set IS_LEGACY=1
echo "!TARGET_VAL!" | findstr /C:"/17." >nul && set IS_LEGACY=1
echo "!TARGET_VAL!" | findstr /C:"19.07" >nul && set IS_LEGACY=1
echo "!TARGET_VAL!" | findstr /C:"18.06" >nul && set IS_LEGACY=1

:: 3. НАСТРОЙКА ПУТЕЙ И DOCKER
if "%BUILD_MODE%"=="IMAGE" (
    rem --- ПУТИ ДЛЯ IMAGE BUILDER ---
    set "REL_OUT_PATH=./firmware_output/imagebuilder/%PROFILE_ID%"
    set "HOST_PKGS_DIR=./custom_packages/%PROFILE_ID%"
    set "PROJ_NAME=build_%PROFILE_ID%"
    set "COMPOSE_ARG=system/docker-compose.yaml"
    set "COMPOSE_BASE=system/docker-compose.yaml"
    set "WINDOW_TITLE=I: %PROFILE_ID%"
    if DEFINED IS_LEGACY (set "SERVICE_NAME=builder-oldwrt") else (set "SERVICE_NAME=builder-openwrt")
) else (
    rem --- ПУТИ ДЛЯ SOURCE BUILDER ---
    set "REL_OUT_PATH=./firmware_output/sourcebuilder/%PROFILE_ID%"
    set "HOST_PKGS_DIR=./src_packages/%PROFILE_ID%"
    if not exist "custom_patches\%PROFILE_ID%" mkdir "custom_patches\%PROFILE_ID%"
    set "HOST_PATCHES_DIR=./custom_patches/%PROFILE_ID%"
    set "PROJ_NAME=srcbuild_%PROFILE_ID%"
    set "COMPOSE_ARG=system/docker-compose-src.yaml"
    set "COMPOSE_BASE=system/docker-compose-src.yaml"
    set "WINDOW_TITLE=S: %PROFILE_ID%"
    if DEFINED IS_LEGACY (set "SERVICE_NAME=builder-src-oldwrt") else (set "SERVICE_NAME=builder-src-openwrt")
)
call :SET_COMPOSE_FILE_ARGS "!COMPOSE_BASE!"

rem Обязательные каталоги проверяем только для выбранного режима.
call :REQUIRE_BUILD_DIR "%REL_OUT_PATH%" || exit /b 1
call :REQUIRE_BUILD_DIR "%HOST_PKGS_DIR%" || exit /b 1
if "%BUILD_MODE%"=="SOURCE" (
    call :REQUIRE_BUILD_DIR "%HOST_PATCHES_DIR%" || exit /b 1
)
call :REQUIRE_BUILD_DIR "custom_files\%PROFILE_ID%\etc\uci-defaults" || exit /b 1
call :CREATE_PERMS_SCRIPT "%PROFILE_ID%" || exit /b 1
echo !L_P_LAUNCH! %PROFILE_ID%
echo !L_INFO!   !L_P_TARGET!: !TARGET_VAL!
echo !L_INFO!   !L_P_SERVICE!: %SERVICE_NAME%

if defined ROUTERFW_TEST_BUILD_STATUS (
    echo [TEST] Forcing build status: %ROUTERFW_TEST_BUILD_STATUS%
    exit /b %ROUTERFW_TEST_BUILD_STATUS%
)

:: 3.5 APK SCANNER (только IB, только если есть .apk)
if "%BUILD_MODE%"=="IMAGE" (
    if exist "%HOST_PKGS_DIR%" (
        set "APK_FOUND="
        for %%F in ("%HOST_PKGS_DIR%\*.apk") do set "APK_FOUND=1"
        if defined APK_FOUND (
            rem Извлекаем SRC_ARCH из профиля для сканера
            set "TMP_ARCH=unknown"
            call :READ_PROFILE_ARCH "%CONF_FILE%" TMP_ARCH
            echo.
            echo [*] !L_APK_FOUND!
            if defined ROUTERFW_BATCH_BAT (
                setlocal
                set "ROUTERFW_CONTAINER_RUNTIME=!CONTAINER_EXE!"
                powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "system\apk_scanner.ps1" -ProfileID "%PROFILE_ID%" -TargetArch "!TMP_ARCH!" -Lang "!SYS_LANG!" -CheckOnly <nul
                if errorlevel 1 (
                    endlocal
                    if defined L_APK_BATCH_BLOCKED (
                        echo [ERROR] !L_APK_BATCH_BLOCKED!
                    ) else (
                        echo [ERROR] !L_APK_ISSUES!
                    )
                    exit /b 1
                )
                endlocal
            ) else (
                powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:ROUTERFW_CONTAINER_RUNTIME='%CONTAINER_EXE%'; & 'system/apk_scanner.ps1' -ProfileID '%PROFILE_ID%' -TargetArch '!TMP_ARCH!' -Lang '!SYS_LANG!'"
                if !ERRORLEVEL! NEQ 0 (
                    echo.
                    echo [!] !L_APK_ISSUES!
                    set "SCAN_CHOICE="
                    set /p "SCAN_CHOICE="
                    if /i "!SCAN_CHOICE!"=="n" (
                        echo !L_APK_CANCELLED!
                        exit /b 1
                    )
                )
            )
            echo.
        )
    )
)

:: 4. ЗАПУСК (Используем уже вычисленные переменные путей)
if defined CLI_CMD goto BUILD_ROUTINE_INLINE
if defined ROUTERFW_TEST_BUILD_STATUS goto BUILD_ROUTINE_INLINE

if "%COMPOSE_IS_PLUGIN%"=="1" (
    set "COMPOSE_START_CMD=%CONTAINER_EXE% compose"
) else (
    set "COMPOSE_START_CMD=%COMPOSE_EXE%"
)

set "CHILD_SELECTED_CONF=%CONF_FILE%"
set "CHILD_PROFILE_ID=%PROFILE_ID%"
set "CHILD_HOST_FILES_DIR=./custom_files/%PROFILE_ID%"
set "CHILD_HOST_PKGS_DIR=%HOST_PKGS_DIR%"
set "CHILD_HOST_PATCHES_DIR=%HOST_PATCHES_DIR%"
set "CHILD_HOST_OUTPUT_DIR=%REL_OUT_PATH%"
set "CHILD_COMPOSE_BASE_FILE=%COMPOSE_ARG%"
set "CHILD_PROJ_NAME=%PROJ_NAME%"
set "CHILD_SERVICE_NAME=%SERVICE_NAME%"
set "CHILD_BUILD_MODE=%BUILD_MODE%"
set "CHILD_WINDOW_TITLE=%WINDOW_TITLE%"
START "%WINDOW_TITLE%" cmd /v:on /c call "%~f0" --child-build-window
exit /b 0

:BUILD_ROUTINE_INLINE
if defined ROUTERFW_ACCEPTANCE_PROJECT (
    powershell -NoProfile -Command "if ($env:ROUTERFW_ACCEPTANCE_PROJECT -cnotmatch '^routerfw-accept-[0-9a-f]{12}-r[0-9]{2}$') { exit 2 }"
    if errorlevel 1 exit /b 2
    set "PROJ_NAME=!ROUTERFW_ACCEPTANCE_PROJECT!"
)
set "SELECTED_CONF=%CONF_FILE%"
set "HOST_FILES_DIR=./custom_files/%PROFILE_ID%"
set "HOST_PKGS_DIR=%HOST_PKGS_DIR%"
set "HOST_PATCHES_DIR=%HOST_PATCHES_DIR%"
set "HOST_OUTPUT_DIR=%REL_OUT_PATH%"
set "COMPOSE_BASE_FILE=%COMPOSE_ARG%"
if not defined ROUTERFW_QUEUE_CHILD call :RUN_COMPOSE -p %PROJ_NAME% down --remove-orphans >nul 2>&1
if defined ROUTERFW_QUEUE_CHILD (
    set "queue_build_flag=--build"
    if defined ROUTERFW_QUEUE_COMPOSE_OVERRIDE set "queue_build_flag=--no-build"
    call :RUN_COMPOSE -p !PROJ_NAME! up !queue_build_flag! --force-recreate --remove-orphans --exit-code-from !SERVICE_NAME! !SERVICE_NAME!
    exit /b !errorlevel!
)
if defined ROUTERFW_ACCEPTANCE_PROJECT (
    call :RUN_COMPOSE -p !PROJ_NAME! up --build --force-recreate --remove-orphans --exit-code-from !SERVICE_NAME! !SERVICE_NAME!
) else (
    if defined ROUTERFW_BATCH_BAT (
        call :RUN_COMPOSE -p !PROJ_NAME! up --build --force-recreate --remove-orphans --exit-code-from !SERVICE_NAME! !SERVICE_NAME!
    ) else (
        call :RUN_COMPOSE_SINGLE -p !PROJ_NAME! up --build --force-recreate --remove-orphans --exit-code-from !SERVICE_NAME! !SERVICE_NAME!
    )
)
set "BUILD_STATUS=%errorlevel%"
exit /b %BUILD_STATUS%

:SELECT_LANGUAGE_DICTIONARY
set "SYS_LANG=!REQUESTED_LANG!"
set "LANG_FILE=system\lang\en.env"
for %%L in (ru fa zh) do if /i "!SYS_LANG!"=="%%L" set "LANG_FILE=system\lang\%%L.env"
if not exist "!LANG_FILE!" (
    set "SYS_LANG=EN"
    set "LANG_FILE=system\lang\en.env"
)
if not exist "!LANG_FILE!" exit /b 0
for /f "usebackq eol=# tokens=1,* delims==" %%k in ("%LANG_FILE%") do (
    set "_v=%%l"
    rem Only color tokens need substitution; keep the two legacy token forms.
    if not "!_v!"=="!_v:C_=!" (
        set "_v=!_v:%%C_VAL%%=%C_VAL%!"
        set "_v=!_v:%%C_RST%%=%C_RST%!"
        set "_v=!_v:%%C_ERR%%=%C_ERR%!"
        set "_v=!_v:%%C_GRY%%=%C_GRY%!"
        set "_v=!_v:%%C_LBL%%=%C_LBL%!"
        set "_v=!_v:%%C_KEY%%=%C_KEY%!"
        set "_v=!_v:%%C_OK%%=%C_OK%!"
        set "_v=!_v:{C_VAL}=%C_VAL%!"
        set "_v=!_v:{C_RST}=%C_RST%!"
        set "_v=!_v:{C_ERR}=%C_ERR%!"
        set "_v=!_v:{C_GRY}=%C_GRY%!"
        set "_v=!_v:{C_LBL}=%C_LBL%!"
        set "_v=!_v:{C_KEY}=%C_KEY%!"
        set "_v=!_v:{C_OK}=%C_OK%!"
    )
    set "%%k=!_v!"
)
exit /b 0

:QUEUED_BUILD
chcp 65001 >nul
if not "!BUILD_MODE!"=="IMAGE" exit /b 1
set "SELECTED_CONF=!ROUTERFW_QUEUE_PROFILE!"
if /i not "!SELECTED_CONF:~-5!"==".conf" exit /b 1
call :VALIDATE_SELECTED_CONF
if errorlevel 1 exit /b 1
if not exist "profiles\!SELECTED_CONF!" exit /b 1
rem Run in the supervised process and exit immediately after the result.
set "CLI_CMD=BUILD"
set "ROUTERFW_QUEUE_CHILD=1"
set "ROUTERFW_BATCH_BAT=1"
set "ROUTERFW_ACCEPTANCE_PROJECT="
call :BUILD_ROUTINE "!SELECTED_CONF!"
set "QUEUE_BUILD_RC=!errorlevel!"
if "!QUEUE_BUILD_RC!"=="0" (
    echo !L_FINISHED!
) else (
    echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! !QUEUE_BUILD_RC!
)
exit /b !QUEUE_BUILD_RC!

:CHILD_BUILD_WINDOW
chcp 65001 >nul
set "SELECTED_CONF=%CHILD_SELECTED_CONF%"
set "PROFILE_ID=%CHILD_PROFILE_ID%"
set "HOST_FILES_DIR=%CHILD_HOST_FILES_DIR%"
set "HOST_PKGS_DIR=%CHILD_HOST_PKGS_DIR%"
set "HOST_PATCHES_DIR=%CHILD_HOST_PATCHES_DIR%"
set "HOST_OUTPUT_DIR=%CHILD_HOST_OUTPUT_DIR%"
set "COMPOSE_BASE_FILE=%CHILD_COMPOSE_BASE_FILE%"
set "PROJ_NAME=%CHILD_PROJ_NAME%"
set "SERVICE_NAME=%CHILD_SERVICE_NAME%"
set "BUILD_MODE=%CHILD_BUILD_MODE%"
if defined CHILD_WINDOW_TITLE title !CHILD_WINDOW_TITLE!
set "SOURCE_OUTPUT_SNAPSHOT="
if "%BUILD_MODE%"=="SOURCE" (
    set "SOURCE_OUTPUT_SNAPSHOT=%TEMP%\routerfw-source-output-%RANDOM%-%RANDOM%.txt"
    if exist "!SOURCE_OUTPUT_SNAPSHOT!" del "!SOURCE_OUTPUT_SNAPSHOT!" >nul 2>&1
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $names=@(Get-ChildItem -LiteralPath $env:HOST_OUTPUT_DIR -Directory | Select-Object -ExpandProperty Name | Sort-Object); [IO.File]::WriteAllLines($env:SOURCE_OUTPUT_SNAPSHOT, $names, [Text.UTF8Encoding]::new($false))" >nul 2>&1
    if errorlevel 1 (
        if exist "!SOURCE_OUTPUT_SNAPSHOT!" del "!SOURCE_OUTPUT_SNAPSHOT!" >nul 2>&1
        set "SOURCE_OUTPUT_SNAPSHOT="
    )
)
call :RUN_COMPOSE_SINGLE -p %PROJ_NAME% up --build --force-recreate --remove-orphans --exit-code-from %SERVICE_NAME% %SERVICE_NAME%
set "BUILD_STATUS=%errorlevel%"
if not "%BUILD_STATUS%"=="0" (
    if exist "!SOURCE_OUTPUT_SNAPSHOT!" del "!SOURCE_OUTPUT_SNAPSHOT!" >nul 2>&1
    echo !L_BUILD_FATAL! !L_EXIT_CODE_LABEL! %BUILD_STATUS%
    pause
    exit /b %BUILD_STATUS%
)
echo.
echo !L_FINISHED!
if "%BUILD_MODE%"=="SOURCE" (
    call :SOURCE_POST_BUILD "%SELECTED_CONF%" "%HOST_OUTPUT_DIR%" "%PROFILE_ID%" "!SOURCE_OUTPUT_SNAPSHOT!"
    powershell -NoProfile -Command "$Host.UI.RawUI.FlushInputBuffer()"
    set "stay=N"
    set /p "stay=!L_K_STAY! "
    if /i "!stay!"=="y" (
        echo.
        echo !L_K_SHELL_H1!
        echo !L_K_SHELL_H2!
        echo !L_K_SHELL_H3!
        call :RUN_COMPOSE -p %PROJ_NAME% run --rm -it %SERVICE_NAME% /bin/bash
    )
)
pause
exit /b 0

:SOURCE_POST_BUILD
set "IB_ARCHIVE="
if exist "%~4" for /f "usebackq delims=" %%I in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $root=(Resolve-Path -LiteralPath $env:HOST_OUTPUT_DIR).Path; $before=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase); foreach($n in [IO.File]::ReadAllLines($env:SOURCE_OUTPUT_SNAPSHOT)){[void]$before.Add($n)}; $dirs=@(Get-ChildItem -LiteralPath $root -Directory | Where-Object {-not $before.Contains($_.Name)}); if($dirs.Count -eq 1){$cfg=Join-Path $dirs[0].FullName 'build.config'; if((Test-Path -LiteralPath $cfg) -and (Select-String -LiteralPath $cfg -Pattern '^CONFIG_IB=y$' -Quiet)){$a=Get-ChildItem -LiteralPath $dirs[0].FullName -Filter '*imagebuilder*.tar.zst' -Recurse -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1; if($a){$r=Resolve-Path -LiteralPath $a.FullName -Relative; if($r.StartsWith('.\')){$r=$r.Substring(2)}; Write-Output ($r -replace '\\','/')}}}"`) do set "IB_ARCHIVE=%%I"
if defined IB_ARCHIVE (
    echo !L_IB_UPDATE_ASK!
    echo   !L_IB_UPDATE_ARCHIVE!: !IB_ARCHIVE!
    echo   !L_IB_UPDATE_PROFILE!: profiles\%~1
    set "ib_update=N"
    set /p "ib_update=!L_IB_UPDATE_PROMPT! "
    if /i "!ib_update!"=="y" (
        powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $pf='profiles/%~1'; $lines=[IO.File]::ReadAllLines($pf,[Text.Encoding]::UTF8); if ($lines -cmatch '^\s*(?:export\s+)?IMAGEBUILDER_SHA256\s*='){ Write-Host $env:L_IB_UPDATE_PINNED; exit 2 }; $newLine='IMAGEBUILDER_URL='+[char]34+$env:IB_ARCHIVE+[char]34; $activeIndex=$null; for($i=0;$i -lt $lines.Count;$i++){ if($lines[$i].Trim() -like 'IMAGEBUILDER_URL=*'){ $activeIndex=$i } }; if($activeIndex -ne $null){ $lines[$activeIndex]='#'+$lines[$activeIndex]; $lines=@($lines[0..$activeIndex])+@($newLine)+@($lines | Select-Object -Skip ($activeIndex+1)) } else { $lines+=$newLine }; [System.IO.File]::WriteAllLines($pf,$lines,[System.Text.UTF8Encoding]::new($false))"
        if not errorlevel 1 echo !L_IB_UPDATE_OK!
    )
)
if exist "%~4" del "%~4" >nul 2>&1
exit /b 0

:: =========================================================
::  HELPERS
:: =========================================================
:PRINT_PROFILE_COLUMNS
setlocal
rem Одинаковые ширины с PRINT_PROFILE_ROW. В заголовках ZH каждый иероглиф занимает две ячейки.
set "col_name=!H_PROF!                                                  "
set "col_arch=!H_ARCH!                            "
set "col_name=!col_name:~0,50!"
set "col_arch=!col_arch:~0,28!"
if /i "!SYS_LANG!"=="ZH" (
    set "col_name=!col_name:~0,48!"
    set "col_arch=!col_arch:~0,26!"
)
echo.
echo    !C_GRY! ID  !col_name! !col_arch! !H_RES!!C_RST!
echo    !C_GRY!────────────────────────────────────────────────────────────────────────────────────────────────────────────!C_RST!
endlocal
exit /b 0

:PRINT_PROFILE_LEGEND
echo    !C_GRY!────────────────────────────────────────────────────────────────────────────────────────────────────────────!C_RST!
echo    !L_LEGEND_IND!
echo    !C_GRY!!L_LEGEND_TEXT!!C_RST!
echo.
exit /b 0

:CLEAR_MENU_SCREEN
rem Только переходы в меню; ошибки CLS при перенаправлении не печатаем.
if not defined CLI_CMD if not defined ROUTERFW_NO_CLS cls 2>nul
exit /b 0

:PRINT_MENU_FRAME
rem Общая рамка и строка режима у главного экрана и всех подменю.
setlocal EnableDelayedExpansion
set "frame_engine="
if defined CONTAINER_EXE set "frame_engine= !L_BY! !C_VAL!!CONTAINER_EXE!!C_RST!"
echo !C_GRY!┌────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐!C_RST!
echo   !C_VAL!!frame_title!!C_RST! [!C_VAL!!SYS_LANG!!C_RST!]!frame_tail!
echo   !L_CUR_MODE!: [!MODE_TITLE!!frame_engine!]
if defined frame_info echo   !frame_info!
echo !C_GRY!└────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘!C_RST!
endlocal
exit /b 0

:SHOW_PROFILE_PICKER
rem Только представление: не пересобираем список, не запускаем скрипты профиля и не меняем выбор.
rem У CLI edit без номера та же таблица, но среда контейнеров может быть ещё не выбрана.
setlocal EnableDelayedExpansion
call :CLEAR_MENU_SCREEN
set "picker_hint="
set "picker_info="
set "picker_all="
if "%~1"=="EDIT" (
    set "picker_title=!L_EDIT_TITLE!"
    set "picker_hint=!L_SEL_PROF!"
)
if "%~1"=="APK" set "picker_title=!L_APK_SELECT_PROFILE!"
if "%~1"=="IMPORT" (
    set "picker_title=!L_IMPORT_IPK_TITLE!"
    set "picker_hint=!L_SEL_IMPORT!"
)
if "%~1"=="MENUCONFIG" (
    set "picker_title=!L_K_TITLE!"
    set "picker_hint=!L_K_SEL!"
    set "picker_info=!L_K_DESC!: !C_LBL!firmware_output\sourcebuilder\!C_VAL![PROFILE_ID]!C_RST!"
)
if "%~1"=="CLEAN" (
    set "picker_title=!L_CLEAN_HEADER!"
    set "picker_hint=!L_CLEAN_PROF_SEL!"
    set "picker_info=!CLEAN_DESC!"
    rem Для make clean и очистки tmp разрешён только один профиль. Обработчик также проверяет ввод.
    if not "!CLEAN_TYPE!"=="SRC_SOFT" if not "!CLEAN_TYPE!"=="SRC_TMP" set "picker_all=1"
)
set "frame_title=!picker_title!"
set "frame_tail="
set "frame_info=!picker_info!"
call :PRINT_MENU_FRAME
if defined picker_hint echo    !C_LBL!!picker_hint!:!C_RST!
call :PRINT_PROFILE_COLUMNS
rem В подменю сохраняем снимок главного экрана без повторных dir /s для каждого профиля.
rem Команда edit без ID пропускает основной экран и читает метаданные при входе.
for /L %%i in (1,1,!count!) do (
    if defined CLI_CMD (
        for %%P in ("!profile[%%i]!") do call :PRINT_PROFILE_ROW "%%~nxP" "%%~nP" %%i
    ) else (
        echo(!profile[%%i].row!
    )
)
if !count! EQU 0 echo    !L_EMPTY!
call :PRINT_PROFILE_LEGEND
if defined picker_all echo    !C_LBL![!C_KEY!A!C_LBL!] !L_CLEAN_ALL_PROF!!C_RST!
if "%~1"=="APK" if !count! GTR 0 echo    !C_LBL![!C_KEY!A!C_LBL!] !L_APK_SCAN_ALL!!C_RST!
if "%~1"=="IMPORT" if !count! GTR 0 echo    !C_LBL![!C_KEY!A!C_LBL!] !L_IMPORT_ALL!!C_RST!
echo    !C_LBL![!C_KEY!0!C_LBL!] !L_BACK!!C_RST!
echo.
endlocal
exit /b 0

:PRINT_PROFILE_ROW
setlocal EnableDelayedExpansion
set "row_conf=%~1"
set "p_id=%~2"
set "row_idx=%~3"
set "ROW_BG="
set "ROW_END=!C_RST!"
rem Keep status colors and the background between cells.
set /a "ROW_ODD=row_idx & 1" >nul
if "!ROW_ODD!"=="0" if not defined NO_COLOR if defined ESC (
    set "ROW_BG=!ESC![48;5;235m"
    set "C_RST=!ESC![39m"
)
set "fname_display=%~2"
set "this_arch=!profile[%~3].arch!"
if not defined this_arch set "this_arch=--------"
set "st_f=!C_GRY!·!C_RST!" & dir /a-d /b /s "custom_files\!p_id!" 2>nul | findstr "^" >nul && set "st_f=!C_GRY!F!C_RST!"
set "st_p=!C_GRY!·!C_RST!" & dir /a-d /b /s "custom_packages\!p_id!" 2>nul | findstr "^" >nul && set "st_p=!C_KEY!P!C_RST!"
set "st_s=!C_GRY!·!C_RST!" & dir /a-d /b /s "src_packages\!p_id!" 2>nul | findstr "^" >nul && set "st_s=!C_VAL!S!C_RST!"
set "st_m=!C_GRY!·!C_RST!" & if exist "firmware_output\sourcebuilder\!p_id!\manual_config" set "st_m=!C_ERR!M!C_RST!"
set "st_h=!C_GRY!·!C_RST!" & if exist "custom_files\!p_id!\hooks.sh" set "st_h=!C_LBL!H!C_RST!"
set "st_pt=!C_GRY!·!C_RST!" & dir /a-d /b /s "custom_patches\!p_id!" 2>nul | findstr "^" >nul && set "st_pt=!C_GRY!X!C_RST!"
set "st_oi=!C_GRY!··!C_RST!"
dir /s /a-d /b "firmware_output\imagebuilder\!p_id!\*" 2>nul | findstr "^" >nul && set "st_oi=!C_VAL!OI!C_RST!"
set "st_os=!C_GRY!··!C_RST!"
dir /s /a-d /b "firmware_output\sourcebuilder\!p_id!\*" 2>nul | findstr "^" >nul && set "st_os=!C_VAL!OS!C_RST!"
set "id_pad=!row_idx!"
if !row_idx! LSS 10 set "id_pad= !row_idx!"
set "tmp_name=!fname_display!                                                  "
set "n_name=!tmp_name:~0,50!"
rem Полное имя важнее выравнивания: профили с общим длинным префиксом должны различаться.
if not "!fname_display:~50!"=="" set "n_name=!fname_display!"
set "tmp_arch=!this_arch!                            "
set "n_arch=!tmp_arch:~0,28!"
if not "!this_arch:~28!"=="" set "n_arch=!this_arch!"
set "row_text=!ROW_BG!   !C_GRY![!C_KEY!!id_pad!!C_GRY!]!C_RST! !n_name! !C_LBL!!n_arch!!C_RST! !C_GRY![!st_f!!st_p!!st_s!!st_m!!st_h!!st_pt! !C_RST!|!C_GRY! !st_oi! !st_os!]!ROW_END!"
echo(!row_text!
if defined CLI_CMD (
    endlocal
    exit /b 0
)
rem Переносим строку как данные FOR, без CALL. В :MENU очистка profile[ удаляет и .row.
for /f "delims=" %%R in ("!row_text!") do (
    endlocal
    set "profile[%~3].row=%%R"
)
exit /b 0


:READ_PROFILE_VALUE
set "RF_VALUE_FILE=%~1"
set "RF_VALUE_KEY=%~2"
for /f "usebackq delims=" %%V in (`powershell -NoProfile -Command "$v=''; $rx='^\s*(?:export\s+)?'+[regex]::Escape($env:RF_VALUE_KEY)+'\s*=\s*(.*)$'; foreach($line in [IO.File]::ReadAllLines(('profiles\'+$env:RF_VALUE_FILE))){if($line -cmatch $rx){$v=$matches[1]; if($v -cmatch '^[\x22\x27]([^\x22\x27]+)[\x22\x27]'){ $v=$matches[1] }}}; if($v){$v}"`) do set "%~3=%%V"
set "RF_VALUE_FILE="
set "RF_VALUE_KEY="
exit /b 0

:READ_PROFILE_ARCH
rem Как в state и SH: последнее активное присваивание, без комментариев и чужих ключей.
set "RF_ARCH_FILE=%~1"
for /f "usebackq delims=" %%V in (`powershell -NoProfile -Command "$arch=''; foreach($line in [IO.File]::ReadAllLines(('profiles\'+$env:RF_ARCH_FILE))){ if($line -cmatch '^\s*(?:export\s+)?SRC_ARCH=\s*[\x22\x27]?([^\s\x22\x27#]*)'){ $arch=$matches[1] } }; if($arch){$arch}"`) do set "%~2=%%V"
set "RF_ARCH_FILE="
exit /b 0

:CHECK_DIR
if not exist "%~1" mkdir "%~1"
exit /b

:REQUIRE_BUILD_DIR
if exist "%~1\" exit /b 0
mkdir "%~1" >nul 2>&1
if exist "%~1\" exit /b 0
echo [ERROR] !L_CAPTURE_CREATE_DIR! "%~1" 1>&2
exit /b 1

:CREATE_PERMS_SCRIPT
:: Безопасная версия создания скрипта прав (с проверкой существования)
if exist "custom_files\%~1\etc\uci-defaults\99-permissions.sh\" exit /b 1
if exist "custom_files\%~1\etc\uci-defaults\99-permissions.sh" exit /b 0
if not exist "custom_files\%~1\etc\uci-defaults" mkdir "custom_files\%~1\etc\uci-defaults" >nul 2>&1
set "B64=IyEvYmluL3NoCiMgRml4IFNTSCBwZXJtaXNzaW9ucwpbIC1kIC9ldGMvZHJvcGJlYXIgXSAmJiBjaG1vZCA3MDAgL2V0Yy9kcm9wYmVhcgpbIC1mIC9ldGMvZHJvcGJlYXIvYXV0aG9yaXplZF9rZXlzIF0gJiYgY2htb2QgNjAwIC9ldGMvZHJvcGJlYXIvYXV0aG9yaXplZF9rZXlzCiMgRml4IFNoYWRvdwpbIC1mIC9ldGMvc2hhZG93IF0gJiYgY2htb2QgNjAwIC9ldGMvc2hhZG93CiMgRml4IHJvb3QgU1NIIGtleXMKWyAtZCAvcm9vdC8uc3NoIF0gJiYgY2htb2QgNzAwIC9yb290Ly5zc2gKWyAtZiAvcm9vdC8uc3NoL2lkX3JzYSBdICYmIGNobW9kIDYwMCAvcm9vdC8uc3NoL2lkX3JzYQpleGl0IDAK"
powershell -Command "[IO.File]::WriteAllBytes('custom_files\%~1\etc\uci-defaults\99-permissions.sh', [Convert]::FromBase64String('%B64%'))" >nul 2>&1
exit /b
::PSPROFILESTATE:BEGIN
::PSPROFILESTATE:# file: system/profile_state.ps1
::PSPROFILESTATE:# Read-only, bat-state-only scanner: emits profile-id|arch|F P S M H X OI OS bits.
::PSPROFILESTATE:# One PowerShell invocation instead of O(profiles * checks) CMD subprocesses.
::PSPROFILESTATE:param([Parameter(Mandatory=$true)][string]$Root)
::PSPROFILESTATE:$ErrorActionPreference = 'Stop'
::PSPROFILESTATE:$clock = [Diagnostics.Stopwatch]::StartNew()
::PSPROFILESTATE:$profileEnabled = $env:ROUTERFW_STATE_PROFILE -eq '1'
::PSPROFILESTATE:
::PSPROFILESTATE:function Get-AnyEntry([string]$path) {
::PSPROFILESTATE:    if (-not [IO.Directory]::Exists($path)) { return $false }
::PSPROFILESTATE:    try {
::PSPROFILESTATE:        # Match the existing BAT 'dir /a-d /b /s': directories alone do not count.
::PSPROFILESTATE:        $iterator = [IO.Directory]::EnumerateFiles($path, '*', [IO.SearchOption]::AllDirectories).GetEnumerator()
::PSPROFILESTATE:        try { return $iterator.MoveNext() } finally { $iterator.Dispose() }
::PSPROFILESTATE:    } catch [IO.IOException] { return $false } catch [UnauthorizedAccessException] { return $false }
::PSPROFILESTATE:}
::PSPROFILESTATE:
::PSPROFILESTATE:$profilesDir = [IO.Path]::Combine($Root, 'profiles')
::PSPROFILESTATE:if (-not [IO.Directory]::Exists($profilesDir)) { throw "Missing profiles directory: $profilesDir" }
::PSPROFILESTATE:$profiles = [string[]][IO.Directory]::GetFiles($profilesDir, '*.conf')
::PSPROFILESTATE:[Array]::Sort($profiles, [StringComparer]::Ordinal)
::PSPROFILESTATE:foreach ($file in $profiles) {
::PSPROFILESTATE:    $rowStart = $clock.Elapsed.TotalMilliseconds
::PSPROFILESTATE:    $id = [IO.Path]::GetFileNameWithoutExtension($file)
::PSPROFILESTATE:    # Match _Builder.bat :IS_SAFE_PROFILE_TOKEN; invalid profiles are skipped
::PSPROFILESTATE:    # by the host during enumeration and must not shift its numbered rows.
::PSPROFILESTATE:    if ($id -notmatch '^[A-Za-z0-9._-]+$' -or $id.Contains('..')) { continue }
::PSPROFILESTATE:    $arch = '--------'
::PSPROFILESTATE:    foreach ($line in [IO.File]::ReadLines($file)) {
::PSPROFILESTATE:        # Последнее активное присваивание, включая export; примеры в комментариях пропускаем.
::PSPROFILESTATE:        if ($line -cmatch '^\s*(?:export\s+)?SRC_ARCH=\s*["'']?([^\s"''#]*)') {
::PSPROFILESTATE:            $arch = if ($matches[1]) { $matches[1] } else { '--------' }
::PSPROFILESTATE:        }
::PSPROFILESTATE:    }
::PSPROFILESTATE:    $archMs = $clock.Elapsed.TotalMilliseconds
::PSPROFILESTATE:    # F/P/S/X: any *file* recursively; M/H: exact file; OI/OS: any file.
::PSPROFILESTATE:    $flagPaths = @('custom_files', 'custom_packages', 'src_packages')
::PSPROFILESTATE:    $bits = ''
::PSPROFILESTATE:    foreach ($prefix in $flagPaths) {
::PSPROFILESTATE:        $path = [IO.Path]::Combine($Root, $prefix, $id)
::PSPROFILESTATE:        $bits += $(if (Get-AnyEntry $path) { '1' } else { '0' })
::PSPROFILESTATE:    }
::PSPROFILESTATE:    $bits += $(if ([IO.File]::Exists([IO.Path]::Combine($Root,'firmware_output','sourcebuilder',$id,'manual_config'))) { '1' } else { '0' })
::PSPROFILESTATE:    $bits += $(if ([IO.File]::Exists([IO.Path]::Combine($Root,'custom_files',$id,'hooks.sh'))) { '1' } else { '0' })
::PSPROFILESTATE:    $bits += $(if (Get-AnyEntry ([IO.Path]::Combine($Root,'custom_patches',$id))) { '1' } else { '0' })
::PSPROFILESTATE:    $inputMs = $clock.Elapsed.TotalMilliseconds
::PSPROFILESTATE:    $bits += $(if (Get-AnyEntry ([IO.Path]::Combine($Root,'firmware_output','imagebuilder',$id))) { '1' } else { '0' })
::PSPROFILESTATE:    $bits += $(if (Get-AnyEntry ([IO.Path]::Combine($Root,'firmware_output','sourcebuilder',$id))) { '1' } else { '0' })
::PSPROFILESTATE:    $outputMs = $clock.Elapsed.TotalMilliseconds
::PSPROFILESTATE:    # Delimiter is safe: profile IDs never contain '|'; arch '|' is sanitized.
::PSPROFILESTATE:    $arch = $arch.Replace('|','/')
::PSPROFILESTATE:    [Console]::Out.WriteLine("$id|$arch|$bits")
::PSPROFILESTATE:    if ($profileEnabled) {
::PSPROFILESTATE:        [Console]::Error.WriteLine(('[STATE-PROFILE] {0} arch={1:N1}ms inputs={2:N1}ms outputs={3:N1}ms total={4:N1}ms' -f $id, ($archMs-$rowStart), ($inputMs-$archMs), ($outputMs-$inputMs), ($outputMs-$rowStart)))
::PSPROFILESTATE:    }
::PSPROFILESTATE:}
::PSPROFILESTATE:if ($profileEnabled) {
::PSPROFILESTATE:    [Console]::Error.WriteLine(('[STATE-PROFILE] scan-total={0:N1}ms profiles={1}' -f $clock.Elapsed.TotalMilliseconds, $profiles.Length))
::PSPROFILESTATE:}
::PSPROFILESTATE:END
:: checksum:MD5=8a568ce97e1c1c1a865a2a170572a087